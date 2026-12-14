"""Revision-local RDF declarations, type witnesses and port contracts."""

from collections import defaultdict, deque
from dataclasses import dataclass, field as data_field
from fractions import Fraction
from functools import lru_cache

from pyoxigraph import Literal, NamedNode

from .rdf import NOEMA, RDF_TYPE as TYPE, RDFS


EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")
SUBCLASS = NamedNode(RDFS + "subClassOf")


def n(local):
    return NamedNode(NOEMA + local)


def _iris(values, field):
    if any(not isinstance(v, NamedNode) for v in values):
        raise ValueError(f"{field} requires concept or resource IRIs")
    return tuple(sorted(values, key=str))


class Facts:
    def __init__(self, store, graph):
        if not isinstance(graph, NamedNode):
            graph = NamedNode(graph)
        if not store.contains_named_graph(graph):
            raise ValueError(f"Unknown graph {graph}")
        self._load(graph, store.quads_for_pattern(None, None, None, graph))

    @classmethod
    def from_quads(cls, graph, quads):
        facts = cls.__new__(cls)
        facts._load(graph, quads)
        return facts

    def _load(self, graph, quads):
        self.graph = graph
        self.rows = defaultdict(lambda: defaultdict(set))
        for q in quads:
            self.rows[q.subject][q.predicate].add(q.object)

    def values(self, subject, predicate):
        return self.rows.get(subject, {}).get(predicate, set())

    def iris(self, subject, predicate):
        return _iris(self.values(subject, predicate), predicate)


class Types:
    """Return one deterministic witness path, keeping the graph of every edge."""

    def __init__(self, graphs):
        self.edges = defaultdict(list)
        for facts in graphs:
            for subject, props in facts.rows.items():
                for relation in (TYPE, SUBCLASS, EQUIVALENT):
                    for obj in props.get(relation, ()):
                        if isinstance(obj, NamedNode):
                            self.edges[subject].append((relation, obj, facts.graph))
                            if relation == EQUIVALENT and isinstance(subject, NamedNode):
                                self.edges[obj].append((relation, subject, facts.graph))
        for edges in self.edges.values():
            edges.sort(key=lambda edge: tuple(map(str, edge)))
        self.path = lru_cache(maxsize=None)(self._path)

    def _path(self, actual, required, class_only=False):
        queue = deque([(actual, ())])
        seen = {actual}
        while queue:
            node, path = queue.popleft()
            if node == required:
                return path
            for relation, parent, graph in self.edges.get(node, ()):
                if parent in seen or ((path or class_only) and relation == TYPE):
                    continue
                seen.add(parent)
                queue.append((parent, (*path, (node, relation, parent, graph))))
        return None

    def witness(self, sources, target, *, class_only=False):
        for source in sorted(sources, key=lambda s: (s != target, str(s))):
            path = self.path(source, target, class_only)
            if path is not None:
                return {
                    "actual": source.value,
                    "required": target.value,
                    "path": [[v.value for v in edge] for edge in path],
                }
        return None


# A port describes a value and, optionally, named fields inside that value.
# Keep the declaring graph with the descriptor even when a goal imports a port.
@dataclass(frozen=True)
class Port:
    node: object
    graph: NamedNode
    name: str
    facets: dict
    rules: dict = data_field(default_factory=dict)
    schema: dict | None = None

    def witness(self):
        result = {"graph": self.graph.value, "name": self.name}
        if isinstance(self.node, NamedNode):
            result["port"] = self.node.value
        return result


def position(port, concept):
    return port.rules.get("dataKey", concept) if port else concept


_RULES = frozenset("""
    dataKey requireActivity preferGiven requiredComponent requiredGraph differentFromPort sameSourceAs
    projectFrom pointer fromExecution fromKey derivedFromActivity
""".split())


_FACETS = frozenset(
    """
    hasUnit unitCode quantityKind role subjectType subjectVariable subjectInstance subjectResource
    frame positiveDirection valueType encoding property environment geometry protocol tolerance
    samplingPeriod resource resourceState min max sourcePointer
""".split()
)


def _port_facets(facts, node):
    rows = facts.rows.get(node, {})
    result = {}
    supported = _FACETS | _RULES | {"portName", "concept", "direction", "field", "schema"}
    unknown = sorted(
        p.value
        for p in rows
        if p.value.startswith(NOEMA) and p.value[len(NOEMA) :] not in supported
    )
    if unknown:
        raise ValueError(f"Unsupported port facet on {node}: {unknown}")
    for name in sorted(_FACETS):
        values = rows.get(n(name), ())
        if len(values) > 1:
            raise ValueError(f"Ambiguous {name} on port {node}")
        if values:
            (value,) = values
            if name == "resource":
                modes = ("information", "consumable", "exclusive")
                if value in {n(mode) for mode in modes}:
                    value = Literal(value.value.removeprefix(NOEMA))
                if value not in {Literal(mode) for mode in modes}:
                    raise ValueError(f"Invalid resource mode on {node}: {value}")
            if name in {"min", "max"}:
                if not isinstance(value, Literal):
                    raise ValueError(f"{name} must be a finite numeric literal on {node}")
                try:
                    value = Fraction(value.value)
                except (ValueError, ZeroDivisionError) as error:
                    raise ValueError(f"Invalid {name} bound on {node}: {value}") from error
            result[name] = value
    if "min" in result and "max" in result and result["min"] > result["max"]:
        raise ValueError(f"Reversed range on port {node}")
    if "subjectInstance" in result and "subjectResource" in result:
        raise ValueError(f"Conflicting subject identities on port {node}")
    return result


