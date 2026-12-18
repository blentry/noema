"""Content-pinned component packages, local libraries and portable deliveries."""

from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from typing import Any, Iterable
import unicodedata

from .model import Component, ContractError, FORMAT, LIBRARY_FORMAT, Program, canonical, digest, material_items


BUNDLE_FORMAT = "noema.bundle/1"
DELIVERY_FORMAT = "noema.delivery/1"


def _error(message: str) -> ContractError:
    return ContractError(message)


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes(), parse_constant=_invalid_number)
    except (OSError, ValueError) as exc:
        raise _error(f"Cannot read JSON from {path}: {exc}") from exc


def _invalid_number(value: str) -> None:
    raise ValueError(f"Non-finite JSON number {value}")


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".noema-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _relative(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise _error(f"Expected a relative package path, got {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"..", ""} for part in path.parts) or value == ".":
        raise _error(f"Expected a relative package path, got {value!r}")
    return path.as_posix()


def _inside(directory: Path, relative: str) -> Path:
    path = directory / _relative(relative)
    if not path.resolve().is_relative_to(directory.resolve()):
        raise _error(f"Package file escapes its directory: {relative}")
    return path


def _document(path: Path | str) -> Path:
    path = Path(path).expanduser().resolve()
    return path / "component.json" if path.is_dir() else path


def _aliases(metadata: dict) -> list[str]:
    if not isinstance(metadata, dict):
        raise _error("Component metadata must be an object")
    aliases = metadata.get("aliases", [])
    if not isinstance(aliases, list) or any(
            not isinstance(alias, str) or not alias.strip() for alias in aliases):
        raise _error("Metadata aliases must be an array of nonempty strings")
    return aliases


def _definition(value: dict) -> dict:
    if not isinstance(value, dict):
        raise _error("A component definition must be an object")
    result = deepcopy(value)
    result.pop("revision", None)
    result.pop("assets", None)
    if result.setdefault("format", FORMAT) != FORMAT:
        raise _error(f"Expected component format {FORMAT}")
    for key in ("id", "version"):
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise _error(f"A component requires a nonempty {key}")
    for key in ("inputs", "outputs", "dependencies", "materials", "delivery", "components"):
        if key in result and not isinstance(result[key], dict):
            raise _error(f"Component {key} must be an object")
    for key in ("process", "claims", "cases"):
        if key in result and not isinstance(result[key], list):
            raise _error(f"Component {key} must be an array")
    _aliases(result.get("metadata", {}))
    for direction in ("inputs", "outputs"):
        for name, contract in result.get(direction, {}).items():
            if not isinstance(name, str) or not name or not isinstance(contract, dict):
                raise _error(f"Invalid {direction} port {name!r}")
            if not isinstance(contract.get("concept"), str) or not contract["concept"]:
                raise _error(f"Port {name} requires a concept")
            if "schema" in contract and not isinstance(contract["schema"], (dict, bool)):
                raise _error(f"Port {name} requires a JSON Schema object or boolean")
            if "semantics" in contract and not isinstance(contract["semantics"], dict):
                raise _error(f"Port {name} semantics must be an object")
    try:
        canonical(result)
    except (ValueError, TypeError) as exc:
        raise _error(f"Component is not finite JSON: {exc}") from exc
    return result


