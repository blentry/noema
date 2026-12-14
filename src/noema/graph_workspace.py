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
PROJECT = n("projectRevision")
INDEXED = n("indexedLibraryRevision")
ABSENT = n("absentLibraryRevision")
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


def is_available(dataset, graph, kind, inactive=None):
    from .governance import unavailable_graphs

    if not isinstance(graph, NamedNode):
        graph = NamedNode(graph)
    if inactive is None:
        inactive = unavailable_graphs(dataset)
    return graph.value not in inactive and Quad(graph, KIND, Literal(kind), REGISTRY) in dataset


def project_executions(dataset):
    """Only native journals of checked plans, never case runs or authored lookalikes."""
    return sorted(
        q.subject.value
        for q in dataset.quads_for_pattern(None, n("executesPlan"), None, None)
        if q.subject == q.graph_name
        and Quad(q.subject, TYPE, n("WorkflowRun"), q.subject) in dataset
        and not any(dataset.quads_for_pattern(q.subject, KIND, None, REGISTRY))
        and Quad(q.object, KIND, Literal("plan"), REGISTRY) in dataset
    )


def semantic_graphs(dataset):
    roots = available_graphs(dataset, "ontology")
    roots.extend(available_graphs(dataset, "knowledge"))
    return set(map(NamedNode, ontology.scope(dataset, roots)))


def _blob_path(workspace, ref):
    if not isinstance(ref, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", ref):
        raise ValueError("Expected a SHA-256 file reference")
    return Path(workspace) / "objects" / ref[7:]


def read_blob(workspace, ref):
    from .file_library import current_library

    path = _blob_path(workspace, ref)
    library = current_library(directory=workspace)
    if library and ref in library.materials:
        missing = not path.exists()
        raw = library.read_material(ref, require_bytes=missing)
        if missing:
            write_blob(workspace, raw)
            return raw
    raw = path.read_bytes()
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


def sources(dataset, graph):
    """Registration and current library membership are independent facts."""
    result = []
    if Quad(REGISTRY, PROJECT, graph, REGISTRY) in dataset:
        result.append("project")
    if (
        Quad(REGISTRY, INDEXED, graph, REGISTRY) in dataset
        and Quad(REGISTRY, ABSENT, graph, REGISTRY) not in dataset
    ):
        result.append("library")
    return result


def publish(dataset, quads, kind):
    """Validate and register the original revision for use in this project."""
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
    local = Quad(REGISTRY, PROJECT, name, REGISTRY)
    existing = next(dataset.quads_for_pattern(name, DIGEST, None, REGISTRY), None)
    if existing:
        if Quad(name, KIND, Literal(kind), REGISTRY) not in dataset:
            raise ValueError("Graph was published with a different purpose")
        if existing.object.value != digest:
            raise ValueError(f"Graph IRI already used: {name.value}")
        dataset.add(local)
        return result
    if (
        name == REGISTRY
        or name.value.startswith(("urn:noema:graph:", "urn:noema:ontology:", "urn:noema:shapes:"))
        or dataset.contains_named_graph(name)
    ):
        raise ValueError(f"Graph IRI already used or reserved: {name.value}")
    from . import catalog
    from .validation import validate_graph

    classes = catalog.component_classes(dataset, proposal=quads)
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
        if any(
            q.predicate == n("authorDecision") or q.object == n("AuthorDecision") for q in quads
        ):
            raise ValueError("Author decisions belong to library admission, not a declaration")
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
    catalog.extend(
        dataset,
        [
            *quads,
            local,
            Quad(name, DIGEST, Literal(digest), REGISTRY),
            Quad(name, KIND, Literal(kind), REGISTRY),
        ],
        [name] if kind in ("knowledge", "ontology", "model") else (),
    )
    return result


@contextmanager
def open_workspace(directory, *, lock_root=None):
    from . import catalog

    catalog.reset_metrics()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with ((lock_root or directory) / "workspace.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        dataset = Store(directory / "dataset")
        try:
            ontology.load(dataset)
            with catalog.workspace(dataset, directory):
                yield dataset
        finally:
            dataset.flush()
            del dataset
