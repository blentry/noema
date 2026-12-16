"""Local execution drivers with explicit files and content-addressed artifacts.

Python and command drivers accept ``parameters``. Resources and Python
``modules`` map staged relative names to local relative files or artifact references.
Only ``{"artifact": "sha256:..."}`` denotes an artifact in inputs and parameters.
Python receives those artifacts as bytes and returns its native result unchanged.

Python uses ``source``, optional ``entry_file`` (the staged name), ``function`` (run),
and ``runtime`` (an absolute
interpreter or profile:name). Project profiles live in .noema/runtimes.json and map
names to interpreter strings or {python, digest}. Optional python_version and packages
({distribution: exact_version}) are checked before importing user code.

Commands use an argv array, optional env, and optional runtime {path, digest, options}
or an executable path. Runtime options are recorded unchanged. Commands receive
inputs.json and parameters.json, with top-level artifact inputs also staged by name.
Declared outputs map names to {path, format}, where format is json, text or binary.
``tools`` maps environment variable names to fallback executables. ``options``
maps parameter names to those tools, binding their resolved absolute paths.

CWL uses a local or artifact ``main`` and declared resources through cwltool's reference
executor. File inputs use {class: File, artifact: sha256:..., basename: ...} or a
plain artifact reference. No containers or image downloads are requested.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any

from .model import canonical, digest


class DriverError(RuntimeError):
    """An invalid driver or failed execution, including captured diagnostics."""

    def __init__(self, message: str, *, diagnostics: dict | None = None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}
        self.stdout = self.diagnostics.get("stdout", "")
        self.stderr = self.diagnostics.get("stderr", "")


# The worker imports no Noema modules. Its response file is separate from user logs.
_WORKER = r"""
import base64
import importlib
import importlib.metadata
import importlib.util
import json
from pathlib import Path
import platform
import sys
import traceback
import types
from urllib.parse import unquote, urldefrag, urlsplit

def unpack(value):
    kind, data = value
    if kind == "bytes":
        return base64.b64decode(data, validate=True)
    if kind == "dict":
        return {key: unpack(item) for key, item in data}
    if kind == "list":
        return [unpack(item) for item in data]
    if kind == "tuple":
        return tuple(unpack(item) for item in data)
    return data

def pack(value):
    if isinstance(value, bytes):
        return ["bytes", base64.b64encode(value).decode("ascii")]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("Driver result object keys must be strings")
        return ["dict", [[key, pack(item)] for key, item in value.items()]]
    if isinstance(value, (list, tuple)):
        return ["tuple" if isinstance(value, tuple) else "list", [pack(item) for item in value]]
    if value is not None and not isinstance(value, (str, bool, int, float)):
        raise TypeError("Unsupported driver result type " + type(value).__name__)
    return ["json", value]

def runtime_environment(request, environment):
    version = platform.python_version()
    environment.update(python=version, executable=sys.executable, packages={})
    expected = request.get("python_version")
    if expected and version != expected and not version.startswith(expected + "."):
        raise ValueError("Python version mismatch: expected %s, received %s" % (expected, version))
    for name, expected in request.get("packages", {}).items():
        actual = importlib.metadata.version(name)
        environment["packages"][name] = actual
        if actual != expected:
            raise ValueError("Package version mismatch for %s: expected %s, received %s" %
                             (name, expected, actual))

