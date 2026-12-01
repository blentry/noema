"""Pin a local engineering brief, its project-local steps and independent references."""

from pathlib import Path
import json

from . import semantics
from .contracts import validate
from .environment import dependency_manifest
from .project_search import port, validate_domains
from .store import Problem, digest


def output_name(spec):
    item = port(spec)
    return item.get("name", item["type"])


def validate_port(spec, direction=None, *, material=False):
    item = port(spec)
    if direction and "direction" in item and item["direction"] != direction:
        raise Problem("interface_mismatch", f"Expected a project {direction} port")
    default_direction = "in" if "tolerated_input" in item else "out"
    declared = {"name": "value", "direction": direction or default_direction, **item}
    normalized = dict(declared)
    if ":" not in normalized["type"]:
        normalized["type"] = "urn:noema:project:" + normalized["type"]
    validate("port", normalized)
    semantics.pin_ports([declared], material=material, project_local=True)


def _read(base, name):
    try:
        return (base / name).read_bytes()
    except OSError as error:
        raise Problem("reference_unavailable", str(error)) from error


def freeze_files(store, directory, specification):
    item = dict(specification)
    for key in ("source", "reference"):
        if key in item:
            item[key + "_ref"] = store.blob(_read(directory, item.pop(key)))
    for key in ("modules", "dependencies"):
        item[key] = {
            name: store.blob(_read(directory, filename))
            for name, filename in item.get(key, {}).items()
        }
    origins = {}
    for reference in item.pop("holdouts", []):
        ref = store.blob(_read(directory, reference["file"]))
        if ref in origins:
            raise Problem("invalid_request", "Each final reference needs distinct observations")
        origins[ref] = {k: v for k, v in reference.items() if k != "file"}
    item["holdout_refs"] = list(origins)
    item["holdout_origins"] = origins
    return item


def _registered(store, definition, impl):
    ref = digest(definition)
    return {
        "interface": definition["interface"],
        "id": definition["id"] + "@" + definition["version"] + "#" + impl["id"],
        "component": definition["id"],
        "component_ref": ref,
        "realization": impl["id"],
        "inputs": {p["name"]: p for p in definition["interface"]["inputs"]},
        "outputs": {p["name"]: p for p in definition["interface"]["outputs"]},
        "claims": definition["contract"]["post"],
        "effects": "write"
        if set(definition["effects"]) & {"write", "device", "irreversible", "net"}
        else "pure",
    }


def resolve_port(spec, ports):
    """A name can refer to a project declaration or directly to a library type."""
    name = port(spec)["type"]
    if name not in ports:
        return spec
    def refine(shared, extra, path):
        result = dict(shared)
        for key, value in extra.items():
            if key not in shared:
                result[key] = value
            elif isinstance(shared[key], dict) and isinstance(value, dict):
                result[key] = refine(shared[key], value, f"{path}.{key}")
            elif value != shared[key]:
                raise Problem("interface_mismatch", f"{path}.{key} conflicts with its named port")
        return result

    return refine(ports[name], {k: v for k, v in port(spec).items() if k != "type"}, name)


def freeze_step(store, directory, step, catalog, ports):
    validate("project", step, "step")
    step = dict(step)
    for group in ("inputs", "outputs"):
        step[group] = {k: resolve_port(v, ports) for k, v in step[group].items()}
    validate_domains(step)
    for spec in step["inputs"].values():
        validate_port(spec, "in")
    for spec in step["outputs"].values():
        validate_port(spec, "out")
    item = freeze_files(store, directory, step)
    if "component" in item:
        options = [
            c
            for c in catalog.values()
            if c["id"] == item["component"] and c["status"] == "published"
        ]
        if not options:
            raise Problem("reference_unavailable", f"Unknown component {item['component']}")
        definition = max(options, key=lambda c: tuple(map(int, c["version"].split("."))))
        implementations = [
            r for r in definition["realizations"] if r["id"] == item.get("realization", r["id"])
        ]
        if len(implementations) != 1:
            raise Problem("ambiguity", f"Specify a realization for {item['component']}")
        registered = _registered(store, definition, implementations[0])
        for direction in ("inputs", "outputs"):
            if item[direction].keys() != registered[direction].keys():
                raise Problem(
                    "interface_mismatch", f"{step['id']} must bind all {direction} by name"
                )
        item.update(
            {
                k: registered[k]
                for k in ("component_ref", "realization", "effects", "claims", "interface")
            }
        )
        if item.get("map") and item["effects"] == "write":
            raise Problem("invalid_request", "Mapped calls must be replayable calculations")
    if "source_ref" in item and not item.get("effects"):
        item["effects"] = "pure"
    return item