def read_port(facts, node):
    concepts = facts.iris(node, n("concept"))
    names = facts.values(node, n("portName"))
    if len(concepts) != 1 or len(names) != 1:
        raise ValueError(f"Expected one concept and portName for {node}")
    (name,) = names
    if not isinstance(name, Literal) or not name.value:
        raise ValueError(f"Expected a nonempty portName for {node}")
    facets = {"": _port_facets(facts, node)}
    for field in facts.values(node, n("field")):
        pointers = facts.values(field, n("pointer"))
        if len(pointers) != 1:
            raise ValueError(f"Expected one JSON pointer for {field}")
        (pointer,) = pointers
        if (
            not isinstance(pointer, Literal)
            or not pointer.value.startswith("/")
            or pointer.value in facets
        ):
            raise ValueError(f"Invalid or repeated field pointer {pointer} on {node}")
        facets[pointer.value] = _port_facets(facts, field)
    rules = {}
    for prop in sorted(_RULES):
        if not (terms := facts.values(node, n(prop))):
            continue
        if len(terms) != 1:
            raise ValueError(f"Ambiguous {prop} on {node}")
        (term,) = terms
        if prop in ("requireActivity", "preferGiven"):
            if term not in (Literal(True), Literal(False)):
                raise ValueError(f"Expected boolean {prop} on {node}")
        elif prop == "pointer":
            if not isinstance(term, Literal) or not term.value.startswith("/"):
                raise ValueError(f"Expected field pointer on {node}")
        elif not isinstance(term, NamedNode):
            raise ValueError(f"Expected IRI {prop} on {node}")
        rules[prop] = term
    for left, right in (("projectFrom", "pointer"), ("fromExecution", "fromKey")):
        if (left in rules) != (right in rules):
            raise ValueError(f"{left} requires {right} on {node}")
    from . import usage

    declarations = facts.values(node, n("schema"))
    schema = None
    if declarations:
        schema = usage.read(declarations, node, facets)
    return concepts[0], Port(node, facts.graph, name.value, facets, rules, schema)


def match_port(source, target, bindings):
    """Require every field and constraint requested by the consumer; bind subjects per call."""
    if target is None:
        return None
    offered = source.facets if source else {"": {}}
    for path, expected in target.facets.items():
        if path not in offered:
            return f"missing field {path}"
        actual = offered[path]
        for key, value in expected.items():
            if key == "subjectVariable":
                subjects = tuple(
                    (k, actual[k]) for k in ("subjectInstance", "subjectResource") if k in actual
                )
                if len(subjects) == 1 and bindings.setdefault(value, subjects[0]) == subjects[0]:
                    continue
            elif key == "min":
                if key in actual and actual[key] >= value:
                    continue
            elif key == "max":
                if key in actual and actual[key] <= value:
                    continue
            elif key == "resource":
                if value == Literal("information") or actual.get("resource") == value or (
                    "subjectInstance" in actual or "subjectResource" in actual
                ):
                    continue
            elif (
                key == "valueType"
                and actual.get(key) == Literal("integer")
                and value == Literal("number")
            ):
                continue
            elif actual.get(key) == value:
                continue
            return f"{path or '/'} {key} requires {value}, supplied {actual.get(key)}"
    return None


def bound_output(port, bindings):
    if port is None:
        return None
    facets = {}
    for path, fields in port.facets.items():
        resolved = dict(fields)
        variable = resolved.pop("subjectVariable", None)
        if variable in bindings:
            key, value = bindings[variable]
            resolved[key] = value
        facets[path] = resolved
    return Port(port.node, port.graph, port.name, facets, port.rules, port.schema)


def component_membership(facts, root, types):
    """Use the declaration in this revision and retain each class axiom's source."""
    for cls in sorted(facts.values(root, TYPE), key=str):
        if isinstance(cls, NamedNode):
            path = types.path(cls, n("Component"), class_only=True)
            if path is not None:
                return ((root, TYPE, cls, facts.graph), *path)
    return None


def component_match(types, provided, required):
    """Classify one output-to-input type relation with its graph-backed witness."""
    coverage = types.witness([provided], required)
    if coverage is not None:
        return {"status": "coverage", "witness": coverage}
    difference = types.witness([required], provided)
    if difference is not None:
        return {"status": "difference", "witness": difference}
    return {"status": "unknown", "witness": None}


def component_members(facts, types, component=n("Component")):
    """List typed roots whose declared class reaches n:Component."""
    members = []
    for root in sorted(facts.rows, key=str):
        path = component_membership(facts, root, types)
        if path is not None:
            members.append((root, path))
    return members


def component_roots(dataset, graph_iris, proposal, component=n("Component")):
    """Find component roots across a selected semantic scope and one proposal."""
    facts = [
        Facts(dataset, graph)
        for graph in sorted(set(graph_iris), key=str)
        if dataset.contains_named_graph(graph)
    ]
    by_graph = defaultdict(list)
    for quad in proposal:
        by_graph[quad.graph_name].append(quad)
    facts.extend(Facts.from_quads(graph, quads) for graph, quads in by_graph.items())
    types = Types(facts)
    proposal_graphs = set(by_graph)
    return {
        root
        for graph_facts in facts
        if graph_facts.graph in proposal_graphs
        for root, _ in component_members(graph_facts, types, component)
    }
