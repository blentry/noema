"""Resolve declared implementation materials without running them or copying a workspace."""

from graphlib import TopologicalSorter
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from pyoxigraph import Literal, NamedNode, Quad

from . import graph_workspace as ws
from .knowledge import Facts, n
from .rdf import RDF, RDF_TYPE


def _one(facts, node, key, kind=Literal):
    items = facts.values(node, n(key))
    if (
        len(items) != 1
        or not isinstance(value := next(iter(items)), kind)
        or not value.value.strip()
    ):
        raise ValueError(f"Expected one {key} on {node}")
    return value


def _resource_name(value):
    path = Path(value)
    if (
        not path.parts
        or path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != value
        or path.parts[0] == "manifest.json"
        or "\\" in value
        or "\0" in value
    ):
        raise ValueError(f"Invalid implementation resource name: {value!r}")
    return value


def _offering(facts, owner, item):
    component, component_graph = owner, facts.graph
    if facts.values(owner, n("implements")):
        component = _one(facts, owner, "implements", NamedNode)
        component_graph = _one(facts, owner, "componentGraph", NamedNode)
    if n("ImplementationMaterial") not in facts.values(item, RDF_TYPE):
        raise ValueError(f"Expected an ImplementationMaterial at {item}")
    entry = _one(facts, item, "entryFile").value
    license_file = _one(facts, item, "licenseFile").value
    env = _one(facts, item, "environment")
    if (
        env.datatype != NamedNode(RDF + "JSON")
        or not isinstance(environment := json.loads(env.value), dict)
        or not environment
    ):
        raise ValueError(f"Expected a JSON environment declaration on {item}")
    resources = {}
    for asset in facts.values(item, n("resource")):
        name = _resource_name(_one(facts, asset, "name").value)
        source = _one(facts, asset, "source", NamedNode).value
        if name in resources or not re.fullmatch(r"urn:noema:blob:sha256:[a-f0-9]{64}", source):
            raise ValueError(f"Duplicate file or missing pinned resource: {name}")
        resources[name] = source.removeprefix("urn:noema:blob:")
    if entry not in resources or license_file not in resources:
        raise ValueError(f"Entry and license must be supplied as resources of {item}")
    dependencies = [
        {
            "graph": _one(facts, dep, "usesGraph", NamedNode).value,
            "implementation": _one(facts, dep, "delivery", NamedNode).value,
        }
        for dep in facts.values(item, n("dependency"))
    ]
    return {
        "graph": facts.graph.value,
        "owner": owner.value,
        "component": component.value,
        "component_graph": component_graph.value,
        "implementation": item.value,
        "entry": entry,
        "function": _one(facts, item, "function").value,
        "environment": environment,
        "license": license_file,
        "resources": dict(sorted(resources.items())),
        "dependencies": sorted(dependencies, key=lambda d: (d["graph"], d["implementation"])),
    }


def offerings(facts, component):
    """Expose revision-local entry contracts to discovery without accessing files."""
    return [_offering(facts, component, item) for item in facts.iris(component, n("delivery"))]


def _manifest(dataset, graph, implementation):
    available = set(ws.available_graphs(dataset, "knowledge"))
    root = graph, implementation
    files, resolved, pending = {}, {}, [root]
    order = TopologicalSorter()
    while pending:
        key = pending.pop()
        if key in resolved:
            continue
        graph, implementation = key
        if graph not in available:
            raise ValueError(f"Unavailable implementation graph: {graph}")
        revision, item = NamedNode(graph), NamedNode(implementation)
        digest = ws.fingerprint(dataset.quads_for_pattern(None, None, None, revision))
        if Quad(revision, ws.DIGEST, Literal(digest), ws.REGISTRY) not in dataset:
            raise ValueError(f"Graph checksum mismatch: {graph}")
        facts = Facts(dataset, revision)
        owners = [
            node
            for node, row in facts.rows.items()
            if item in row.get(n("delivery"), ()) and (RDF_TYPE in row or n("implements") in row)
        ]
        if len(owners) != 1:
            raise ValueError(f"Expected one owner for {item} in {graph}")
        offer = _offering(facts, owners[0], item)
        if offer["component_graph"] not in available:
            raise ValueError(f"Unavailable component graph for {item}")
        contract = NamedNode(offer["component_graph"])
        component = NamedNode(offer["component"])
        if Quad(component, RDF_TYPE, ws.COMPONENT, contract) not in dataset:
            from .validation import component_classes

            classes = component_classes(dataset, ws.semantic_graphs(dataset), ws.COMPONENT)
            if not any(Quad(component, RDF_TYPE, cls, contract) in dataset for cls in classes):
                raise ValueError(f"Missing component {component} in {contract}")
        children = [(dep["graph"], dep["implementation"]) for dep in offer["dependencies"]]
        order.add(key, *children)
        pending.extend(children)
        for name, ref in offer["resources"].items():
            if files.setdefault(name, ref) != ref:
                raise ValueError(f"Conflicting resources at {name}")
        resolved[key] = {**offer, "graph_digest": digest}
    materials = [resolved[key] for key in order.static_order() if key != root]
    return {**resolved[root], "materials": materials, "files": dict(sorted(files.items()))}


def deliver(dataset, workspace, graph, implementation, directory):
    """Stage the full verified tree before installation. Replays never overwrite local edits."""
    manifest = _manifest(dataset, graph, implementation)
    target = Path(directory)
    data = json.dumps(manifest, allow_nan=False, sort_keys=True, indent=2).encode() + b"\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink():
        raise ValueError(f"Expected a delivery directory: {target}")
    with TemporaryDirectory(dir=target.parent) as temporary:
        staging = Path(temporary) / "delivery"
        staging.mkdir()
        (staging / "manifest.json").write_bytes(data)
        for name, ref in manifest["files"].items():
            asset = staging / name
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_bytes(ws.read_blob(workspace, ref))
        if target.exists() and any(target.iterdir()):
            expected = {**manifest["files"], "manifest.json": "sha256:" + sha256(data).hexdigest()}
            current = {}
            for path in target.rglob("*"):
                if path.is_symlink():
                    raise ValueError(f"Unexpected link in delivery: {path}")
                if not path.is_dir():
                    current[path.relative_to(target).as_posix()] = (
                        "sha256:" + sha256(path.read_bytes()).hexdigest()
                    )
            if current != expected:
                raise ValueError(f"Existing delivery differs: {target}")
        else:
            staging.rename(target)
    return manifest
