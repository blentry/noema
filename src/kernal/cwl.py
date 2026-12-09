"""Bridge pinned local artifacts to the CWL v1.2 reference runner."""

from contextlib import contextmanager
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from urllib.parse import unquote, urldefrag, urlsplit

BLOB = "urn:noema:blob:"
VERSION = "3.3.20261106131234"


def _map_files(value, transform):
    if isinstance(value, list):
        return [_map_files(item, transform) for item in value]
    if isinstance(value, dict):
        if value.get("class") in ("File", "Directory"):
            return transform(value)
        return {k: _map_files(v, transform) for k, v in value.items()}
    return value


def _name(name):
    if not isinstance(name, str) or not name or "\\" in name or "/" in name or name in {".", ".."}:
        raise ValueError(f"Invalid CWL basename {name!r}")
    return name


def _stage(obj, parent, read):
    kind = obj["class"]
    name = _name(obj.get("basename", kind))
    path = parent / name
    result = dict(obj)
    location = obj.get("location")
    if "path" in obj or "dirname" in obj:
        raise ValueError("CWL input paths must be supplied as pinned artifacts")
    if kind == "File":
        if isinstance(location, str) and location.startswith(BLOB):
            raw = read(location.removeprefix(BLOB))
        elif location is None and isinstance(obj.get("contents"), str):
            raw = obj["contents"].encode()
        else:
            raise ValueError("CWL File needs a blob location or inline contents")
        with path.open("xb") as stream:
            stream.write(raw)
        if "secondaryFiles" in obj:
            result["secondaryFiles"] = [_stage(f, parent, read) for f in obj["secondaryFiles"]]
    else:
        if location is not None or not isinstance(obj.get("listing"), list):
            raise ValueError("CWL Directory needs a pinned listing")
        path.mkdir()
        result["listing"] = [_stage(f, path, read) for f in obj["listing"]]
    result.update(location=path.as_uri(), basename=name)
    return result


def _inputs(value, work, read):
    if isinstance(value, dict) and set(value) == {"@id"} and str(value["@id"]).startswith(BLOB):
        ref = value["@id"]
        value = {"class": "File", "location": ref, "basename": ref.rsplit(":", 1)[1]}
    if isinstance(value, dict) and value.get("class") in ("File", "Directory"):
        return _stage(value, Path(mkdtemp(dir=work)), read)
    if isinstance(value, list):
        return [_inputs(v, work, read) for v in value]
    if isinstance(value, dict):
        return {k: _inputs(v, work, read) for k, v in value.items()}
    return value


def _outputs(obj, write, output_root):
    result = dict(obj)
    location = result.pop("location")
    for field in ("path", "dirname"):
        result.pop(field, None)
    if obj["class"] == "File":
        url = urlsplit(location)
        if url.scheme != "file" or url.netloc:
            raise ValueError(f"Expected local CWL output file, received {location!r}")
        path = Path(unquote(url.path)).resolve()
        if not path.is_relative_to(output_root):
            raise ValueError(f"CWL output escapes its run directory: {path}")
        result["location"] = write(path.read_bytes())
    else:
        location_path = Path(unquote(urlsplit(location).path)).resolve()
        if not location_path.is_relative_to(output_root):
            raise ValueError(f"CWL output escapes its run directory: {location_path}")
        result["listing"] = sorted(obj.get("listing", []), key=lambda f: f["basename"])
    for field in ("secondaryFiles", "listing"):
        if field in result:
            result[field] = [_outputs(item, write, output_root) for item in result[field]]
    return result


def file_locations(value):
    """Yield File blob IRIs, including secondary files, directory entries and record fields."""
    if isinstance(value, dict):
        if value.get("class") == "File" and isinstance(value.get("location"), str):
            yield value["location"]
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from file_locations(item)


def _load(main, pins):
    from cwltool.context import LoadingContext
    from cwltool.load_tool import fetch_document, make_tool, resolve_and_validate_document
    from cwltool.workflow import default_make_tool
    from schema_salad.fetcher import DefaultFetcher

    class BundleFetcher(DefaultFetcher):
        def fetch_text(self, url, content_types=None):
            if urldefrag(url).url not in pins:
                raise ValueError(f"Unpinned CWL resource {url}")
            return super().fetch_text(url, content_types)

        def check_exists(self, url):
            return urldefrag(url).url in pins or url in self.cache

    loader = LoadingContext(
        {
            "construct_tool_object": default_make_tool,
            "fetcher_constructor": BundleFetcher,
            "doc_cache": False,
        }
    )
    context, document, uri = fetch_document(main.as_uri(), loader)
    if document.get("cwlVersion") != "v1.2":
        raise ValueError("CWL binding requires cwlVersion v1.2")
    context, uri = resolve_and_validate_document(context, document, uri)
    process = make_tool(uri, context)

    def check_defaults(value):
        if isinstance(value, dict):
            if value.get("class") in {"File", "Directory"}:
                location = value.get("location", value.get("path"))
                if location is not None and location not in pins:
                    raise ValueError(f"Unpinned CWL file default {location}")
            for item in value.values():
                check_defaults(item)
        elif isinstance(value, list):
            for item in value:
                check_defaults(item)

    process.visit(check_defaults)
    return process


@contextmanager
def prepare(source, resources, inputs, read, write):
    """Verify and stage before intent. The yielded callable starts exactly one native run."""
    from cwltool.context import RuntimeContext
    from cwltool.executors import SingleJobExecutor

    with TemporaryDirectory(prefix="noema-cwl-") as temp:
        work = Path(temp)
        bundle = work / "source"
        bundle.mkdir()
        main = bundle / "main.cwl"
        main.write_bytes(read(source))
        pins = {main.as_uri()}
        for name, ref in sorted(resources.items()):
            path = bundle / name
            if (
                not path.is_relative_to(bundle)
                or path.relative_to(bundle).as_posix() != name
                or ".." in Path(name).parts
            ):
                raise ValueError(f"Invalid CWL resource name {name!r}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(read(ref))
            pins.add(path.as_uri())
        process = _load(main, pins)
        job = _inputs(inputs, work, read)
        out = work / "output"
        out.mkdir()
        runtime = RuntimeContext(
            {
                "basedir": str(bundle),
                "outdir": str(out),
                "tmpdir_prefix": str(work / "tmp-"),
                "pull_image": False,
                "default_container": None,
                "use_container": False,
            }
        )

        def execute():
            result, status = SingleJobExecutor()(process, job, runtime)
            return _map_files(
                result, partial(_outputs, write=write, output_root=work.resolve())
            ), status

        yield execute