def _assets(definition: dict, directory: Path, *, fixed: Component | None = None) -> dict[str, str]:
    paths: dict[str, str | None] = {}
    materials = definition.get("materials", {})

    def add(value: Any, aliases: frozenset[str] = frozenset()) -> None:
        if isinstance(value, str):
            if value.startswith("sha256:"):
                return
            if value in materials:
                material = materials[value]
                if material != value:
                    if value in aliases:
                        raise _error(f"Cyclic material alias {value}")
                    add(material, aliases | {value})
                    return
            paths.setdefault(_relative(value), None)
        elif isinstance(value, dict):
            if set(value) == {"artifact"}:
                if not isinstance(value["artifact"], str) or not value["artifact"].startswith("sha256:"):
                    raise _error("An artifact selector requires a sha256 content reference")
                return
            if "path" in value or "file" in value:
                name = _relative(value.get("path", value.get("file")))
                expected = value.get("digest", value.get("sha256"))
                if expected is not None and not str(expected).startswith("sha256:"):
                    expected = "sha256:" + str(expected)
                previous = paths.get(name)
                if previous is not None and expected is not None and expected != previous:
                    raise _error(f"Conflicting asset fingerprints for {name}")
                paths[name] = expected or previous
            elif "material" in value:
                if value["material"] not in materials:
                    raise _error(f"Unknown material {value['material']}")
                add(value["material"], aliases)
            elif "source" in value:
                add(value["source"], aliases)
            else:
                for key, item in value.items():
                    if key == "artifact":
                        continue
                    add(item, aliases)
        elif isinstance(value, list):
            for item in value:
                add(item, aliases)

    def driver(value: Any) -> None:
        if not isinstance(value, dict):
            raise _error("An executable driver must be an object")
        for field in ("source", "main"):
            if field in value:
                add(value[field])
        for field in ("resources", "modules", "files"):
            for source in value.get(field, {}).values():
                add(source)

    def process(steps: list) -> None:
        for step in steps:
            if not isinstance(step, dict):
                raise _error("A process step must be an object")
            if "driver" in step:
                driver(step["driver"])
            if "checker" in step:
                driver(step["checker"])
            slot = step.get("slot", {}).get("contract", {})
            original = slot.get("original", {}) if isinstance(slot, dict) else {}
            if isinstance(original, dict):
                if "driver" in original:
                    driver(original["driver"])
                if "checker" in original:
                    driver(original["checker"])
                for nested in ("body", "default"):
                    process(original.get(nested, []))
            for field in ("body", "default"):
                process(step.get(field, []))
            for field in ("cases", "branches"):
                for branch in step.get(field, {}).values():
                    process(branch)

    for material in materials.values():
        add(material)
    process(definition.get("process", []))
    for declaration in [*definition.get("claims", []), *definition.get("cases", [])]:
        if isinstance(declaration, dict) and "checker" in declaration:
            driver(declaration["checker"])
    for group in definition.get("delivery", {}).values():
        if not isinstance(group, dict):
            raise _error("A delivery group must be an object")
        files = group.get("files", {})
        for source in files.values():
            add(source)
        for key in ("entry", "license"):
            if key in group:
                add(files.get(group[key], group[key]))
    result = {}
    for name, expected in sorted(paths.items()):
        path = _inside(Path(fixed.directory) if fixed and name in fixed.assets else directory, name)
        if not path.is_file():
            raise _error(f"Missing component asset {name}")
        actual = digest(path.read_bytes())
        if expected is not None and actual != expected:
            raise _error(f"Component asset fingerprint mismatch: {name}")
        result[name] = actual
    for sibling in definition.get("components", {}).values():
        if not isinstance(sibling, dict) or "components" in sibling:
            raise _error("Local definitions must be nonrecursive component objects")
        for name, fingerprint in _assets(sibling, directory, fixed=fixed).items():
            if name in result and result[name] != fingerprint:
                raise _error(f"Conflicting local component asset {name}")
            result[name] = fingerprint
    return dict(sorted(result.items()))


def extend(component: Component, definition: dict, directory: Path, destination: Path) -> Component:
    """Pin the existing implementation and resolve only added files in the project."""
    assets = _assets(definition, directory, fixed=component)
    for name, expected in assets.items():
        source = _inside(Path(component.directory) if name in component.assets else directory, name)
        raw = source.read_bytes()
        if digest(raw) != expected or (name in component.assets and component.assets[name] != expected):
            raise ContractError(f"Program material changed while extending the process: {name}")
        target = _inside(destination, name)
        _write(target, raw)
    return freeze(definition, destination)


def freeze(definition: dict, directory: Path | str) -> Component:
    """Freeze an inline definition using the same rules as a package document."""
    directory = Path(directory).expanduser().resolve()
    normalized = _definition(definition)
    assets = _assets(normalized, directory)
    revision = digest({"definition": normalized, "assets": assets})
    if definition.get("revision", revision) != revision:
        raise _error(f"Component revision mismatch: {normalized['id']}")
    if "assets" in definition and definition["assets"] != assets:
        raise _error(f"Component asset manifest mismatch: {normalized['id']}")
    return Component(normalized["id"], revision, normalized, str(directory), assets)


