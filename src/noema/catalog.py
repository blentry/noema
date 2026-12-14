"""Candidate lookup over immutable named RDF graphs, without loading candidate bodies."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from pyoxigraph import Literal, NamedNode, Quad

from . import graph_workspace as ws, ontology
from .knowledge import EQUIVALENT, SUBCLASS, TYPE, n
from .rdf import RDFS, RDFS_LABEL


_COUNTERS = ContextVar("catalog_metrics", default=None)
_WORKSPACE = ContextVar("catalog_workspace", default=None)
_GENERATION = n("catalogGeneration")
_BUILTINS = {m["graph"] for m in ontology.modules() if m["role"] != "validation"}
SKOS = "http://www.w3.org/2004/02/skos/core#"
LABELS = (RDFS_LABEL, *(NamedNode(SKOS + p) for p in ("prefLabel", "altLabel", "hiddenLabel")),
          n("alias"), NamedNode("http://purl.org/dc/terms/title"))
DESCRIPTIONS = (n("description"), NamedNode(RDFS + "comment"), NamedNode(SKOS + "definition"),
                NamedNode("http://purl.org/dc/terms/description"))
TEXT = {*LABELS, *DESCRIPTIONS, n("statement"), n("portName"), n("verificationMethod")}
LINKS = {n(prop) for prop in (
    "provides", "requires", "concept", "claim", "member", "scope", "inputPort", "outputPort",
    "implements", "componentGraph", "refines", "complements", "replaces", "relatedComponent",
    "domain", "entry", "version",
)}
_FIELDS = """manifest_reads manifest_bytes metadata_checks graph_reads graph_bytes
material_reads material_bytes source_bytes indexed_graphs synced_graphs candidate_graphs
verified_graphs history_candidates history_reviews""".split()


def reset_metrics():
    _COUNTERS.set(dict.fromkeys(_FIELDS, 0))


def count(key, amount=1):
    if (counters := _COUNTERS.get()) is not None:
        counters[key] += amount


def metrics():
    """File reads, bytes and revision counts in the current or last workspace operation."""
    return dict(_COUNTERS.get() or dict.fromkeys(_FIELDS, 0))


def _iri(value):
    return value if isinstance(value, NamedNode) else NamedNode(value)


def _names(values):
    if isinstance(values, (str, NamedNode)):
        values = [values]
    return {_iri(value).value for value in values}


def verify(dataset, graph_iris):
    """Check source files for the selected graph revisions of the current checkout."""
    from .file_library import current_library

    if library := current_library(dataset):
        if isinstance(graph_iris, (str, NamedNode)):
            graph_iris = ontology.Closure(dataset).expand([graph_iris])
        library.check_execution(_names(graph_iris) & library.entries.keys())


@contextmanager
def workspace(dataset, directory):
    token = _WORKSPACE.set((id(dataset), directory / "catalog.sqlite3"))
    try:
        yield
    finally:
        _WORKSPACE.reset(token)


def _path(dataset):
    current = _WORKSPACE.get()
    return current[1] if current and id(dataset) == current[0] else None


def _generation(dataset):
    row = next(dataset.quads_for_pattern(ws.REGISTRY, _GENERATION, None, ws.REGISTRY), None)
    return row.object.value if row else ""


def extend(dataset, rows, graphs):
    """Advance the RDF generation with the insert. A missed cache update means rebuild."""
    if not graphs:
        dataset.extend(rows)
        return
    previous = _generation(dataset)
    if previous:
        dataset.remove(Quad(ws.REGISTRY, _GENERATION, Literal(previous), ws.REGISTRY))
    token = Quad(ws.REGISTRY, _GENERATION, Literal(str(uuid4())), ws.REGISTRY)
    dataset.extend([*rows, token])
    if _path(dataset):
        with _cache(dataset, previous=previous, added=graphs):
            pass


def refresh(dataset):
    """Rebuild from RDF after a bulk import or on explicit request."""
    path = _path(dataset)
    if path is None:
        return
    with TemporaryDirectory(dir=path.parent) as directory:
        fresh = Path(directory) / path.name
        with _cache(dataset, target=fresh):
            pass
        fresh.replace(path)


def _searchable(text):
    # Spacing each code point gives SQLite's trigram tokenizer a complete token
    # even for one-character searches. Card matching still checks the exact text.
    return " " + " ".join(text.casefold()) + " "


def _index_graph(db, dataset, graph):
    terms, relations, roots = set(), set(), set()
    builtin = graph.value in _BUILTINS
    if not builtin:
        terms.add(("", graph.value))
    for q in dataset.quads_for_pattern(None, None, None, graph):
        if q.predicate in TEXT and isinstance(q.object, Literal):
            owner = q.subject.value if isinstance(q.subject, NamedNode) else ""
            terms.add((owner, q.object.value))
        if builtin:
            continue
        if q.predicate in LINKS:
            if isinstance(q.subject, NamedNode):
                terms.add(("", q.subject.value))
            if isinstance(q.object, (NamedNode, Literal)):
                terms.add(("", q.object.value))
        elif q.predicate == n("assertions") and isinstance(q.object, Literal):
            for item in json.loads(q.object.value):
                relations.add(item["relation"])
                terms.add(("", item["relation"]))
        elif q.predicate == TYPE and isinstance(q.subject, NamedNode) and isinstance(q.object, NamedNode):
            roots.add((q.subject.value, q.object.value))
    db.executemany("INSERT INTO terms VALUES(?,?,?)",
                   ((graph.value, subject, _searchable(text)) for subject, text in terms))
    db.executemany("INSERT INTO assertions VALUES(?,?)", ((r, graph.value) for r in relations))
    db.executemany("INSERT INTO members VALUES(?,?,?)", ((t, s, graph.value) for s, t in roots))
    count("indexed_graphs")


@contextmanager
def _cache(dataset, *, previous=None, added=(), target=None):
    """Disposable posting lists. Only the workspace store defines the source set."""
    db = sqlite3.connect(target or _path(dataset) or ":memory:")
    try:
        version = _generation(dataset)
        db.execute("CREATE TABLE IF NOT EXISTS generation (token TEXT)")
        row = db.execute("SELECT token FROM generation").fetchone()
        if row != (version,):
            with db:
                db.execute("BEGIN")
                if row != (previous,):
                    db.execute("DROP TABLE IF EXISTS terms")
                    db.execute("DROP TABLE IF EXISTS assertions")
                    db.execute("DROP TABLE IF EXISTS members")
                    db.execute("CREATE VIRTUAL TABLE terms USING fts5(graph UNINDEXED, subject UNINDEXED, content, tokenize='trigram case_sensitive 1')")
                    db.execute("CREATE TABLE assertions(relation TEXT, graph TEXT, PRIMARY KEY(relation,graph)) WITHOUT ROWID")
                    db.execute("CREATE TABLE members(type TEXT, subject TEXT, graph TEXT, PRIMARY KEY(type,subject,graph)) WITHOUT ROWID")
                    added = {q.subject for q in dataset.quads_for_pattern(None, ws.KIND, None, ws.REGISTRY)
                             if q.object.value in ("knowledge", "model", "ontology")}
                    added.update(g for g in map(NamedNode, _BUILTINS) if dataset.contains_named_graph(g))
                for graph in added:
                    _index_graph(db, dataset, _iri(graph))
                db.execute("DELETE FROM generation")
                db.execute("INSERT INTO generation VALUES(?)", (version,))
        yield db
    except sqlite3.Error as error:
        raise ValueError(f"Cannot use the local RDF search index: {error}") from error
    finally:
        db.close()


def component_classes(dataset, *, graphs=None, proposal=(), inactive=None):
    """Follow only incoming class axioms, including those in the proposed revision."""
    index = Index(dataset, graphs=graphs, inactive=inactive)
    extra = [q for q in proposal if q.predicate in (SUBCLASS, EQUIVALENT)]
    classes = {ws.COMPONENT}
    todo = [ws.COMPONENT]
    while todo:
        node = todo.pop()
        for predicate, reverse in ((SUBCLASS, True), (EQUIVALENT, True), (EQUIVALENT, False)):
            source, target = (None, node) if reverse else (node, None)
            rows = dataset.quads_for_pattern(source, predicate, target, None)
            values = {q.subject if reverse else q.object for q in rows
                      if index.accepts(q.graph_name, semantic=True)}
            values.update(q.subject if reverse else q.object for q in extra
                          if q.predicate == predicate and (q.object if reverse else q.subject) == node)
            for value in values - classes:
                if isinstance(value, NamedNode):
                    classes.add(value)
                    todo.append(value)
    return classes


class Index:
    """Use Oxigraph's subject and object indexes. Results are revision IRIs, not proofs."""

    def __init__(self, dataset, *, graphs=None, inactive=None, ontology_graphs=None):
        from .governance import unavailable_graphs

        self.dataset = dataset
        self.graphs = None if graphs is None else _names(graphs)
        self.inactive = unavailable_graphs(dataset) if inactive is None else _names(inactive)
        self.extensions = None if ontology_graphs is None else set(ontology.scope(dataset, ontology_graphs))

    def accepts(self, graph, *, semantic=False):
        if not isinstance(graph, NamedNode) or graph.value in self.inactive:
            return False
        if self.graphs is not None:
            return graph.value in self.graphs
        if Quad(graph, ws.KIND, Literal("knowledge"), ws.REGISTRY) in self.dataset:
            return True
        if self.extensions is not None:
            return semantic and graph.value in self.extensions
        return semantic and (
            Quad(graph, ws.KIND, Literal("ontology"), ws.REGISTRY) in self.dataset
            or graph.value.startswith("urn:noema:ontology:")
        )

    def _walk(self, start, *, reverse, classes=False):
        # Types.path allows rdf:type only on the first edge from an instance.
        seen, edges, todo, expanded = {start}, set(), [start], set()
        while todo:
            node = todo.pop()
            if node in expanded:
                continue
            expanded.add(node)
            for predicate, incoming in (
                (SUBCLASS, reverse), (EQUIVALENT, False), (EQUIVALENT, True), (TYPE, reverse)
            ):
                if predicate == TYPE and (classes or not reverse and node != start):
                    continue
                source, target = (None, node) if incoming else (node, None)
                for q in self.dataset.quads_for_pattern(source, predicate, target, None):
                    other = q.subject if incoming else q.object
                    if not isinstance(other, NamedNode) or not self.accepts(q.graph_name, semantic=True):
                        continue
                    edges.add(q)
                    seen.add(other)
                    if not (reverse and predicate == TYPE):
                        todo.append(other)
        return seen, edges

    def subclasses(self, required):
        return self._walk(_iri(required), reverse=True, classes=True)[0]

    def witnesses(self, required):
        from collections import defaultdict
        from .knowledge import Facts, Types

        groups = defaultdict(list)
        for q in self._walk(_iri(required), reverse=True)[1]:
            groups[q.graph_name].append(q)
        return Types([Facts.from_quads(graph, rows) for graph, rows in groups.items()])

    def members(self, classes, graphs=None):
        """Yield ordered (component, revision) pairs, stopping when the caller has enough."""
        if graphs is not None:
            pairs = {(q.subject.value, graph) for graph in graphs
                     for q in self.dataset.quads_for_pattern(None, TYPE, None, NamedNode(graph))
                     if q.object in classes and isinstance(q.subject, NamedNode)}
            yield from sorted(pairs)
            return
        from heapq import merge

        with _cache(self.dataset) as db:
            streams = [db.execute("SELECT subject,graph FROM members WHERE type=? ORDER BY subject,graph", (cls.value,))
                       for cls in classes]
            last = None
            for pair in merge(*streams):
                if pair != last and self.accepts(NamedNode(pair[1])):
                    yield pair
                last = pair

    def type_graphs(self, concepts):
        return {q.graph_name.value for concept in _names(concepts) for reverse in (False, True)
                for q in self._walk(NamedNode(concept), reverse=reverse)[1]}

    def subtypes(self, concept):
        return self._walk(_iri(concept), reverse=True)[0]

    def _ports(self, concept, output, exact):
        concept = _iri(concept)
        terms = {concept} if exact else self._walk(concept, reverse=output)[0]
        prop = n("provides" if output else "requires")
        port = n("outputPort" if output else "inputPort")
        lookup = self.dataset.quads_for_pattern
        graphs = set()
        for term in terms:
            for row in lookup(None, prop, term, None):
                if self.accepts(row.graph_name):
                    graphs.add(row.graph_name.value)
            for row in lookup(None, n("concept"), term, None):
                if self.accepts(row.graph_name) and any(lookup(None, port, row.subject, row.graph_name)):
                    graphs.add(row.graph_name.value)
        return graphs

    def producers(self, concept, *, exact=False):
        return self._ports(concept, True, exact)

    def consumers(self, concept, *, exact=False):
        return self._ports(concept, False, exact)

    def components(self, component):
        return {
            row.graph_name.value
            for row in self.dataset.quads_for_pattern(_iri(component), TYPE, None, None)
            if self.accepts(row.graph_name) and isinstance(row.object, NamedNode)
            and ws.COMPONENT in self._walk(row.object, reverse=False, classes=True)[0]
        }

    def implementations(self, component, graph=None):
        return {
            row.graph_name.value
            for row in self.dataset.quads_for_pattern(None, n("implements"), _iri(component), None)
            if self.accepts(row.graph_name) and (graph is None or Quad(
                row.subject, n("componentGraph"), _iri(graph), row.graph_name
            ) in self.dataset)
        }

    def relations(self, relation):
        with _cache(self.dataset) as db:
            rows = db.execute("SELECT graph FROM assertions WHERE relation=?", (_iri(relation).value,))
            return {graph for (graph,) in rows if self.accepts(NamedNode(graph))}

    def text(self, query):
        """Find declarations and their references to terms labelled in other graphs."""
        pattern = '"' + _searchable(query.strip()).replace('"', '""') + '"'
        hits = set()
        lookup = self.dataset.quads_for_pattern
        with _cache(self.dataset) as db:
            for graph, name in db.execute("SELECT graph,subject FROM terms WHERE content MATCH ?", (pattern,)):
                node = NamedNode(graph)
                if not self.accepts(node, semantic=True):
                    continue
                if self.accepts(node):
                    hits.add(node)
                if name:
                    subject = NamedNode(name)
                    hits.update(q.graph_name for q in lookup(None, None, subject, None)
                                if q.predicate in LINKS and self.accepts(q.graph_name))
                    hits.update(q.graph_name for q in lookup(subject, TYPE, None, None)
                                if self.accepts(q.graph_name))
        result = {g.value for g in hits}
        for graph in hits:
            for q in lookup(None, n("implements"), None, graph):
                for pin in lookup(q.subject, n("componentGraph"), None, graph):
                    if self.accepts(pin.object):
                        result.add(pin.object.value)
        return result

    def dependents(self, graph):
        from .file_library import PINS

        return {
            row.graph_name.value for predicate in PINS
            for row in self.dataset.quads_for_pattern(None, predicate, _iri(graph), None)
            if self.accepts(row.graph_name, semantic=True)
        }