def python(request, environment):
    runtime_environment(request, environment)
    root = Path(request["directory"])
    source = root / request["source"]
    sys.path[:0] = [str(source.parent), str(root)]
    package_name = "_noema_driver"
    init = root / "__init__.py"
    if init.is_file():
        spec = importlib.util.spec_from_file_location(package_name, init,
                                                     submodule_search_locations=[str(root)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[package_name] = package
        spec.loader.exec_module(package)
    else:
        package = types.ModuleType(package_name)
        package.__path__ = [str(root)]
        sys.modules[package_name] = package
    parts = Path(request["source"]).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    module = importlib.import_module(".".join((package_name, *parts)))
    function = getattr(module, request["function"])
    if not callable(function):
        raise TypeError("Python driver function is not callable")
    return function(unpack(request["inputs"]), unpack(request["parameters"]))

def cwl(request, environment):
    runtime_environment(request, environment)
    from cwltool.context import LoadingContext, RuntimeContext
    from cwltool.executors import SingleJobExecutor
    from cwltool.load_tool import fetch_document, make_tool, resolve_and_validate_document
    from cwltool.workflow import default_make_tool
    from schema_salad.fetcher import DefaultFetcher

    environment["cwltool_version"] = importlib.metadata.version("cwltool")
    pins = set(request["pins"])
    class LocalFetcher(DefaultFetcher):
        def fetch_text(self, url, content_types=None):
            if urldefrag(url).url not in pins:
                raise ValueError("Undeclared or remote CWL resource " + url)
            return super().fetch_text(url, content_types)
        def check_exists(self, url):
            return urldefrag(url).url in pins or url in self.cache

    loading = LoadingContext({"construct_tool_object": default_make_tool,
                              "fetcher_constructor": LocalFetcher, "doc_cache": False})
    context, document, uri = fetch_document(Path(request["main"]).as_uri(), loading)
    context, uri = resolve_and_validate_document(context, document, uri)
    process = make_tool(uri, context)
    def defaults(value):
        if isinstance(value, dict):
            if value.get("class") in {"File", "Directory"}:
                location = value.get("location", value.get("path"))
                if location is not None and urldefrag(location).url not in pins:
                    raise ValueError("Undeclared CWL default " + location)
            for item in value.values():
                defaults(item)
        elif isinstance(value, list):
            for item in value:
                defaults(item)
    process.visit(defaults)
    work = Path(request["work"])
    output = work / "output"
    output.mkdir()
    runtime = RuntimeContext({"basedir": request["directory"], "outdir": str(output),
                              "tmpdir_prefix": str(work / "cwl-"), "pull_image": False,
                              "default_container": None, "use_container": False})
    result, status = SingleJobExecutor()(process, request["inputs"], runtime)
    if status != "success":
        raise RuntimeError("CWL execution failed with status " + str(status))
    def export(value):
        if isinstance(value, list):
            return [export(item) for item in value]
        if not isinstance(value, dict):
            return value
        value = dict(value)
        if value.get("class") in {"File", "Directory"}:
            location = value.pop("location", value.pop("path", None))
            if location is not None:
                url = urlsplit(location)
                path = Path(unquote(url.path)).resolve()
                if url.scheme != "file" or url.netloc or not path.is_relative_to(work):
                    raise ValueError("Nonlocal CWL output " + location)
                if value["class"] == "File":
                    value["location"] = path.read_bytes()
            value.pop("path", None)
            value.pop("dirname", None)
        return {key: export(item) for key, item in value.items()}
    return export(result)

request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
environment = request["environment"]
try:
    if request["kind"] == "identity":
        runtime_environment(request, environment)
        if request["probe_kind"] == "cwl":
            environment["cwltool_version"] = importlib.metadata.version("cwltool")
        value = None
    elif request["kind"] == "python":
        value = python(request, environment)
    else:
        value = cwl(request, environment)
    response = {"value": pack(value), "environment": environment}
    raw = json.dumps(response, ensure_ascii=False, allow_nan=False)
except BaseException as error:
    traceback.print_exc()
    raw = json.dumps({"error": type(error).__name__ + ": " + str(error),
                      "environment": environment}, ensure_ascii=False)
    Path(sys.argv[2]).write_text(raw, encoding="utf-8")
    sys.exit(1)
Path(sys.argv[2]).write_text(raw, encoding="utf-8")
"""


def _reference(value: Any) -> str | None:
    if isinstance(value, dict) and set(value) == {"artifact"}:
        ref = value["artifact"]
        if not isinstance(ref, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", ref):
            raise DriverError(f"Invalid artifact reference {ref!r}")
        return ref
    return None


def _read(ref: str, read: Callable) -> bytes:
    _reference({"artifact": ref})
    raw = read(ref)
    if not isinstance(raw, bytes):
        raise DriverError(f"Artifact reader must return bytes for {ref}")
    if digest(raw) != ref:
        raise DriverError(f"Artifact checksum mismatch for {ref}")
    return raw


def _resolve(value: Any, read: Callable) -> Any:
    if ref := _reference(value):
        return _read(ref, read)
    if isinstance(value, dict):
        return {key: _resolve(item, read) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve(item, read) for item in value]
    return value


def _pack(value: Any) -> list:
    if isinstance(value, bytes):
        return ["bytes", base64.b64encode(value).decode("ascii")]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise DriverError("Driver input object keys must be strings")
        return ["dict", [[key, _pack(item)] for key, item in value.items()]]
    if isinstance(value, (list, tuple)):
        return ["tuple" if isinstance(value, tuple) else "list", [_pack(item) for item in value]]
    if value is not None and not isinstance(value, (str, bool, int, float)):
        raise DriverError(f"Unsupported driver input type {type(value).__name__}")
    return ["json", value]


def _unpack(value: list) -> Any:
    kind, data = value
    if kind == "bytes":
        return base64.b64decode(data, validate=True)
    if kind == "dict":
        return {key: _unpack(item) for key, item in data}
    if kind in {"list", "tuple"}:
        items = [_unpack(item) for item in data]
        return tuple(items) if kind == "tuple" else items
    return data


def _relative(name: str) -> Path:
    if not isinstance(name, str) or not name or "\\" in name:
        raise DriverError(f"Expected a relative file name, received {name!r}")
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != name or name == ".":
        raise DriverError(f"Expected a relative file name, received {name!r}")
    return path


def _material(value: Any, directory: Path, read: Callable) -> bytes:
    if ref := _reference(value):
        return _read(ref, read)
    if isinstance(value, str):
        if value.startswith("sha256:"):
            return _read(value, read)
        return (directory / _relative(value)).read_bytes()
    raise DriverError("A staged file needs a relative source or artifact reference")


def _stage(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if not path.is_file() or path.read_bytes() != raw:
            raise DriverError(f"Conflicting staged file {path.name}")
        return
    path.write_bytes(raw)


def _runtime(driver: dict, project: Path, *, python: bool) -> tuple[str | None, dict]:
    configured = driver.get("runtime")
    if isinstance(configured, str) and configured.startswith("profile:"):
        name = configured.removeprefix("profile:")
        profiles = json.loads((project / ".noema/runtimes.json").read_text(encoding="utf-8"))
        if name not in profiles:
            raise DriverError(f"Unknown runtime profile {name!r}")
        configured = profiles[name]
    options = dict(configured) if isinstance(configured, dict) else {}
    executable = options.get("python" if python else "path") if options else configured
    if executable is None and python:
        executable = sys.executable
    if executable is not None:
        if not isinstance(executable, str) or not Path(executable).is_absolute():
            raise DriverError("A configured runtime executable must be an absolute path")
        # resolve() would discard a virtual environment's executable location.
        actual = digest(Path(executable).read_bytes())
        if options.get("digest") is not None and options["digest"] != actual:
            raise DriverError(f"Runtime checksum mismatch for {executable}")
        options.update(path=executable, digest=actual)
    return executable, options


def _environment(driver: dict) -> dict:
    env = driver.get("env", {})
    if not isinstance(env, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in env.items()
    ):
        raise DriverError("Driver env must map variable names to strings")
    return dict(env)


def _tools(driver: dict, env: dict, parameters: Any) -> tuple[Any, dict]:
    tools, options = driver.get("tools", {}), driver.get("options", {})
    if not isinstance(tools, dict) or not isinstance(options, dict):
        raise DriverError("Driver tools and options must be mappings")
    paths = {}
    for name, fallback in tools.items():
        if not isinstance(name, str) or not name or not isinstance(fallback, str) or not fallback:
            raise DriverError("Driver tools must map environment names to executable names")
        configured = env.get(name, os.environ.get(name)) or fallback
        path = shutil.which(configured, path=env.get("PATH", os.environ.get("PATH")))
        if not path:
            raise DriverError(f"Declared tool {name} not found: {configured}")
        path = os.path.abspath(path)
        env[name] = path
        env["NOEMA_TOOL_" + name.upper()] = path
        paths[name] = {"path": path, "digest": digest(Path(path).read_bytes())}
    if options:
        if not isinstance(parameters, dict):
            raise DriverError("Tool option bindings require object parameters")
        parameters = dict(parameters)
        for parameter, name in options.items():
            if not isinstance(parameter, str) or name not in paths:
                raise DriverError(f"Unknown tool in option binding {parameter!r}: {name!r}")
            parameters[parameter] = paths[name]["path"]
    return parameters, paths


def _run(argv: list[str], cwd: Path, env: dict, timeout: int, environment: dict) -> dict:
    diagnostics = {"argv": argv, "environment": environment, "stdout": "", "stderr": ""}
    try:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env={**os.environ, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=os.name == "posix",
        )
    except OSError as error:
        raise DriverError(f"Could not start driver: {error}", diagnostics=diagnostics) from error
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        stdout, stderr = process.communicate()
        diagnostics.update(
            timeout=timeout,
            returncode=process.returncode,
            stdout=stdout.decode("utf-8", "replace"),
            stderr=stderr.decode("utf-8", "replace"),
        )
        raise DriverError(
            f"Driver exceeded its {timeout}s timeout", diagnostics=diagnostics
        ) from error
    diagnostics.update(
        returncode=process.returncode,
        stdout=stdout.decode("utf-8", "replace"),
        stderr=stderr.decode("utf-8", "replace"),
    )
    return diagnostics


def _worker(
    request: dict, executable: str, stage: Path, work: Path, env: dict, timeout: int
) -> tuple[Any, dict]:
    request_path, response_path = work / "request.json", work / "response.json"
    request_path.write_bytes(canonical(request))
    logs = _run(
        [executable, "-I", "-B", "-c", _WORKER, str(request_path), str(response_path)],
        stage,
        env,
        timeout,
        request["environment"],
    )
    try:
        response = json.loads(response_path.read_bytes()) if response_path.is_file() else {}
    except (OSError, ValueError) as error:
        raise DriverError("Invalid driver worker response", diagnostics=logs) from error
    logs["environment"] = response.get("environment", logs["environment"])
    if logs["returncode"] or "error" in response or "value" not in response:
        reason = response.get("error", f"Driver process exited with status {logs['returncode']}")
        raise DriverError(reason, diagnostics=logs)
    return _unpack(response["value"]), logs


def _save(raw: bytes, write: Callable) -> str:
    ref = write(raw)
    if ref != digest(raw):
        raise DriverError("Artifact writer returned an incorrect SHA-256 reference")
    return ref


def _artifacts(
    value: Any, artifacts: dict, write: Callable, name: str = "", *, cwl: bool = False
) -> Any:
    if isinstance(value, bytes):
        artifacts[name or "value"] = _save(value, write)
        return value
    if isinstance(value, dict):
        if cwl and value.get("class") == "File" and isinstance(value.get("location"), bytes):
            value = dict(value)
            value["location"] = _save(value["location"], write)
            artifacts[name or "value"] = value["location"]
        return {
            key: _artifacts(
                item,
                artifacts,
                write,
                (name + "/" if name else "") + key.replace("~", "~0").replace("/", "~1"),
                cwl=cwl,
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        items = [
            _artifacts(item, artifacts, write, name + "/" + str(index), cwl=cwl)
            for index, item in enumerate(value)
        ]
        return tuple(items) if isinstance(value, tuple) else items
    return value


def _outputs(driver: dict, stage: Path, artifacts: dict, write: Callable) -> dict:
    result = {}
    outputs = driver.get("outputs", {})
    if not isinstance(outputs, dict):
        raise DriverError("Command outputs must map names to {path, format}")
    for name, declaration in outputs.items():
        if not isinstance(declaration, dict):
            raise DriverError(f"Output {name!r} needs path and format")
        path = stage / _relative(declaration["path"])
        if not path.resolve().is_relative_to(stage):
            raise DriverError(f"Output {name!r} escapes its run directory")
        raw = path.read_bytes()
        kind = declaration.get("format", "binary")
        if kind == "json":
            result[name] = json.loads(raw)
            canonical(result[name])
        elif kind == "text":
            result[name] = raw.decode("utf-8")
        elif kind == "binary":
            result[name] = raw
        else:
            raise DriverError(f"Unsupported output format {kind!r}")
        artifacts[name] = _save(raw, write)
    return result


def _validate_outputs(driver: dict) -> None:
    outputs = driver.get("outputs", {})
    if not isinstance(outputs, dict):
        raise DriverError("Command outputs must map names to {path, format}")
    for name, declaration in outputs.items():
        if not isinstance(name, str) or not isinstance(declaration, dict):
            raise DriverError("Command outputs must map names to {path, format}")
        _relative(declaration.get("path"))
        if declaration.get("format", "binary") not in {"json", "text", "binary"}:
            raise DriverError(f"Unsupported output format for {name!r}")


def _cwl_inputs(value: Any, root: Path, read: Callable, name: str = "input") -> Any:
    ref = _reference(value)
    if ref:
        value = {"class": "File", "artifact": ref, "basename": name}
    if isinstance(value, list):
        return [
            _cwl_inputs(item, root / str(index), read, name) for index, item in enumerate(value)
        ]
    if not isinstance(value, dict):
        return value
    if value.get("class") == "File":
        result = dict(value)
        basename = result.get("basename", name)
        if len(_relative(basename).parts) != 1:
            raise DriverError("CWL File basename must be a single file name")
        raw = _read(result.pop("artifact"), read)
        if any(key in result for key in ("path", "location", "dirname")):
            raise DriverError("CWL File inputs must use artifact references")
        path = root / basename
        _stage(path, raw)
        result.update(location=path.as_uri(), basename=basename)
        if "secondaryFiles" in result:
            result["secondaryFiles"] = [
                _cwl_inputs(item, root, read) for item in result["secondaryFiles"]
            ]
        return result
    if value.get("class") == "Directory":
        if any(key in value for key in ("path", "location", "dirname")):
            raise DriverError("CWL Directory inputs must use an explicit listing")
        basename = value.get("basename", name)
        if len(_relative(basename).parts) != 1:
            raise DriverError("CWL Directory basename must be a single directory name")
        path = root / basename
        path.mkdir(parents=True, exist_ok=True)
        return {
            **value,
            "location": path.as_uri(),
            "listing": [_cwl_inputs(item, path, read) for item in value["listing"]],
        }
    return {
        key: _cwl_inputs(item, root / _relative(key), read, Path(key).name)
        for key, item in value.items()
    }


def _describe(driver: dict, directory: Path, project: Path, read: Callable) -> dict:
    if not isinstance(driver, dict) or driver.get("kind") not in {"python", "command", "cwl"}:
        raise DriverError("Driver kind must be python, command or cwl")
    kind = driver["kind"]
    env = _environment(driver)
    parameters, tools = _tools(driver, env, driver.get("parameters", {}))
    resolved_parameters = _resolve(parameters, read)
    environment = {
        "kind": kind,
        "env": env,
        "files": {},
        "tools": {key: item["digest"] for key, item in tools.items()},
        "tool_paths": {key: item["path"] for key, item in tools.items()},
    }
    files = {}

    def declare(name, source):
        _relative(name)
        raw = _material(source, directory, read)
        if name in files and files[name] != raw:
            raise DriverError(f"Conflicting staged file {name}")
        files[name] = raw
        environment["files"][name] = digest(raw)

    for field in ("resources", "modules"):
        declarations = driver.get(field, {})
        if not isinstance(declarations, dict):
            raise DriverError(f"Driver {field} must map relative names to sources")
        for name, source in declarations.items():
            declare(name, source)
    prepared = {
        "environment": environment,
        "files": files,
        "parameters": resolved_parameters if kind == "python" else parameters,
    }
    executable, runtime = _runtime(driver, project, python=kind != "command")
    if kind == "command":
        _validate_outputs(driver)
        argv = driver.get("argv")
        if (
            not isinstance(argv, list)
            or not argv
            or any(not isinstance(item, str) for item in argv)
        ):
            raise DriverError("Command argv must be a nonempty string array")
        argv = list(argv)
        if executable is None:
            executable = shutil.which(argv[0], path=env.get("PATH", os.environ.get("PATH")))
            if not executable:
                raise DriverError(f"Command executable not found: {argv[0]}")
            executable = os.path.abspath(executable)
            runtime = {"path": executable, "digest": digest(Path(executable).read_bytes())}
        argv[0] = executable
        prepared["argv"] = argv
        canonical(parameters)
    else:
        source = driver["source"] if kind == "python" else driver["main"]
        artifact_main = kind == "cwl" and (
            isinstance(source, dict) or isinstance(source, str) and source.startswith("sha256:")
        )
        entry = driver.get("entry_file", "main.cwl" if artifact_main else source)
        declare(entry, source)
        prepared["entry"] = entry
        environment["entry_sha256"] = environment["files"][entry].removeprefix("sha256:")
        expected = driver.get("python_version")
        packages = driver.get("packages", {})
        if expected is not None and (not isinstance(expected, str) or not expected):
            raise DriverError("Python version must be a nonempty version string")
        if not isinstance(packages, dict) or any(
            not isinstance(name, str) or not name or not isinstance(version, str) or not version
            for name, version in packages.items()
        ):
            raise DriverError("Python packages must map distribution names to exact versions")
        canonical(_pack(resolved_parameters))
    environment.update(runtime=runtime, executable_sha256=runtime["digest"].removeprefix("sha256:"))
    prepared["executable"] = executable
    return prepared


def identity(driver: dict, *, directory: Path, project_root: Path, read: Callable) -> dict:
    """Verify files and runtime and return the same environment recorded by execute.

    Call before looking up memoized results. Probing uses only the target runtime's
    standard library and distribution metadata, without importing scientific code.
    No process-wide cache retains package or runtime state between invocations.
    """
    try:
        prepared = _describe(driver, Path(directory), Path(project_root), read)
        environment = prepared["environment"]
        if driver["kind"] == "command":
            return environment
        request = {
            "kind": "identity",
            "probe_kind": driver["kind"],
            "environment": environment,
            "python_version": driver.get("python_version"),
            "packages": driver.get("packages", {}),
        }
        with TemporaryDirectory(prefix="noema-driver-identity-") as temp:
            work = Path(temp)
            _, logs = _worker(request, prepared["executable"], work, work, environment["env"], 30)
        return logs["environment"]
    except DriverError:
        raise
    except Exception as error:
        raise DriverError(f"Driver identity failed: {error}") from error


def execute(
    driver: dict,
    inputs: dict,
    *,
    directory: Path,
    project_root: Path,
    read: Callable,
    write: Callable,
    timeout: int = 900,
) -> dict:
    """Execute once and return value, artifacts, environment, stdout and stderr.

    Scalars, including boolean checks, stay scalar. Python bytes and native binary
    output values stay bytes and are also recorded in artifacts. Failures raise
    DriverError with diagnostics, stdout and stderr. This layer never retries.
    """
    diagnostics = {}
    try:
        if not isinstance(inputs, dict):
            raise DriverError("Driver inputs must be a mapping")
        if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0:
            raise DriverError("Driver timeout must be a positive integer")
        directory, project_root = Path(directory), Path(project_root)
        prepared = _describe(driver, directory, project_root, read)
        kind = driver["kind"]
        environment = prepared["environment"]
        env = environment["env"]
        parameters = prepared["parameters"]
        executable = prepared["executable"]
        artifacts = {}
        with TemporaryDirectory(prefix="noema-driver-") as temp:
            work = Path(temp)
            stage = work / "source"
            stage.mkdir()
            for name, raw in prepared["files"].items():
                _stage(stage / name, raw)
            if kind in {"python", "cwl"}:
                entry = prepared["entry"]
                request = {"kind": kind, "directory": str(stage), "environment": environment}
                request.update(
                    python_version=driver.get("python_version"), packages=driver.get("packages", {})
                )
                if kind == "python":
                    request.update(
                        source=entry,
                        function=driver.get("function", "run"),
                        inputs=_pack(_resolve(inputs, read)),
                        parameters=_pack(_resolve(parameters, read)),
                    )
                else:
                    request.update(
                        main=str(stage / entry),
                        work=str(work),
                        pins=[(stage / path).as_uri() for path in prepared["files"]],
                        inputs=_cwl_inputs(inputs, work / "inputs", read),
                    )
                value, diagnostics = _worker(request, executable, stage, work, env, timeout)
                value = _artifacts(value, artifacts, write, cwl=kind == "cwl")
            else:
                for name, value in inputs.items():
                    if ref := _reference(value):
                        _stage(stage / _relative(name), _read(ref, read))
                _stage(stage / "inputs.json", canonical(inputs))
                _stage(stage / "parameters.json", canonical(parameters))
                diagnostics = _run(prepared["argv"], stage, env, timeout, environment)
                if diagnostics["returncode"]:
                    raise DriverError(
                        f"Command exited with status {diagnostics['returncode']}",
                        diagnostics=diagnostics,
                    )
                value = _outputs(driver, stage, artifacts, write)
            return {
                "value": value,
                "artifacts": artifacts,
                "environment": diagnostics["environment"],
                "stdout": diagnostics["stdout"],
                "stderr": diagnostics["stderr"],
            }
    except DriverError as error:
        if not error.diagnostics and diagnostics:
            error.diagnostics = diagnostics
            error.stdout = diagnostics.get("stdout", "")
            error.stderr = diagnostics.get("stderr", "")
        raise
    except Exception as error:
        raise DriverError(f"Driver failed: {error}", diagnostics=diagnostics) from error
