"""Local RDF dataset, immutable publications, and content-addressed file objects."""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import json
import fcntl
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from pyoxigraph import (
    CanonicalizationAlgorithm,
    Dataset,
    Literal,
    NamedNode,
    Quad,
    RdfFormat,
    Store,
    parse,
    serialize,
)

from . import ontology
from .knowledge import n
from .rdf import NOEMA as NAMESPACE, RDF_TYPE as TYPE


REGISTRY = NamedNode("urn:noema:graph:publications")
DIGEST = NamedNode(NAMESPACE + "graphDigest")
KIND = NamedNode(NAMESPACE + "graphPurpose")
COMPONENT = NamedNode(NAMESPACE + "Component")
VERSION = NamedNode(NAMESPACE + "version")
KINDS = {"knowledge", "goal", "ontology", "model"}
AUTHOR_CHOICES = ("create", "revise", "refine", "compose", "replace", "complement")


def canonical_bytes(quads):
    dataset = Dataset(quads)
    dataset.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
    raw = serialize(dataset, format=RdfFormat.N_QUADS)
    return b"".join(sorted(raw.splitlines(keepends=True)))


def fingerprint(quads):
    return "sha256:" + sha256(canonical_bytes(quads)).hexdigest()


def jsonld(document):
    """Read an offline JSON-LD dataset. Keep blank nodes local to this import."""
    return Dataset(
        parse(
            json.dumps(document, ensure_ascii=False, allow_nan=False),
            format=RdfFormat.JSON_LD,
            rename_blank_nodes=True,
        )
    )


def published(dataset, kind):
    return sorted(
        q.subject.value for q in dataset.quads_for_pattern(None, KIND, Literal(kind), REGISTRY)
    )


def available_graphs(dataset, kind):
    from .governance import unavailable

    inactive = unavailable(dataset)
    return [graph for graph in published(dataset, kind) if graph not in inactive]


def semantic_graphs(dataset):
    roots = available_graphs(dataset, "ontology")
    roots.extend(available_graphs(dataset, "knowledge"))
    return set(map(NamedNode, ontology.scope(dataset, roots)))