def freeze_material(store, directory, item, ports):
    item = dict(item, type=resolve_port(item["type"], ports))
    validate_port(item["type"], "out", material=True)
    raw = _read(directory, item["file"])
    spec = port(item["type"])
    encoding = (semantics.current().context.encoding(spec["type"]) if ":" in spec["type"]
                else spec.get("encoding", "json"))
    semantics.validate_bytes(raw, dict(port(item["type"]), name="material"), encoding)
    return {**{k: v for k, v in item.items() if k != "file"},
            "blob_ref": store.blob(raw), "encoding": encoding}


def load(store, path):
    snapshot = store.snapshot()
    with semantics.use(store, snapshot):
        return _load(store, path, snapshot)


def _load(store, path, snapshot):
    directory = Path(path).resolve()
    raw = _read(directory, "project.json")
    doc = json.loads(raw)
    validate("project", doc)
    ports = doc.setdefault("ports", {})
    for spec in ports.values():
        validate_port(spec)
    doc["outputs"] = [resolve_port(spec, ports) for spec in doc["outputs"]]
    outputs = [output_name(spec) for spec in doc["outputs"]]
    if len(set(outputs)) != len(outputs):
        raise Problem("ambiguity", "Each project output needs a distinct name or deliverable type")
    for spec in doc["outputs"]:
        validate_port(spec, "out")
    catalog = store.catalog(snapshot)
    steps = {}
    for step in doc["steps"]:
        if step["id"] in steps or step["id"] == "material":
            raise Problem("invalid_request", f"Duplicate or reserved step ID {step['id']}")
        steps[step["id"]] = freeze_step(store, directory, step, catalog, ports)
    for component in catalog.values():
        if component["status"] != "published":
            continue
        for impl in component["realizations"]:
            item = _registered(store, component, impl)
            steps[item["id"]] = item
    materials = {
        name: freeze_material(store, directory, item, ports) for name, item in doc["materials"].items()
    }
    validate_lineage(materials)
    checks = [freeze_files(store, directory, c) for c in doc["checks"]]
    if len({c["id"] for c in checks}) != len(checks):
        raise Problem("invalid_request", "Project claim identifiers must be distinct")
    if any(c["output"] not in outputs for c in checks):
        raise Problem("invalid_request", "Claim names an undeclared deliverable")
    return {
        **doc,
        "source_ref": store.blob(raw),
        "directory": str(directory),
        "registry_key": snapshot,
        "steps": steps,
        "materials": materials,
        "checks": checks,
    }


def validate_lineage(materials):
    from graphlib import CycleError, TopologicalSorter

    sources = {name: item.get("derived_from", []) for name, item in materials.items()}
    if any(source not in materials for parents in sources.values() for source in parents):
        raise Problem("invalid_request", "Material lineage refers to an undeclared material")
    try:
        TopologicalSorter(sources).prepare()
    except CycleError as exc:
        raise Problem("invalid_request", "Material lineage contains a cycle") from exc


def dependencies(store, manifest, order, calls):
    frozen = {}
    for name in order:
        step = manifest["steps"][calls[name]]
        if "component_ref" in step:
            frozen[name] = store.put(
                dependency_manifest(store, step["component_ref"], step["realization"])
            )
        else:
            frozen[name] = store.put(
                {k: step[k] for k in ("source_ref", "modules", "dependencies")}
            )
    return frozen