def _read_package(path: Path | str) -> tuple[str, dict[str, Component]]:
    document = _document(path)
    value = _json(document)
    if not isinstance(value, dict) or value.get("format") != FORMAT:
        raise _error(f"Expected component format {FORMAT} in {document}")
    multiple = isinstance(value.get("components"), list)
    definitions = value["components"] if multiple else [value]
    if not isinstance(definitions, list) or not definitions:
        raise _error("A package must contain at least one component")
    raw = {}
    for definition in definitions:
        if isinstance(definition, dict) and multiple:
            definition = {"format": FORMAT, **definition}
            if "materials" in value:
                definition["materials"] = {**value["materials"], **definition.get("materials", {})}
        normalized = _definition(definition)
        if normalized["id"] in raw:
            raise _error(f"Duplicate component id in package: {normalized['id']}")
        if multiple:
            normalized.pop("components", None)
        raw[normalized["id"]] = normalized
    result: dict[str, Component] = {}
    for definition in definitions:
        normalized = raw[definition["id"]]
        if multiple:
            normalized = {**normalized, "components": deepcopy(raw)}
        definition = {**normalized, **{key: definition[key] for key in ("revision", "assets")
                                      if key in definition}}
        component = freeze(definition, document.parent)
        result[component.id] = component
    if not multiple and value.get("components"):
        siblings = next(iter(result.values())).definition["components"]
        for identity, definition in siblings.items():
            result.setdefault(identity, freeze({**definition, "components": siblings}, document.parent))
    for component in result.values():
        for reference in component.definition.get("dependencies", {}).values():
            if isinstance(reference, str) and reference.startswith("#"):
                if reference[1:] not in result:
                    raise _error(f"Unknown local component {reference}")
            elif isinstance(reference, dict) and "local" in reference:
                if reference["local"] not in component.definition.get("components", {}):
                    raise _error(f"Unknown local component {reference['local']}")
    main = value.get("main", value.get("id", next(iter(result))))
    if isinstance(main, str) and main.startswith("#"):
        main = main[1:]
    if main not in result:
        raise _error(f"Unknown package main component {main}")
    return main, result


def package(path: Path | str) -> dict[str, Component]:
    """Load every definition in one current-format package."""
    return _read_package(path)[1]


def load(path: Path | str) -> Component:
    main, components = _read_package(path)
    return components[main]


def pin_files(component: Component, available: dict[str, Component]) -> Component:
    """Replace author-relative dependencies with exact references before relocation."""
    visited = {}

    def pin(current, ancestors):
        identity = current.directory, current.revision
        if identity in ancestors:
            raise _error("Recursive components must share a package and use local references")
        if identity in visited:
            return visited[identity]
        resolved = {}
        for alias, reference in current.definition.get("dependencies", {}).items():
            if (not isinstance(reference, str) or reference.startswith("#")
                    or reference in ("self", current.id)):
                continue
            path = Path(current.directory) / reference
            if not path.exists():
                continue
            child = pin(load(path), ancestors | {identity})
            available[child.id + "@" + child.revision] = child
            resolved[alias] = {"id": child.id, "revision": child.revision}
        if resolved:
            definition = deepcopy(current.definition)
            definition["dependencies"].update(resolved)
            current = freeze(definition, current.directory)
        visited[identity] = current
        return current

    return pin(component, set())


def _library(path: Path | str) -> tuple[Path, dict]:
    path = Path(path).expanduser().resolve()
    manifest_path = path if path.is_file() else path / "library.json"
    manifest = _json(manifest_path)
    if not isinstance(manifest, dict) or manifest.get("format") != LIBRARY_FORMAT:
        raise _error(f"Expected library format {LIBRARY_FORMAT} in {manifest_path}")
    entries = manifest.get("entries")
    if not isinstance(entries, list):
        raise _error("Library entries must be an array")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or not all(entry.get(k) for k in ("id", "revision", "path")):
            raise _error("Each library entry requires id, revision and path")
        _inside(manifest_path.parent, entry["path"])
        identity = entry["id"], entry["revision"]
        if identity in seen:
            raise _error(f"Duplicate library entry {identity}")
        seen.add(identity)
    return manifest_path.parent, manifest


def _libraries(libraries: Iterable[Path | str] | Path | str) -> list[Path | str]:
    return [libraries] if isinstance(libraries, (str, Path)) else list(libraries)


def _entry(directory: Path, entry: dict) -> Component:
    document = _inside(directory, entry["path"])
    if "package_digest" in entry and digest(document.read_bytes()) != entry["package_digest"]:
        raise _error(f"Component package fingerprint mismatch: {entry['id']}")
    component = package(document).get(entry["id"])
    if component is None or component.revision != entry["revision"]:
        raise _error(f"Library component fingerprint mismatch: {entry['id']}")
    if "assets" in entry and component.assets != entry["assets"]:
        raise _error(f"Library asset manifest mismatch: {entry['id']}")
    return component