def _blob_path(workspace, ref):
    if not isinstance(ref, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", ref):
        raise ValueError("Expected a SHA-256 file reference")
    return Path(workspace) / "objects" / ref[7:]


def read_blob(workspace, ref):
    raw = _blob_path(workspace, ref).read_bytes()
    if sha256(raw).hexdigest() != ref[7:]:
        raise ValueError(f"File checksum mismatch for {ref}")
    return raw


def write_blob(workspace, data):
    ref = "sha256:" + sha256(data).hexdigest()
    path = _blob_path(workspace, ref)
    if path.exists():
        read_blob(workspace, ref)
        return ref
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temp, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temp.unlink(missing_ok=True)
    return ref


def export_graph(dataset, graph):
    name = NamedNode(graph)
    if not dataset.contains_named_graph(name):
        raise ValueError(f"Unknown graph {graph}")
    quads = dataset.quads_for_pattern(None, None, None, name)
    return json.loads(serialize(quads, format=RdfFormat.JSON_LD))


def _validate_decision(decision):
    fields = {"author", "choice", "reason", "boundary", "evidence_limits"}
    if (
        not isinstance(decision, dict)
        or set(decision) != fields
        or any(not isinstance(value, str) or not value.strip() for value in decision.values())
    ):
        raise ValueError(
            "Author decision requires author, choice, reason, boundary and evidence_limits"
        )
    if decision["choice"] not in AUTHOR_CHOICES:
        raise ValueError(f"Expected an author decision from {AUTHOR_CHOICES}")
    return NamedNode(decision["author"])


def _decision_digest(decision):
    return Literal(sha256(json.dumps(decision, sort_keys=True).encode()).hexdigest())


def _author_record(name, record, roots, review, decision, author, candidate_json, candidates):
    rows = [(root, n("authorDecision"), record) for root in roots]
    rows.extend(
        [
            (record, TYPE, n("AuthorDecision")),
            (record, NamedNode("http://www.w3.org/ns/prov#wasAttributedTo"), author),
            (record, n("reviewDigest"), Literal(review)),
            (record, n("reviewCandidates"), Literal(candidate_json)),
        ]
    )
    rows.extend(
        (record, n(key), Literal(value)) for key, value in decision.items() if key != "author"
    )
    rows.extend((record, n("comparedRevision"), NamedNode(c["graph"])) for c in candidates)
    return [Quad(subject, prop, obj, name) for subject, prop, obj in rows]


def _reviewed_result(result, review, candidates, status=None):
    report = {**result, "review": review, "reuse_candidates": candidates}
    if status is not None:
        report.update(status=status, preview=True)
    return report


def _replay(dataset, name, result, stored, *, preview, review, decision):
    if Quad(name, KIND, Literal(result["kind"]), REGISTRY) not in dataset:
        raise ValueError("Graph was published with a different purpose")
    draft = next(dataset.quads_for_pattern(name, n("draftDigest"), None, REGISTRY), None)
    digest = result["digest"]
    if draft is None and digest == stored:
        return {**result, "preview": True, "reuse_candidates": []} if preview else result
    if draft is None or digest not in {draft.object.value, stored}:
        raise ValueError(f"Graph IRI already used: {name.value}")

    record = NamedNode(name.value + "/author-decision")
    saved_review = next(dataset.quads_for_pattern(record, n("reviewDigest"), None, name), None)
    snapshot = next(dataset.quads_for_pattern(record, n("reviewCandidates"), None, name), None)
    if saved_review is None or snapshot is None:
        raise ValueError(f"Missing publication review record for {name.value}")
    saved_review = saved_review.object.value
    candidates = json.loads(snapshot.object.value)
    if preview:
        return _reviewed_result(
            {**result, "digest": draft.object.value}, saved_review, candidates, "preview"
        )
    if (
        review != saved_review
        or decision is None
        or (Quad(name, n("decisionDigest"), _decision_digest(decision), REGISTRY) not in dataset)
    ):
        raise ValueError("Publication replay requires the original review and author decision")
    return _reviewed_result({**result, "digest": stored}, saved_review, candidates)


def publish(dataset, quads, kind, *, preview=False, review=None, decision=None, save=None):
    """Validate and atomically publish one immutable named graph and its identity."""
    if kind not in KINDS:
        raise ValueError("Unknown graph purpose")
    # Oxigraph normalizes lexical forms of native literals on insertion. Hash
    # the exact RDF terms clients can export and re-publish after reopening.
    normalized = Store()
    normalized.extend(quads)
    quads = Dataset(normalized)
    names = {q.graph_name for q in quads}
    if len(names) != 1 or not isinstance(name := next(iter(names)), NamedNode):
        raise ValueError("Supply one nonempty named graph with an absolute IRI")
    digest = fingerprint(quads)
    result = {"graph": name.value, "digest": digest, "kind": kind}
    existing = next(dataset.quads_for_pattern(name, DIGEST, None, REGISTRY), None)
    if existing:
        return _replay(
            dataset,
            name,
            result,
            existing.object.value,
            preview=preview,
            review=review,
            decision=decision,
        )
    if (
        name == REGISTRY
        or name.value.startswith(("urn:noema:graph:", "urn:noema:ontology:", "urn:noema:shapes:"))
        or dataset.contains_named_graph(name)
    ):
        raise ValueError(f"Graph IRI already used or reserved: {name.value}")
    from .validation import component_classes, validate_graph

    classes = component_classes(dataset, semantic_graphs(dataset), COMPONENT, quads)
    roots = {q.subject for q in quads if q.predicate == TYPE and q.object in classes}
    if roots and kind != "knowledge":
        raise ValueError("Component declarations require a knowledge publication")
    if kind == "goal":
        goals = [
            q.subject
            for q in quads
            if q.predicate == TYPE and q.object == NamedNode(NAMESPACE + "Goal")
        ]
        if len(goals) != 1 or not isinstance(goals[0], NamedNode):
            raise ValueError("Supply exactly one goal with a stable IRI")
    if kind == "ontology" and not any(
        q.predicate == TYPE and q.object == NamedNode("http://www.w3.org/2002/07/owl#Ontology")
        for q in quads
    ):
        raise ValueError("Declare the ontology IRI in its graph")
    if kind == "knowledge":
        implementations = {
            q.subject for q in quads if q.predicate == NamedNode(NAMESPACE + "implements")
        }
        for root in roots | implementations:
            versions = [q.object for q in quads.quads_for_subject(root) if q.predicate == VERSION]
            for version in versions:
                for q in dataset.quads_for_pattern(root, VERSION, version, None):
                    if Quad(q.graph_name, KIND, Literal(kind), REGISTRY) in dataset:
                        raise ValueError(f"Component version already published: {root} {version}")
    validate_graph(dataset, name, quads, COMPONENT, roots)
    metadata = []
    if roots:
        from .library_graph import related

        record = NamedNode(name.value + "/author-decision")
        if any(q.predicate == n("authorDecision") or q.subject == record for q in quads):
            raise ValueError("Author decisions are bound to the reviewed draft at publication")
        if not preview:
            if review is None:
                raise ValueError("A component requires a publication preview and author decision")
            author = _validate_decision(decision)
        candidates = related(dataset, quads)
        candidate_json = json.dumps(candidates, sort_keys=True, ensure_ascii=False)
        current = "sha256:" + sha256((digest + "\n" + candidate_json).encode()).hexdigest()
        if preview or review != current:
            status = "preview" if preview else "review_changed"
            return _reviewed_result(result, current, candidates, status)
        for row in _author_record(
            name, record, roots, current, decision, author, candidate_json, candidates
        ):
            quads.add(row)
        metadata = [
            Quad(name, n("draftDigest"), Literal(digest), REGISTRY),
            Quad(name, n("decisionDigest"), _decision_digest(decision), REGISTRY),
        ]
        result = _reviewed_result({**result, "digest": fingerprint(quads)}, current, candidates)
    elif preview:
        return {**result, "preview": True, "reuse_candidates": []}
    persist = dataset.extend if save is None else save
    persist(
        [
            *quads,
            *metadata,
            Quad(name, DIGEST, Literal(result["digest"]), REGISTRY),
            Quad(name, KIND, Literal(kind), REGISTRY),
        ]
    )
    return result


@contextmanager
def open_workspace(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "workspace.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        dataset = Store(directory / "dataset")
        try:
            ontology.load(dataset)
            yield dataset
        finally:
            dataset.flush()
            del dataset
