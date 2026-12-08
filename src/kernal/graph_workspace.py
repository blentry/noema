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
from .rdf import NOEMA as NAMESPACE, RDF_TYPE as TYPE


REGISTRY = NamedNode("urn:noema:graph:publications")
DIGEST = NamedNode(NAMESPACE + "graphDigest")
KIND = NamedNode(NAMESPACE + "graphPurpose")
COMPONENT = NamedNode(NAMESPACE + "Component")
VERSION = NamedNode(NAMESPACE + "version")
KINDS = {"knowledge", "goal", "ontology", "model"}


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
    names = [entry["graph"] for entry in ontology.modules()]
    names.extend(available_graphs(dataset, "ontology"))
    names.extend(available_graphs(dataset, "knowledge"))
    return set(map(NamedNode, names))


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


def publish(dataset, quads, kind, *, preview=False):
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
    if Quad(name, DIGEST, Literal(digest), REGISTRY) in dataset:
        if Quad(name, KIND, Literal(kind), REGISTRY) not in dataset:
            raise ValueError("Graph was published with a different purpose")
        return {**result, "preview": True} if preview else result
    if (
        name == REGISTRY
        or name.value.startswith(("urn:noema:graph:", "urn:noema:ontology:", "urn:noema:shapes:"))
        or dataset.contains_named_graph(name)
    ):
        raise ValueError(f"Graph IRI already used or reserved: {name.value}")
    from .validation import component_classes, validate_graph

    classes = component_classes(dataset, semantic_graphs(dataset), COMPONENT, quads)
    roots = {q.subject for q in quads if q.predicate == TYPE and q.object in classes}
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
    if preview:
        return {**result, "preview": True}
    dataset.extend(
        [
            *quads,
            Quad(name, DIGEST, Literal(digest), REGISTRY),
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
            initialize_library(dataset, directory)
            yield dataset
        finally:
            dataset.flush()
            del dataset


def initialize_library(dataset, directory):
    from kernal_library import catalog

    publications = list(catalog.documents())
    release = sha256()
    for _, raw in publications:
        release.update(sha256(raw).digest())
    marker = Quad(
        REGISTRY, NamedNode(NAMESPACE + "installedLibrary"), Literal(release.hexdigest()), REGISTRY
    )
    if marker in dataset:
        return
    for iri, raw in catalog.blobs():
        if "urn:noema:blob:" + write_blob(directory, raw) != iri:
            raise ValueError(f"Library file pin mismatch: {iri}")
    for graph, raw in publications:
        quads = Dataset(parse(raw, format=RdfFormat.JSON_LD, rename_blank_nodes=True))
        if {q.graph_name for q in quads} != {NamedNode(graph)}:
            raise ValueError(f"Distribution graph mismatch: {graph}")
        publish(dataset, quads, "knowledge")
    dataset.add(marker)