def resolve(reference: str | dict, libraries: list, *, local: dict | None = None) -> Component:
    """Resolve one explicit identity or path, rejecting ambiguous identities."""
    local = local or {}
    if isinstance(reference, str):
        if reference in local:
            return local[reference]
        if reference.startswith("#"):
            if reference[1:] in local:
                return local[reference[1:]]
            matches = [component for component in local.values()
                       if component.id == reference[1:]]
            if len(matches) == 1:
                return matches[0]
            raise _error(f"Unknown local component {reference}")
        if reference == "self":
            if len(local) == 1:
                return next(iter(local.values()))
            raise _error("self requires the owning component in the local mapping")
        path = Path(reference).expanduser()
        if path.exists():
            return load(path)
        identity, revision = reference, None
    elif isinstance(reference, dict):
        identity, revision = reference.get("id"), reference.get("revision")
        if not isinstance(identity, str) or not isinstance(revision, str):
            raise _error("A pinned component reference requires id and revision")
    else:
        raise _error("A component reference must be a path, id or pinned object")
    found = {}
    for component in local.values():
        if component.id == identity and (revision is None or component.revision == revision):
            found[component.revision] = component
    for library in _libraries(libraries):
        directory, manifest = _library(library)
        for entry in manifest["entries"]:
            if entry["id"] == identity and (revision is None or entry["revision"] == revision):
                found[entry["revision"]] = _entry(directory, entry)
    if len(found) != 1:
        raise _error(f"Expected exactly one component for {reference!r}, found {len(found)}")
    return next(iter(found.values()))


