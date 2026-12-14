"""Goal-directed retrieval. Only a selected declaration or its pins can authorize a bridge."""

from pyoxigraph import BlankNode, Literal, NamedNode, Quad

from . import inquiry, ontology
from .graph_workspace import KIND, REGISTRY
from .knowledge import EQUIVALENT, SUBCLASS, TYPE, Facts, n
from .rdf import RDF, RDFS


_OWL = "http://www.w3.org/2002/07/owl#"
_DOMAIN = NamedNode(RDFS + "domain")
_RANGE = NamedNode(RDFS + "range")
_FIRST = NamedNode(RDF + "first")
_REST = NamedNode(RDF + "rest")
_NIL = NamedNode(RDF + "nil")
_MEMBERS = {NamedNode(_OWL + name) for name in ("intersectionOf", "unionOf", "oneOf")}
_UNINDEXED = {
    NamedNode(_OWL + name)
    for name in (
        "complementOf",
        "onProperty",
        "onProperties",
        "disjointUnionOf",
        "hasKey",
        "sameAs",
    )
}


def _descriptions(edges):
    return tuple(
        {"source": source, "relation": relation, "target": target, "graph": graph}
        for source, relation, target, graph in sorted(edges)
    )


class Relevance:
    """Work backwards from goals and method inputs using the store's native indexes."""

    def __init__(self, index, closure, goal, subject):
        self.index = index
        self.closure = closure
        self.goal = goal
        self.subject = subject
        self.lookup = index.dataset.quads_for_pattern
        self.providers = set()
        self.edges = set()
        self.selected = set()
        self.unresolved = []
        self.complex = set()
        self.unindexed = set()
        self.metrics = {"concept_lookups": 0, "relation_lookups": 0, "provider_graphs": 0}

    @property
    def bridges(self):
        return _descriptions(edge for edge in self.edges if edge[-1] in self.selected)

    @property
    def opportunities(self):
        return _descriptions(edge for edge in self.edges if edge[-1] not in self.selected)

    def declarations(self):
        for requirement in self.goal.iris(self.subject, n("requiresEvidence")):
            for q in self.lookup(requirement, n("claim"), None, None):
                if self.index.accepts(q.graph_name):
                    yield q.graph_name.value
        for field in ("minimize", "maximize", "hardConstraint"):
            for metric in self.goal.values(self.subject, n(field)):
                for item in self.goal.values(metric, n("metric")) or [metric]:
                    for q in self.lookup(item, n("aggregate"), None, None):
                        if self.index.accepts(q.graph_name):
                            yield q.graph_name.value

    def _visible(self, graph):
        return isinstance(graph, NamedNode) and (
            graph.value in self.selected
            or self.index.accepts(graph, semantic=True)
            or (
                graph.value not in self.index.inactive
                and Quad(graph, KIND, Literal("ontology"), REGISTRY) in self.index.dataset
            )
        )

    def _operands(self, term):
        # These are search keys, never type witnesses. Only actual OWL entailment
        # in the closed premise set may justify using an operand's provider.
        for q in self.lookup(term, None, None, None):
            if q.predicate in _UNINDEXED and self._visible(q.graph_name):
                self.unindexed.add(q.graph_name.value)
            if q.predicate not in _MEMBERS or not self._visible(q.graph_name):
                continue
            graph = q.graph_name
            self.complex.add(graph.value)
            seen = set()
            node = q.object
            while node != _NIL and node not in seen and isinstance(node, (NamedNode, BlankNode)):
                seen.add(node)
                for first in self.lookup(node, _FIRST, None, graph):
                    yield first.object, graph.value
                node = next((p.object for p in self.lookup(node, _REST, None, graph)), None)
            if node != _NIL:
                self.unindexed.add(graph.value)
        for pred in (_DOMAIN, _RANGE):
            for q in self.lookup(None, pred, term, None):
                if not self._visible(q.graph_name) or not isinstance(q.subject, NamedNode):
                    continue
                self.complex.add(q.graph_name.value)
                for edge in self.lookup(None, q.subject, None, None):
                    if self._visible(edge.graph_name):
                        yield (edge.subject if pred == _DOMAIN else edge.object), q.graph_name.value

    def _types(self, target):
        """Named parent edges are directional. An instance edge can only finish a path."""
        todo = [(target, frozenset(), False)]
        seen = {}
        while todo:
            term, needed, terminal = todo.pop()
            paths = seen.setdefault((term, terminal), [])
            if any(path <= needed for path in paths):
                continue
            paths.append(needed)
            if isinstance(term, NamedNode):
                yield term, needed
            if terminal:
                continue
            for other, graph in self._operands(term):
                if isinstance(other, (NamedNode, BlankNode)):
                    todo.append(
                        (other, needed if graph in self.selected else needed | {graph}, False)
                    )
            for prop, reverse in (
                (TYPE, True),
                (SUBCLASS, True),
                (EQUIVALENT, True),
                (EQUIVALENT, False),
            ):
                source, dest = (None, term) if reverse else (term, None)
                for q in self.lookup(source, prop, dest, None):
                    other = q.subject if reverse else q.object
                    if not self._visible(q.graph_name) or not isinstance(
                        other, (NamedNode, BlankNode)
                    ):
                        continue
                    graph = q.graph_name.value
                    if isinstance(term, NamedNode) and isinstance(other, NamedNode):
                        self.edges.add((other.value, prop.value, term.value, graph))
                    elif prop != TYPE:
                        self.complex.add(graph)
                    missing = needed if graph in self.selected else needed | {graph}
                    todo.append((other, missing, prop == TYPE))

    def _methods(self):
        adopted = {g.value for g in self.goal.iris(self.subject, n("adopt"))}
        questions = list(inquiry.answers(self.goal, self.subject))
        seen = set()
        while questions:
            question = questions.pop()
            signature = question["relation"], question["scope"], frozenset(question["arguments"])
            if signature in seen:
                continue
            seen.add(signature)
            self.metrics["relation_lookups"] += 1
            for graph in self.index.relations(question["relation"]) & adopted:
                facts = Facts(self.index.dataset, graph)
                for root in facts.rows:
                    if facts.values(root, n("assertions")):
                        for assertion in inquiry.assertions(facts, root):
                            if inquiry.matches(question, assertion):
                                yield graph
                                questions.extend(assertion.get("premises", ()))
        for activity in inquiry.activities(self.goal, self.subject):
            graphs = self.index.components(activity["component"])
            if "graph" in activity:
                graphs &= {activity["graph"]}
            yield from graphs

    def _inputs(self, graph):
        for q in self.lookup(None, n("requires"), None, graph):
            if isinstance(q.object, NamedNode):
                yield q.object
        for q in self.lookup(None, n("inputPort"), None, graph):
            for row in self.lookup(q.object, n("concept"), None, graph):
                if isinstance(row.object, NamedNode):
                    yield row.object

    def _implementations(self, graph):
        components = {
            q.subject
            for prop in ("provides", "outputPort", "assertions")
            for q in self.lookup(None, n(prop), None, graph)
        }
        components.update(q.subject for q in self.lookup(None, TYPE, n("Component"), graph))
        for component in components:
            if isinstance(component, NamedNode):
                yield from self.index.implementations(component, graph)

    def _conversions(self):
        units, sources = set(), set()
        for graph in self.selected - ontology.BASE:
            for q in self.lookup(None, n("unitCode"), None, NamedNode(graph)):
                units.add(q.object)
                for kind in self.lookup(q.subject, n("quantityKind"), None, q.graph_name):
                    for role in self.lookup(q.subject, n("role"), None, q.graph_name):
                        sources.add((q.object, kind.object, role.object))
        for unit, kind, role in sources:
            for q in self.lookup(None, n("fromUnit"), unit, None):
                if not self._visible(q.graph_name):
                    continue
                if not all(
                    Quad(q.subject, p, o, q.graph_name) in self.index.dataset
                    for p, o in (
                        (TYPE, n("ExactConversion")),
                        (n("quantityKind"), kind),
                        (n("role"), role),
                    )
                ):
                    continue
                for dest in self.lookup(q.subject, n("toUnit"), None, q.graph_name):
                    if dest.object in units and unit != dest.object:
                        self.edges.add(
                            (
                                unit.value,
                                n("ExactConversion").value,
                                dest.object.value,
                                q.graph_name.value,
                            )
                        )

    def explore(self, required, search, calls):
        self.selected.update(required)
        pending = set(self._methods()) if search else calls
        needs = set(self.goal.iris(self.subject, n("requires")))
        probed = set()
        while pending or needs:
            # Fixed resources and nested invocations are classified with their
            # owners, but their own standalone input contracts are not subgoals.
            current, pending = pending, set()
            self.providers.update(current)
            self.selected.update(self.closure.expand(current))
            for graph in current:
                named = NamedNode(graph)
                needs.update(self._inputs(named))
                if search:
                    pending.update(self._implementations(named))
            for target in needs - probed:
                for term, missing in self._types(target):
                    if search:
                        self.metrics["concept_lookups"] += 1
                        for graph in self.index.producers(term, exact=True):
                            if not missing or missing <= self.closure.expand([graph]):
                                pending.add(graph)
            probed.update(needs)
            needs.clear()
            pending.difference_update(self.providers)
        self._conversions()
        if search:
            for name in sorted(self.unindexed & self.selected):
                self.unresolved.append({"reason": "incomplete_class_expression", "graph": name})
        self.metrics["complex_graphs"] = len(self.complex & self.selected)
        self.metrics["provider_graphs"] = len(self.providers)
