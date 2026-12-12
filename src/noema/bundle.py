"""Move a closed set of published graphs and their original local materials."""

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pyoxigraph import Literal, NamedNode, Quad, Store

from . import graph_workspace as ws, ontology
from .knowledge import n
from .rdf import RDF, RDF_TYPE


_PINS = {
    n(key)
    for key in (
        "usesGraph",
        "componentGraph",
        "implementationGraph",
        "requirementGraph",
        "assessmentGraph",
        "reasoningGraph",
        "semanticBasis",
        "evidenceGraph",
        "executesPlan",
        "previousExecution",
        "rootGoalGraph",
        "previousStagePlan",
        "goalGraph",
        "execution",
        "shapesGraph",
        "portGraph",
        "comparedRevision",
    )
}
_PROV = "http://www.w3.org/ns/prov#"
_PROVENANCE = {NamedNode(_PROV + p) for p in ("used", "wasDerivedFrom", "wasGeneratedBy")}
_JSON = NamedNode(RDF + "JSON")
_TERMINAL = n("terminalAssessment")
_BLOB = "urn:noema:blob:"


def _digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def _files(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _files(item)
    elif isinstance(value, list):
        for item in value:
            yield from _files(item)
    elif isinstance(value, str) and value.startswith(_BLOB):
        yield value[len(_BLOB) :]


def _closure(store, roots, recipient_imports=None):
    bundled = {NamedNode(m["graph"]): m for m in ontology.modules()}
    known = set(store.named_graphs())
    imports = ontology.ImportIndex(store)
    pending = list(roots)
    graphs, blobs, modules = set(), set(), {}
    while pending:
        graph = pending.pop()
        if graph in graphs or graph.value in modules:
            continue
        if graph not in known or graph == ws.REGISTRY:
            raise ValueError(f"Missing or invalid bundle dependency {graph}")
        if graph in bundled:
            module = bundled[graph]
            modules[graph.value] = module["sha256"]
        else:
            graphs.add(graph)
        # Premises copy asserted triples from other graphs. The reasoning result
        # carries the authoritative source pins for that copy.
        premises = graph.value.startswith("urn:noema:graph:premises:")
        for q in store.quads_for_pattern(None, None, None, graph):
            obj = q.object
            for term in (q.subject, obj):
                if isinstance(term, NamedNode) and term.value.startswith(_BLOB):
                    blobs.add(term.value[len(_BLOB) :])
            if isinstance(obj, Literal) and obj.datatype == _JSON:
                blobs.update(_files(json.loads(obj.value)))
            if premises:
                continue
            if q.predicate == ontology.OWL_IMPORTS:
                owners = set(imports.resolve(obj))
                if len(owners) != 1 or (
                    recipient_imports and set(recipient_imports.resolve(obj)) - owners
                ):
                    raise ValueError(f"Unresolved or ambiguous bundle import {obj}")
                pending.append(NamedNode(owners.pop()))
            elif q.predicate in _PINS:
                if not isinstance(obj, NamedNode):
                    raise ValueError(f"Expected a graph IRI for {q.predicate} in {graph}")
                pending.append(obj)
            elif q.predicate in _PROVENANCE and obj in known:
                pending.append(obj)
    return graphs, blobs, modules


def _blob_bytes(store, workspace, graphs, ref):
    try:
        return ws.read_blob(workspace, ref)
    except FileNotFoundError:
        # A consumed inline value has an artifact IRI and exact JSON bytes in
        # its journal even when the runtime did not write a separate object.
        blob = NamedNode(_BLOB + ref)
        for q in store.quads_for_pattern(blob, n("value"), None, None):
            if (
                q.graph_name in graphs
                and isinstance(q.object, Literal)
                and q.object.datatype == _JSON
            ):
                raw = q.object.value.encode()
                if _digest(raw) == ref:
                    return raw
        raise


def _registry(store, graph):
    return {
        *store.quads_for_pattern(graph, None, None, ws.REGISTRY),
        *store.quads_for_pattern(None, _TERMINAL, graph, ws.REGISTRY),
    }


def _one(store, subject, predicate, graph):
    rows = list(store.quads_for_pattern(subject, predicate, None, graph))
    if len(rows) != 1:
        raise ValueError(f"Expected one {predicate} for {subject} in {graph}")
    return rows[0].object


def _review_metadata(store, graph, record):
    draft = ws.fingerprint(
        q
        for q in store.quads_for_pattern(None, None, None, graph)
        if q.subject != record and q.predicate != n("authorDecision")
    )
    decision = {
        key: _one(store, record, n(key), graph).value
        for key in ("choice", "reason", "boundary", "evidence_limits")
    }
    decision["author"] = _one(store, record, NamedNode(_PROV + "wasAttributedTo"), graph).value
    snapshot = _one(store, record, n("reviewCandidates"), graph)
    review = _digest((draft + "\n" + snapshot.value).encode())
    if _one(store, record, n("reviewDigest"), graph) != Literal(review):
        raise ValueError(f"Review digest differs from published draft for {graph}")
    return {
        Quad(graph, n("draftDigest"), Literal(draft), ws.REGISTRY),
        Quad(graph, n("decisionDigest"), ws._decision_digest(decision), ws.REGISTRY),
    }


def _validate_registration(store, graph, digests):
    rows = _registry(store, graph)
    kinds = {q.object for q in rows if q.predicate == ws.KIND}
    types = {q.object for q in store.quads_for_pattern(graph, RDF_TYPE, None, graph)}
    assessment = graph.value.startswith("urn:noema:graph:assessment:")
    if not rows:
        # Native runs, compiled case plans, and reasoner products are journal
        # dependencies. Only public plans and assessment results are registered.
        if (
            n("WorkflowRun") in types
            or assessment
            and graph.value.endswith("/plan")
            and n("Plan") in types
            or graph.value.startswith(("urn:noema:graph:reasoning:", "urn:noema:graph:premises:"))
            or graph.value.startswith("urn:noema:graph:reasoning-result:")
            and n("ReasoningResult") in types
        ):
            return
    if len(kinds) != 1:
        raise ValueError(f"Missing or ambiguous graph purpose for {graph}")
    kind = kinds.pop().value
    expected = {Quad(graph, ws.KIND, Literal(kind), ws.REGISTRY)}
    if kind in ws.KINDS:
        if graph.value.startswith(("urn:noema:graph:", "urn:noema:ontology:", "urn:noema:shapes:")):
            raise ValueError(f"Reserved publication name {graph}")
        expected.add(Quad(graph, ws.DIGEST, Literal(digests[graph]), ws.REGISTRY))
        record = NamedNode(graph.value + "/author-decision")
        reviewed = any(store.quads_for_pattern(None, n("authorDecision"), record, graph))
        if reviewed or any(store.quads_for_pattern(None, RDF_TYPE, ws.COMPONENT, graph)):
            if kind != "knowledge" or not reviewed:
                raise ValueError(f"Missing component publication review for {graph}")
            expected.update(_review_metadata(store, graph, record))
    elif kind == "assessment" and assessment and n("Assessment") in types:
        base, sep, suffix = graph.value.rpartition("/result/")
        status = _one(store, graph, n("status"), graph)
        if (
            not sep
            or not suffix
            or status not in {Literal(s) for s in ("passed", "failed", "blocked")}
        ):
            raise ValueError(f"Invalid assessment result {graph}")
        expected.add(Quad(graph, ws.DIGEST, Literal(digests[graph]), ws.REGISTRY))
        if status != Literal("blocked"):
            expected.add(Quad(NamedNode(base), _TERMINAL, graph, ws.REGISTRY))
        pins = {q.object for q in store.quads_for_pattern(graph, n("usesGraph"), None, graph)}
        actual = set(store.quads_for_pattern(None, ws.DIGEST, None, graph))
        if not pins or {q.subject for q in actual} != pins:
            raise ValueError(f"Missing or unexpected assessment dependency digest for {graph}")
        for pin in pins:
            if pin not in digests:
                digests[pin] = ws.fingerprint(store.quads_for_pattern(None, None, None, pin))
            if _one(store, pin, ws.DIGEST, graph) != Literal(digests[pin]):
                raise ValueError(f"Assessment dependency checksum mismatch for {pin}")
    elif kind not in {"proposal", "plan"} or n(kind.capitalize()) not in types:
        raise ValueError(f"Invalid publication role for {graph}")
    if rows != expected:
        raise ValueError(f"Publication metadata differs for {graph}")


def _check_identities(staged, graphs, existing):
    for graph in graphs:
        for q in staged.quads_for_pattern(None, _TERMINAL, graph, ws.REGISTRY):
            for db in (staged, existing):
                if any(
                    link.object != graph
                    for link in db.quads_for_pattern(q.subject, _TERMINAL, None, ws.REGISTRY)
                ):
                    raise ValueError(f"Conflicting terminal assessments for {q.subject}")
        if Quad(graph, ws.KIND, Literal("knowledge"), ws.REGISTRY) not in staged:
            continue
        roots = {
            q.subject
            for predicate in (n("authorDecision"), n("implements"))
            for q in staged.quads_for_pattern(None, predicate, None, graph)
        }
        for root in roots:
            for version in staged.quads_for_pattern(root, ws.VERSION, None, graph):
                for db in (staged, existing):
                    for other in db.quads_for_pattern(root, ws.VERSION, version.object, None):
                        if (
                            other.graph_name != graph
                            and Quad(other.graph_name, ws.KIND, Literal("knowledge"), ws.REGISTRY)
                            in db
                        ):
                            raise ValueError(f"Conflicting published version for {root}")


def _manifest_digest(manifest):
    return _digest(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode())


def export_bundle(store, workspace, roots, destination):
    roots = sorted({root.value if isinstance(root, NamedNode) else root for root in roots})
    if not roots:
        raise ValueError("Supply at least one bundle root")
    graphs, blobs, modules = _closure(store, map(NamedNode, roots))
    digests = {g: ws.fingerprint(store.quads_for_pattern(None, None, None, g)) for g in graphs}
    target = Path(destination).resolve()
    if target.exists():
        raise ValueError(f"Bundle destination exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        directory = Path(temp) / "bundle"
        (directory / "graphs").mkdir(parents=True)
        (directory / "objects").mkdir()
        manifest = {"roots": roots, "modules": modules, "graphs": [], "blobs": []}
        for graph in sorted(graphs, key=str):
            _validate_registration(store, graph, digests)
            path = "graphs/" + sha256(graph.value.encode()).hexdigest() + ".jsonld"
            (directory / path).write_text(
                json.dumps(ws.export_graph(store, graph.value)), encoding="utf-8"
            )
            registry = sorted(
                [q.subject.value, q.predicate.value, q.object.value]
                for q in _registry(store, graph)
            )
            manifest["graphs"].append(
                {"graph": graph.value, "path": path, "digest": digests[graph], "registry": registry}
            )
        for ref in sorted(blobs):
            raw = _blob_bytes(store, workspace, graphs, ref)
            path = "objects/" + ref[7:]
            (directory / path).write_bytes(raw)
            manifest["blobs"].append({"digest": ref, "path": path})
        manifest["digest"] = _manifest_digest(manifest)
        (directory / "manifest.json").write_text(
            json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8"
        )
        directory.rename(target)
    return {"roots": roots, "graphs": len(graphs), "blobs": len(blobs)}


def _read(directory, path):
    target = (directory / path).resolve()
    if Path(path).is_absolute() or not target.is_relative_to(directory):
        raise ValueError(f"Bundle file lies outside the directory: {path}")
    return target.read_bytes()


def _decode_registry(graph, rows):
    metadata = set()
    for subject, predicate, value in rows:
        prop = NamedNode(predicate)
        if prop == _TERMINAL and value == graph.value:
            row = Quad(NamedNode(subject), prop, graph, ws.REGISTRY)
        elif subject == graph.value and prop in {
            ws.KIND,
            ws.DIGEST,
            n("draftDigest"),
            n("decisionDigest"),
        }:
            row = Quad(graph, prop, Literal(value), ws.REGISTRY)
        else:
            raise ValueError(f"Invalid registry metadata for {graph}")
        if row in metadata:
            raise ValueError(f"Duplicate registry metadata for {graph}")
        metadata.add(row)
    return metadata


def _commit_graphs(store, pending, empty):
    if not empty:
        store.extend(pending)
        return
    # CREATE and INSERT share one transaction, including named empty inference graphs.
    creates = [f"CREATE GRAPH {graph}" for graph in empty]
    groups = {}
    for q in pending:
        groups.setdefault(q.graph_name, []).append(f"{q.subject} {q.predicate} {q.object} .")
    data = " ".join(f"GRAPH {g} {{ {' '.join(rows)} }}" for g, rows in groups.items())
    store.update(";".join([*creates, "INSERT DATA {" + data + "}"]))


def import_bundle(store, workspace, source, *, register_library=None):
    """Register a verified delivery while the caller holds the workspace writer lock.

    register_library(staged) sees the entire delivery on every import, with all
    materials readable in workspace. It owns cleanup if registration raises.
    It may return an undo callable for its new writes if the RDF commit fails.
    """
    try:
        staged, pending, empty, missing, result = _prepare_import(store, workspace, Path(source).resolve())
    except (KeyError, TypeError) as error:
        raise ValueError(f"Malformed bundle manifest: {error}") from error
    with ExitStack() as rollback:
        for ref, raw in missing.items():
            rollback.callback(ws._blob_path(workspace, ref).unlink, missing_ok=True)
            ws.write_blob(workspace, raw)
        if register_library is not None:
            undo = register_library(staged)
            if callable(undo):
                rollback.callback(undo)
        _commit_graphs(store, pending, empty)
        rollback.pop_all()
    return result


def _prepare_import(store, workspace, directory):
    manifest = json.loads(_read(directory, "manifest.json"))
    if not isinstance(manifest, dict) or manifest.pop("digest", None) != _manifest_digest(manifest):
        raise ValueError("Bundle manifest checksum mismatch")
    roots = {NamedNode(root) for root in manifest["roots"]}
    if not roots or len(roots) != len(manifest["roots"]):
        raise ValueError("Missing or duplicate bundle roots")
    staged = Store()
    ontology.load(staged)
    builtin = set(staged.named_graphs())
    digests, files, pending, empty = {}, {}, [], []
    for entry in manifest["graphs"]:
        graph = NamedNode(entry["graph"])
        if graph in digests or graph in builtin or graph == ws.REGISTRY:
            raise ValueError(f"Duplicate or reserved bundle graph {graph}")
        quads = ws.jsonld(json.loads(_read(directory, entry["path"])))
        if any(q.graph_name != graph for q in quads):
            raise ValueError(f"Graph identity mismatch for {graph}")
        metadata = _decode_registry(graph, entry["registry"])
        staged.add_graph(graph)
        staged.extend([*quads, *metadata])
        digest = ws.fingerprint(staged.quads_for_pattern(None, None, None, graph))
        if entry["digest"] != digest:
            raise ValueError(f"Graph checksum mismatch for {graph}")
        digests[graph] = digest
        local = _registry(store, graph)
        if store.contains_named_graph(graph):
            if (
                local != metadata
                or ws.fingerprint(store.quads_for_pattern(None, None, None, graph)) != digest
            ):
                raise ValueError(f"Existing graph conflicts with bundle {graph}")
        elif local:
            raise ValueError(f"Existing publication metadata conflicts with bundle {graph}")
        else:
            pending.extend([*quads, *metadata])
            if len(quads) == 0:
                empty.append(graph)

    graphs, blobs, modules = _closure(staged, roots, ontology.ImportIndex(store))
    if graphs != digests.keys() or modules != manifest["modules"]:
        raise ValueError("Bundle graph or ontology dependency closure differs from manifest")
    for graph in graphs:
        _validate_registration(staged, graph, digests)
    _check_identities(staged, graphs, store)
    for name in modules:
        graph = NamedNode(name)
        if not store.contains_named_graph(graph):
            pending.extend(staged.quads_for_pattern(None, None, None, graph))
        else:
            ontology.verify_graph(store, {"graph": name})
    for entry in manifest["blobs"]:
        ref = entry["digest"]
        raw = _read(directory, entry["path"])
        if ref in files or _digest(raw) != ref:
            raise ValueError(f"Blob checksum mismatch or duplicate: {ref}")
        files[ref] = raw
    if set(files) != blobs:
        raise ValueError("Bundle blob closure differs from manifest")
    # open_workspace holds the writer lock. Verify existing objects first and
    # unwind only objects newly installed by this import if the commit fails.
    missing = {}
    for ref, raw in files.items():
        try:
            ws.read_blob(workspace, ref)
        except FileNotFoundError:
            missing[ref] = raw
    result = {
        "roots": sorted(root.value for root in roots),
        "graphs": len(graphs),
        "blobs": len(files),
    }
    return staged, pending, empty, missing, result