def write_supplement(store, manifest, section, declaration):
    """Atomically accept a single author edit; replay after a crash accepts the same revision."""
    import os
    from tempfile import NamedTemporaryFile

    directory = Path(manifest["directory"])
    path = directory / "project.json"
    original = store.read(manifest["source_ref"])
    doc = json.loads(original)
    items = doc[section]
    if section == "materials":
        items.update(declaration)
    else:
        index = next((i for i, item in enumerate(items) if item["id"] == declaration["id"]), None)
        if index is None:
            items.append(declaration)
        else:
            items[index] = declaration
    encoded = (json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    current = path.read_bytes()
    if current != encoded:
        if json.loads(current) == doc:
            return store.blob(current)
        if current != original:
            raise Problem(
                "goal_changed", "The authored project changed; start a run of that revision"
            )
        with NamedTemporaryFile(dir=directory, delete=False) as tmp:
            try:
                os.chmod(tmp.name, path.stat().st_mode & 0o777)
                tmp.write(encoded)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return store.blob(encoded)


def promote(store, publication):
    """Publish the pinned project implementation under the author's stable interface."""
    from . import projects
    from .registration import prepare_component, publish_component

    state = projects.read(store, publication["project_ref"])
    manifest = store.get(state["manifest_ref"])
    step = manifest["steps"].get(publication["step_id"])
    if not step or "source_ref" not in step:
        raise Problem("invalid_request", "Select a project-local source step to publish")
    for direction in ("inputs", "outputs"):
        names = {p["name"] for p in publication["interface"][direction]}
        if names != step[direction].keys():
            raise Problem(
                "interface_mismatch", "Published interface must name the implemented ports"
            )
    parameters = publication.get("parameters", {})
    if parameters.keys() != step.get("parameters", {}).keys():
        raise Problem(
            "invalid_request", "Publish a concrete selection for each implementation parameter"
        )
    from .project_search import OPS
    from fractions import Fraction

    for name, domain in step.get("parameters", {}).items():
        value = parameters[name]
        if "choices" in domain:
            if not any(type(v) is type(value) and v == value for v in domain["choices"]):
                raise Problem("invalid_request", f"{name} is outside the declared choices")
        else:
            number = Fraction(str(value))
            if not Fraction(str(domain["min"])) <= number <= Fraction(str(domain["max"])):
                raise Problem("invalid_request", f"{name} is outside the declared range")
            if domain["kind"] == "integer" and number.denominator != 1:
                raise Problem("invalid_request", f"{name} must be an integer")
    for rule in step.get("constraints", []):
        lhs = sum(
            Fraction(str(coef)) * Fraction(str(parameters[k])) for k, coef in rule["terms"].items()
        )
        if not OPS[rule["op"]](lhs, Fraction(str(rule["rhs"]))):
            raise Problem("invalid_request", "Parameters violate the project step constraint")
    binding = {
        "type": "python",
        "function": step.get("function", "run"),
        "modules": step["modules"],
    }
    if "replay" in step:
        binding["replay"] = step["replay"]
    if step.get("dependencies"):
        binding["dependencies"] = {
            "files": [str(store.objects / ref[7:]) for ref in step["dependencies"].values()]
        }
    component = {
        k: publication[k]
        for k in ("id", "version", "title", "summary", "interface", "contract", "license")
    }
    component.update(
        schema="noema.component/3",
        status="draft",
        categories=publication.get("categories", []),
        effects=[step["effects"]],
        provenance={"ref": state["manifest_ref"]},
        realizations=[
            {
                "id": "project",
                "kind": "bound",
                "executor_digest": step["source_ref"],
                "binding": binding,
                "parameters": parameters,
            }
        ],
    )
    return publish_component(store, prepare_component(store, component))
