"""Pinned, locally available ontology modules for the Noema workspace."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import json
from importlib.resources import files
from pathlib import Path
import xml.etree.ElementTree as ET
from urllib.parse import quote

from pyoxigraph import (
    BlankNode,
    CanonicalizationAlgorithm,
    Dataset,
    Literal,
    NamedNode,
    Quad,
    RdfFormat,
    Store,
)

from .rdf import NOEMA


_ROOT = Path(str(files("noema").joinpath("datasets/ontology"))).resolve()
_LOCK_PATH = _ROOT / "lock.json"
_LOCK = json.loads(_LOCK_PATH.read_text(encoding="utf-8"))
_FORMATS = {"rdf-xml": RdfFormat.RDF_XML, "turtle": RdfFormat.TURTLE}
_RDFS_LABEL = NamedNode("http://www.w3.org/2000/01/rdf-schema#label")
_RDF_TYPE = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
_QUDT_UNIT = NamedNode("http://qudt.org/schema/qudt/Unit")
_QUDT_UCUM_CODE = NamedNode("http://qudt.org/schema/qudt/ucumCode")
_UCUM_CODE = NamedNode("https://w3id.org/noema/ucumCode")
_UCUM_DEFINITION = NamedNode("https://w3id.org/noema/ucumDefinition")
_UCUM_CLASS = NamedNode("https://w3id.org/noema/ucumClass")
_UCUM_METRIC = NamedNode("https://w3id.org/noema/ucumMetric")


def _path(filename: str) -> Path:
    path = (_ROOT / filename).resolve()
    if not path.is_relative_to(_ROOT.parent):
        raise RuntimeError("Ontology asset path escapes the package data directory")
    return path


_OWL = "http://www.w3.org/2002/07/owl#"
OWL_IMPORTS = NamedNode(_OWL + "imports")
OWL_ONTOLOGY = NamedNode(_OWL + "Ontology")
OWL_VERSION_IRI = NamedNode(_OWL + "versionIRI")


def _entries():
    return (*_LOCK["modules"], *_LOCK["noema_modules"])


def _verified_bytes(entry):
    raw = _path(entry["file"]).read_bytes()
    if sha256(raw).hexdigest() != entry["sha256"]:
        raise RuntimeError(f"Pinned ontology checksum mismatch for {entry['id']}")
    return raw


def modules():
    result = []
    for entry in _entries():
        _verified_bytes(entry)
        result.append(
            {
                key: list(entry[key]) if key == "imports" else entry[key]
                for key in (
                    "role",
                    "id",
                    "version",
                    "sha256",
                    "source",
                    "license",
                    "graph",
                    "ontology_iri",
                    "version_iri",
                    "imports",
                )
                if key in entry
            }
        )
    return result


def import_closure(graph_names):
    """Expand bundled module graph IRIs using their pinned OWL document identities."""
    if isinstance(graph_names, (str, NamedNode)):
        graph_names = [graph_names]
    modules_by_graph = {entry["graph"]: entry for entry in modules()}
    aliases = {
        entry[key]: graph
        for graph, entry in modules_by_graph.items()
        for key in ("ontology_iri", "version_iri")
        if key in entry
    }
    pending = [g.value if isinstance(g, NamedNode) else g for g in graph_names]
    closure = set()
    while pending:
        graph = pending.pop()
        if graph in closure:
            continue
        closure.add(graph)
        for target in modules_by_graph.get(graph, {}).get("imports", ()):
            if target not in aliases:
                raise RuntimeError(f"Unpinned OWL import {target} in {graph}")
            pending.append(aliases[target])
    return sorted(closure)


def _names(values):
    if isinstance(values, (str, NamedNode)):
        values = [values]
    return {
        value.value if isinstance(value, NamedNode) else NamedNode(value).value for value in values
    }


def _source_names(dataset):
    from .graph_workspace import KIND, KINDS, REGISTRY

    absent = {
        row.object
        for row in dataset.quads_for_pattern(
            REGISTRY, NamedNode("https://w3id.org/noema/absentLibraryRevision"), None, REGISTRY
        )
    }
    return {entry["graph"] for entry in _entries() if entry.get("role") != "validation"} | {
        q.subject.value
        for q in dataset.quads_for_pattern(None, KIND, None, REGISTRY)
        if q.object.value in KINDS and q.subject not in absent
    }


class ImportIndex:
    """Resolve OWL imports against source documents, including exact graph names.

    An empty result means unresolved. More than one owner means ambiguous.
    Premise copies and inference results are never implicit source documents.
    """

    def __init__(self, dataset, graph_iris=None):
        names = _source_names(dataset) if graph_iris is None else _names(graph_iris)
        self.owners = defaultdict(set)
        self.errors = []
        pinned = {
            entry[key]: entry["graph"]
            for entry in _entries()
            for key in ("ontology_iri", "version_iri")
            if key in entry
        }
        for name in sorted(names):
            graph = NamedNode(name)
            if not dataset.contains_named_graph(graph):
                continue
            self.owners[name].add(name)
            for q in dataset.quads_for_pattern(None, _RDF_TYPE, OWL_ONTOLOGY, graph):
                header = q.subject
                versions = {
                    v.object
                    for v in dataset.quads_for_pattern(header, OWL_VERSION_IRI, None, graph)
                }
                if len(versions) > 1 or any(not isinstance(v, NamedNode) for v in versions):
                    self.errors.append(("invalid_version", str(header)))
                for alias in {header, *versions}:
                    if isinstance(alias, NamedNode):
                        self.owners[alias.value].add(name)
                        if pinned.get(alias.value, name) != name:
                            self.errors.append(("ambiguous_ontology", alias.value))

    def resolve(self, target):
        if not isinstance(target, (str, NamedNode)):
            return ()
        key = target.value if isinstance(target, NamedNode) else target
        return tuple(sorted(self.owners.get(key, ())))


BASE = frozenset(entry["graph"] for entry in _entries() if entry.get("role") == "base")
_BUNDLED = {entry["graph"] for entry in _entries() if entry.get("role") != "validation"}
_PINS = tuple(
    NamedNode(NOEMA + key)
    for key in ("usesGraph", "componentGraph", "implementationGraph", "portGraph", "requiredGraph")
)


class Closure:
    """Resolve just the requested pins and aliases, never copies in premises or caches."""

    def __init__(self, dataset, sources=()):
        self.store = dataset
        self.explicit = _names(sources)
        self.dependencies = {}

    def _source(self, graph):
        from .graph_workspace import ABSENT, KIND, KINDS, PROJECT, REGISTRY

        if not isinstance(graph, NamedNode):
            return False
        if graph.value in self.explicit or graph.value in _BUNDLED:
            return True
        if (
            Quad(REGISTRY, ABSENT, graph, REGISTRY) in self.store
            and Quad(REGISTRY, PROJECT, graph, REGISTRY) not in self.store
        ):
            return False
        return any(
            q.object.value in KINDS
            for q in self.store.quads_for_pattern(graph, KIND, None, REGISTRY)
        )

    def owners(self, iri):
        if not isinstance(iri, NamedNode):
            return set()
        lookup = self.store.quads_for_pattern
        graphs = {q.graph_name for q in lookup(iri, _RDF_TYPE, OWL_ONTOLOGY, None)}
        graphs.update(
            q.graph_name
            for q in lookup(None, OWL_VERSION_IRI, iri, None)
            if Quad(q.subject, _RDF_TYPE, OWL_ONTOLOGY, q.graph_name) in self.store
        )
        if self.store.contains_named_graph(iri):
            graphs.add(iri)
        return {g.value for g in graphs if self._source(g)}

    def _direct(self, graph):
        lookup = self.store.quads_for_pattern
        for pred in _PINS:
            for q in lookup(None, pred, None, graph):
                if isinstance(q.object, NamedNode):
                    yield q.object.value
        for q in lookup(None, OWL_IMPORTS, None, graph):
            yield from self.owners(q.object)
        for q in lookup(None, _RDF_TYPE, OWL_ONTOLOGY, graph):
            yield from self.owners(q.subject)
            for version in lookup(q.subject, OWL_VERSION_IRI, None, graph):
                yield from self.owners(version.object)

    def expand(self, roots):
        pending = list(_names(roots))
        closure = set()
        while pending:
            name = pending.pop()
            if name in closure:
                continue
            closure.add(name)
            if name not in self.dependencies:
                self.dependencies[name] = set(self._direct(NamedNode(name)))
            pending.extend(self.dependencies[name])
        return closure


def scope(dataset, graph_iris, extensions=()):
    """Keep explicit sources, fixed dependencies and all competing local OWL owners."""
    selected = _names(graph_iris) | _names(extensions)
    return sorted(Closure(dataset, selected).expand(selected | BASE))


def standards():
    return list(_LOCK["adapter_standards"])


def fingerprint():
    value = {
        "noema_core_version": _LOCK["noema_core_version"],
        "modules": modules(),
        "adapter_standards": standards(),
        "optional_interoperability_vocabularies": _LOCK["optional_interoperability_vocabularies"],
    }
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + sha256(payload).hexdigest()


def _local_name(tag):
    return tag.rsplit("}", 1)[-1]


def _ucum_quads(raw, graph, version):
    root = ET.fromstring(raw)
    if root.attrib.get("version") != version:
        raise RuntimeError("UCUM version differs from lock.json")
    quads = []
    for item in root:
        kind = _local_name(item.tag)
        if kind not in {"unit", "base-unit", "prefix"}:
            continue
        code = item.attrib.get("Code")
        if not code:
            continue
        stem = (
            "https://w3id.org/noema/ucum/prefix/"
            if kind == "prefix"
            else "http://unitsofmeasure.org/ucum#"
        )
        resource = NamedNode(stem + quote(code, safe=""))
        if kind in {"unit", "base-unit"}:
            quads.append(Quad(resource, _RDF_TYPE, _QUDT_UNIT, graph))
            quads.append(Quad(resource, _QUDT_UCUM_CODE, Literal(code), graph))
            quads.append(Quad(resource, _UCUM_CODE, Literal(code), graph))
            if item.attrib.get("CODE"):
                quads.append(
                    Quad(
                        resource,
                        NamedNode("https://w3id.org/noema/ucumCaseInsensitiveCode"),
                        Literal(item.attrib["CODE"]),
                        graph,
                    )
                )
            if item.attrib.get("class"):
                quads.append(Quad(resource, _UCUM_CLASS, Literal(item.attrib["class"]), graph))
            if item.attrib.get("isMetric"):
                quads.append(Quad(resource, _UCUM_METRIC, Literal(item.attrib["isMetric"]), graph))
        name = next((child for child in item if _local_name(child.tag) == "name"), None)
        if name is not None:
            quads.append(
                Quad(resource, _RDFS_LABEL, Literal("".join(name.itertext()).strip()), graph)
            )
        for definition in item:
            if _local_name(definition.tag) in {"value", "printSymbol", "property"}:
                text = "".join(definition.itertext()).strip()
                if text:
                    quads.append(Quad(resource, _UCUM_DEFINITION, Literal(text), graph))
    return quads


def _canonical(quads):
    facts = Dataset(quads)
    facts.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
    return facts


@lru_cache(maxsize=32)
def _asset(entry_json, raw):
    entry = json.loads(entry_json)
    graph = NamedNode(entry["graph"])
    source = Store()
    if entry["format"] == "ucum-xml":
        source.extend(_ucum_quads(raw, graph, entry["version"]))
    else:
        source.load(input=raw, format=_FORMATS[entry["format"]], to_graph=graph)

    if "ontology_iri" in entry:
        subject = NamedNode(entry["ontology_iri"])
        if Quad(subject, _RDF_TYPE, OWL_ONTOLOGY, graph) not in source:
            raise RuntimeError(f"Unexpected ontology IRI for {entry['id']}")
        versions = {
            q.object for q in source.quads_for_pattern(subject, OWL_VERSION_IRI, None, graph)
        }
        if versions != {NamedNode(entry["version_iri"])}:
            raise RuntimeError(f"Unexpected ontology version IRI for {entry['id']}")
        imports = {q.object for q in source.quads_for_pattern(None, OWL_IMPORTS, None, graph)}
        if imports != {NamedNode(iri) for iri in entry["imports"]}:
            raise RuntimeError(f"Unexpected imports for {entry['id']}")
    expected = _canonical(source)
    prefix = "m" + sha256(graph.value.encode()).hexdigest()

    def scoped(term):
        return BlankNode(prefix + term.value) if isinstance(term, BlankNode) else term

    # Simultaneous installs must give anonymous OWL axioms the same graph-local identities.
    quads = tuple(Quad(scoped(q.subject), q.predicate, scoped(q.object), graph) for q in expected)
    return quads, expected


def _assert_graph(dataset, graph, expected):
    actual = _canonical(dataset.quads_for_pattern(None, None, None, graph))
    if actual != expected:
        raise RuntimeError(f"Workspace graph differs from pinned ontology {graph.value}")


def verify_graph(dataset, entry):
    """Verify one installed module against its source, including blank-node isomorphism."""
    full = next(item for item in _entries() if item["graph"] == entry["graph"])
    _, expected = _asset(json.dumps(full, sort_keys=True), _verified_bytes(full))
    _assert_graph(dataset, NamedNode(full["graph"]), expected)


def load(dataset):
    """Verify the pinned bytes and install their named graphs atomically."""
    pending = []
    entries = _entries()
    aliases = {
        entry[key] for entry in entries for key in ("ontology_iri", "version_iri") if key in entry
    }
    for entry in entries:
        missing = set(entry.get("imports", ())) - aliases
        if missing:
            raise RuntimeError(f"Unpinned imports for {entry['id']}: {sorted(missing)}")
        graph = NamedNode(entry["graph"])
        quads, expected = _asset(json.dumps(entry, sort_keys=True), _verified_bytes(entry))
        if dataset.contains_named_graph(graph):
            _assert_graph(dataset, graph, expected)
        else:
            pending.extend(quads)
    if pending:
        dataset.extend(pending)