def _metadata(component: Component, path: str, package_digest: str) -> dict:
    definition = component.definition
    result = {key: deepcopy(definition[key]) for key in
              ("version", "title", "scope", "promise", "sources", "inputs", "outputs", "claims")
              if key in definition}
    if "aliases" in definition.get("metadata", {}):
        result["metadata"] = {"aliases": deepcopy(definition["metadata"]["aliases"])}
    return {**result, "id": component.id, "revision": component.revision, "path": path,
            "assets": component.assets, "package_digest": package_digest}


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def _search_descriptors(metadata: dict) -> dict[str, list[tuple[str, ...]]]:
    def descriptors(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for text in value.values():
                if isinstance(text, str):
                    yield text

    fields = {key: list(descriptors(metadata.get(key)))
              for key in ("id", "title", "scope", "promise")}
    fields["aliases"] = [*_aliases(metadata.get("metadata", {})),
                         *_aliases({"aliases": metadata.get("aliases", [])})]
    fields["concept"] = list(metadata.get("concepts", []))
    fields["relation"] = list(metadata.get("relations", []))
    for direction in ("inputs", "outputs"):
        fields["concept"].extend(port["concept"]
                                 for port in metadata.get(direction, {}).values()
                                 if isinstance(port.get("concept"), str))
    fields["relation"].extend(claim["relation"] for claim in metadata.get("claims", [])
                              if isinstance(claim.get("relation"), str))
    return {name: [tokens for text in texts if (tokens := _tokens(text))]
            for name, texts in fields.items()}


def _search_fields(metadata: dict) -> list[tuple[str, ...]]:
    return [field for fields in _search_descriptors(metadata).values() for field in fields]


def _search_query(query: str | None) -> tuple[str, ...] | None:
    if query is None:
        return None
    if not isinstance(query, str) or not (tokens := _tokens(query)):
        raise _error("A discovery query requires nonempty text tokens")
    return tokens


def _search_rank(fields: list[tuple[str, ...]], query: tuple[str, ...] | None) -> int | None:
    if query is None:
        return 0
    if not set(query).issubset(token for field in fields for token in field):
        return None
    for field in fields:
        if any(field[start:start + len(query)] == query
               for start in range(len(field) - len(query) + 1)):
            return 0
    return 1


def _match(metadata: dict, query: tuple[str, ...] | None, *, concept: str | None = None,
           relation: str | None = None) -> dict:
    descriptors = _search_descriptors(metadata)
    tokens = set(query or ())
    matched = {name for name, fields in descriptors.items()
               if any(tokens.intersection(field) for field in fields)}
    filters = {name: value for name, value in (("concept", concept), ("relation", relation))
               if value is not None}
    matched.update(filters)
    return {"query": " ".join(query) if query is not None else None,
            "fields": [name for name in
                       ("id", "title", "aliases", "scope", "promise", "concept", "relation")
                       if name in matched],
            "rank": _search_rank([field for fields in descriptors.values() for field in fields],
                                 query), **filters}


def _page_bounds(offset: int, limit: int) -> None:
    if type(offset) is not int or offset < 0:
        raise _error("A discovery offset must be a nonnegative integer")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise _error("A discovery limit must be an integer from 1 through 100")


def _page(items: list[dict], offset: int, limit: int, total: int) -> dict:
    return {"items": items, "offset": offset, "limit": limit, "total": total,
            "next_offset": offset + len(items) if offset + len(items) < total else None}


def _summary(entry: dict) -> dict:
    result = {key: deepcopy(entry[key]) for key in
              ("id", "revision", "version", "title", "scope", "promise") if key in entry}
    result["aliases"] = deepcopy(_aliases(entry.get("metadata", {})))
    for direction in ("inputs", "outputs"):
        result[direction] = {name: {"concept": port["concept"]}
                             for name, port in sorted(entry.get(direction, {}).items())}
    result["claims"] = [{key: deepcopy(claim[key]) for key in
                         ("id", "title", "relation", "scope", "required", "expected", "checks")
                         if key in claim} for claim in entry.get("claims", [])]
    return result


def discover(libraries: list, query: str | None = None, concept: str | None = None,
             relation: str | None = None, *, offset: int = 0, limit: int = 20) -> dict:
    """Filter manifest metadata without loading implementation files."""
    _page_bounds(offset, limit)
    normalized = _search_query(query)
    for field, value in (("concept", concept), ("relation", relation)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise _error(f"A discovery {field} requires a nonempty name")
    result = {}
    for library in _libraries(libraries):
        _, manifest = _library(library)
        for entry in manifest["entries"]:
            ports = [*entry.get("inputs", {}).values(), *entry.get("outputs", {}).values()]
            if concept is not None and not any(port.get("concept") == concept for port in ports):
                continue
            if relation is not None and not any(claim.get("relation") == relation
                                                for claim in entry.get("claims", [])):
                continue
            rank = _search_rank(_search_fields(entry), normalized)
            if rank is None:
                continue
            result[entry["id"], entry["revision"]] = rank, {
                **_summary(entry), "match": _match(entry, normalized, concept=concept,
                                                  relation=relation)}
    ordered = sorted(result, key=lambda key: (result[key][0], *key))
    return _page([result[key][1] for key in ordered[offset:offset + limit]],
                 offset, limit, len(ordered))


def describe(reference: str | dict, libraries: list = ()) -> dict:
    """Verify the selected package and return its complete pinned declaration."""
    component = resolve(reference, libraries)
    return {**deepcopy(component.definition), "revision": component.revision,
            "assets": deepcopy(component.assets)}


def _siblings(component: Component) -> dict[str, Component]:
    raw = component.definition.get("components")
    if raw:
        return {identity: freeze({**definition, "components": raw}, component.directory)
                for identity, definition in raw.items()}
    return {component.id: component}


def _dependency(component: Component, reference: str | dict, libraries: list,
                local: dict[str, Component]) -> Component:
    if reference in ("self", component.id):
        return component
    if isinstance(reference, dict) and "local" in reference:
        reference = "#" + reference["local"]
    if isinstance(reference, str) and not reference.startswith("#"):
        path = Path(component.directory) / reference
        if path.exists():
            return load(path)
    return resolve(reference, libraries, local=local)


def _delivery_dependencies(component: Component, definition: dict) -> list[tuple[Any, str | None]]:
    declared = component.definition.get("dependencies", {})
    dependencies = definition.get("dependencies", {alias: None for alias in declared})
    result = []
    if isinstance(dependencies, dict):
        for alias, value in dependencies.items():
            if alias in declared:
                selected = value if isinstance(value, str) else (value or {}).get("group")
                result.append((declared[alias], selected))
            else:
                reference = value.get("component", value) if isinstance(value, dict) else value
                selected = value.get("group") if isinstance(value, dict) else None
                result.append((declared.get(reference, reference) if isinstance(reference, str)
                               else reference, selected))
    elif isinstance(dependencies, list):
        for value in dependencies:
            reference = value.get("component", value) if isinstance(value, dict) else value
            selected = value.get("group") if isinstance(value, dict) else None
            result.append((declared.get(reference, reference) if isinstance(reference, str)
                           else reference, selected))
    else:
        raise _error("Delivery dependencies must be an array or object")
    return result


def _closure(roots: Iterable[Component], libraries: list, local: dict | None = None) -> list[Component]:
    available = dict(local or {})
    pending = [pin_files(item, available) for item in roots]
    found = {}
    available.update({item.id + "@" + item.revision: item for item in pending})
    while pending:
        component = pending.pop()
        identity = component.id, component.revision
        if identity in found:
            continue
        actual = freeze(component.definition, component.directory)
        if actual.revision != component.revision or actual.assets != component.assets:
            raise _error(f"Component changed since loading: {component.id}")
        found[identity] = component
        siblings = {**available, **_siblings(component)}
        for reference in component.definition.get("dependencies", {}).values():
            pending.append(_dependency(component, reference, libraries, siblings))
        for group in component.definition.get("delivery", {}).values():
            for reference, _ in _delivery_dependencies(component, group):
                pending.append(_dependency(component, reference, libraries, siblings))
    return [found[key] for key in sorted(found)]


def _install(components: list[Component], library_path: Path | str) -> dict:
    directory = Path(library_path).expanduser().resolve()
    manifest_path = directory / "library.json"
    manifest = _library(directory)[1] if manifest_path.exists() else {
        "format": LIBRARY_FORMAT, "entries": []}
    entries = {(entry["id"], entry["revision"]): entry for entry in manifest["entries"]}
    for component in components:
        identity = component.id, component.revision
        if identity in entries:
            _entry(directory, entries[identity])
            continue
        payload = {**component.definition, "revision": component.revision, "assets": component.assets}
        data = canonical(payload)
        relative = f"components/{digest(data)[7:]}/component.json"
        destination = _inside(directory, relative)
        for name, fingerprint in component.assets.items():
            source = _inside(Path(component.directory), name)
            content = source.read_bytes()
            if digest(content) != fingerprint:
                raise _error(f"Component asset changed during publication: {name}")
            _write(_inside(destination.parent, name), content)
        _write(destination, data)
        metadata = _metadata(component, relative, digest(data))
        entries[identity] = metadata
    result = {**manifest, "entries": [entries[key] for key in sorted(entries)]}
    _write(manifest_path, canonical(result))
    return result


def publish(component_path: Component | Path | str, library_path: Path | str) -> dict:
    """Publish the package and its exact dependency closure into a local library."""
    members = _siblings(component_path) if isinstance(component_path, Component) else package(component_path)
    libraries = [library_path] if (Path(library_path) / "library.json").exists() else []
    components = _closure(members.values(), libraries, members)
    return _install(components, library_path)


def delivery(component: Component, destination: Path | str, group: str | None = None, *,
             libraries: list = (), local: dict | None = None) -> dict:
    """Copy explicit delivery files and recursively declared dependency deliveries."""
    destination = Path(destination).expanduser().resolve()
    closure = _closure([component], _libraries(libraries), local)
    by_identity = {(item.id, item.revision): item for item in closure}
    files: dict[str, str] = {}
    delivered = []
    visited = set()

    def copy(owner: Component, source: str, target: str) -> None:
        source, target = _relative(source), _relative(target)
        if source not in owner.assets:
            raise _error(f"Delivery file is not a fixed asset: {source}")
        content = _inside(Path(owner.directory), source).read_bytes()
        if digest(content) != owner.assets[source]:
            raise _error(f"Delivery asset changed: {source}")
        if target in files and files[target] != owner.assets[source]:
            raise _error(f"Conflicting delivery destination {target}")
        existing = _inside(destination, target)
        if existing.exists() and digest(existing.read_bytes()) != owner.assets[source]:
            raise _error(f"Delivery would overwrite a different file: {target}")
        _write(existing, content)
        files[target] = owner.assets[source]

    def deliver(owner: Component, selected: str | None, prefix: str = "") -> None:
        groups = owner.definition.get("delivery", {})
        if selected is not None and selected not in groups:
            raise _error(f"Unknown delivery group {selected!r} in {owner.id}")
        choices = [selected] if selected is not None else sorted(groups)
        if not choices:
            raise _error(f"Component has no delivery groups: {owner.id}")
        for name in choices:
            identity = owner.id, owner.revision, name
            if identity in visited:
                continue
            visited.add(identity)
            definition = groups[name]
            if not isinstance(definition, dict):
                raise _error(f"Invalid delivery group {name}")
            base = prefix or (f"{name}/" if len(choices) > 1 else "")
            mapping = dict(definition.get("files", {}))
            for key in ("entry", "license"):
                if not isinstance(definition.get(key), str):
                    raise _error(f"Delivery group {name} requires {key}")
                source = definition[key]
                if source not in mapping:
                    mapping[source] = source
            for target, source in mapping.items():
                copy(owner, source, base + _relative(target))
            entry = base + definition["entry"]
            license_file = base + definition["license"]
            delivered.append({"id": owner.id, "revision": owner.revision, "group": name,
                              "entry": entry, "license": license_file,
                              "files": {base + target: files[base + target] for target in mapping},
                              **{key: deepcopy(value) for key, value in definition.items()
                                 if key not in {"entry", "license", "files", "dependencies"}}})
            for reference, child_group in _delivery_dependencies(owner, definition):
                child = _dependency(owner, reference, _libraries(libraries),
                                    {**_siblings(owner), **(local or {})})
                child = by_identity[child.id, child.revision]
                if not child.definition.get("delivery"):
                    continue
                deliver(child, child_group, base)

    deliver(component, group)
    manifest = {"format": DELIVERY_FORMAT, "component": {"id": component.id,
                "revision": component.revision}, "groups": delivered, "files": files,
                "components": [{"id": item.id, "revision": item.revision} for item in closure]}
    _write(destination / "delivery.json", canonical(manifest))
    return manifest


def artifact_refs(value: Any, field: str = "") -> set[str]:
    """Read content references, keeping value/revision fingerprints separate."""
    result = set()
    if isinstance(value, dict):
        if set(value) == {"artifact"}:
            reference = value["artifact"]
            if not isinstance(reference, str) or not reference.startswith("sha256:"):
                raise _error("An artifact selector requires a sha256 content reference")
            return {reference}
        for key, item in material_items(value):
            if (key in {"ref", "record"} or field in {"assets", "artifacts"}) \
                    and isinstance(item, str) and item.startswith("sha256:"):
                result.add(item)
            if key in {"driver", "checker"} and isinstance(item, dict):
                sources = [item.get("main"), item.get("source"),
                           *item.get("resources", {}).values(), *item.get("modules", {}).values()]
                result.update(ref for ref in sources if isinstance(ref, str) and ref.startswith("sha256:"))
            result.update(artifact_refs(item, key))
    elif isinstance(value, list):
        for item in value:
            result.update(artifact_refs(item, field))
    elif field in {"assets", "artifacts"} and isinstance(value, str) and value.startswith("sha256:"):
        result.add(value)
    return result


def _snapshot_refs(raw: bytes) -> set[str]:
    # Only a program snapshot declares nested materials. A JSON data file can
    # contain arbitrary domain fields named 'ref' or 'record'.
    if not raw.lstrip().startswith(b"{"):
        return set()
    try:
        value = json.loads(raw)
    except ValueError:
        return set()
    if isinstance(value, dict) and {"root", "components", "fingerprint", "bindings"} <= value.keys():
        return artifact_refs(value)
    return set()


def _record_bytes(record: dict | bytes | Path) -> tuple[bytes, Any]:
    data = record if isinstance(record, bytes) else record.read_bytes() if isinstance(record, Path) \
        else canonical(record)
    try:
        value = json.loads(data, parse_constant=_invalid_number)
    except (ValueError, TypeError) as exc:
        raise _error(f"Bundle run records must contain finite JSON: {exc}") from exc
    return data, value


def export_bundle(items: Any, destination: Path | str, *, libraries: list = (),
                  runs: Iterable[dict | bytes | Path] = (), local: dict | None = None,
                  artifacts: dict[str, bytes | Path] | None = None) -> dict:
    """Export components or a Program and JSON run records to a portable directory."""
    roots: list[Component] = []
    records = list(runs)
    values = items if isinstance(items, (list, tuple, set)) else [items]
    for item in values:
        if isinstance(item, Program):
            roots.extend(item.components.values())
            roots.append(item.root)
        elif isinstance(item, Component):
            roots.append(item)
        elif isinstance(item, dict) and not (set(item) <= {"id", "revision"} and "id" in item):
            records.append(item)
        else:
            roots.append(resolve(item, _libraries(libraries), local=local))
    components = _closure(roots, _libraries(libraries), local)
    objects = {}
    required = set()
    prepared_records = [_record_bytes(record) for record in records]
    for _, record in prepared_records:
        required.update(artifact_refs(record))
    for component in components:
        required.update(artifact_refs(component.definition))
        for name, fingerprint in component.assets.items():
            raw = _inside(Path(component.directory), name).read_bytes()
            if digest(raw) != fingerprint:
                raise _error(f"Component asset changed during export: {name}")
            objects[fingerprint] = raw
    for reference, value in (artifacts or {}).items():
        raw = value if isinstance(value, bytes) else Path(value).read_bytes()
        if digest(raw) != reference:
            raise _error(f"Bundle artifact fingerprint mismatch: {reference}")
        objects[reference] = raw
    for raw in objects.values():
        required.update(_snapshot_refs(raw))
    missing = required - set(objects)
    if missing:
        raise _error(f"Missing bundle artifacts: {', '.join(sorted(missing))}")
    destination = Path(destination).expanduser().resolve()
    if destination.exists() and any(destination.iterdir()):
        raise _error("A bundle destination must be empty")
    _install(components, destination)
    record_paths = []
    for data, _ in prepared_records:
        relative = f"runs/{digest(data)[7:]}.json"
        _write(destination / relative, data)
        if relative not in record_paths:
            record_paths.append(relative)
    object_paths = {}
    for reference, raw in sorted(objects.items()):
        relative = f"objects/{reference[7:]}"
        _write(destination / relative, raw)
        object_paths[reference] = relative
    inventory = {path.relative_to(destination).as_posix(): digest(path.read_bytes())
                 for path in sorted(destination.rglob("*")) if path.is_file()}
    manifest = {"format": BUNDLE_FORMAT, "components": [{"id": item.id, "revision": item.revision}
                for item in components], "runs": record_paths, "objects": object_paths,
                "files": inventory}
    _write(destination / "bundle.json", canonical(manifest))
    return manifest


def import_bundle(bundle: Path | str, library_path: Path | str) -> dict:
    """Verify every bundle byte before installing its component dependency closure."""
    bundle = Path(bundle).expanduser().resolve()
    if bundle.is_file():
        bundle = bundle.parent
    manifest = _json(bundle / "bundle.json")
    if not isinstance(manifest, dict) or manifest.get("format") != BUNDLE_FORMAT:
        raise _error(f"Expected bundle format {BUNDLE_FORMAT}")
    files = manifest.get("files")
    if not isinstance(files, dict) or "library.json" not in files or "bundle.json" in files:
        raise _error("A bundle requires a file fingerprint manifest")
    if not isinstance(manifest.get("objects"), dict) or not isinstance(manifest.get("runs"), list):
        raise _error("A bundle requires an object index and run records")
    actual = {path.relative_to(bundle).as_posix() for path in bundle.rglob("*") if path.is_file()}
    if actual != set(files) | {"bundle.json"}:
        raise _error("Bundle file inventory mismatch")
    for relative, fingerprint in files.items():
        if digest(_inside(bundle, relative).read_bytes()) != fingerprint:
            raise _error(f"Bundle file fingerprint mismatch: {relative}")
    _, library = _library(bundle)
    roots = [_entry(bundle, entry) for entry in library["entries"]]
    declared = {(item["id"], item["revision"]) for item in manifest.get("components", [])}
    if len(declared) != len(manifest["components"]) or declared != {(item.id, item.revision) for item in roots}:
        raise _error("Bundle component inventory mismatch")
    closure = _closure(roots, [bundle])
    objects = {}
    required = set()
    for reference, relative in manifest.get("objects", {}).items():
        if relative not in files or relative != f"objects/{reference[7:]}":
            raise _error(f"Unfixed bundle artifact {reference}")
        raw = _inside(bundle, relative).read_bytes()
        if digest(raw) != reference:
            raise _error(f"Bundle artifact fingerprint mismatch: {reference}")
        objects[reference] = {"path": str(_inside(Path(library_path).resolve(), relative)), "size": len(raw)}
        required.update(_snapshot_refs(raw))
    records = []
    for relative in manifest.get("runs", []):
        if relative not in files or not relative.startswith("runs/") or not relative.endswith(".json"):
            raise _error(f"Unfixed bundle run {relative}")
        raw, value = _record_bytes(_inside(bundle, relative))
        required.update(artifact_refs(value))
        records.append({"ref": digest(raw), "path": str(_inside(Path(library_path).resolve(), relative)),
                        "record": value})
    for component in closure:
        required.update(component.assets.values())
        required.update(artifact_refs(component.definition))
    if required - set(objects):
        raise _error("Bundle has missing referenced artifacts")
    installed = _install(closure, library_path)
    for relative in [*manifest.get("runs", []), *manifest.get("objects", {}).values()]:
        _write(_inside(Path(library_path).resolve(), relative), _inside(bundle, relative).read_bytes())
    return {"format": BUNDLE_FORMAT, "components": manifest["components"], "run_records": records,
            "objects": objects, "library": installed}
