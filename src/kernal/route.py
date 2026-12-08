"""Plan from native RDF in explicitly supplied Oxigraph named graphs.

plan(store, goal_graph_iri, knowledge_graph_iris, *, choice=None, semantic_basis=None,
     search_budget=10000, load_blob=None) returns (Dataset, dict).
The Dataset holds a single named graph identified by result["plan_graph"].
A ready n:Plan has one n:entry and n:usesGraph pins. Only a ready plan can run.
All component invocations map between public concept IRI keys and local n:portName values.
A goal can pin typed n:availablePort and n:requiredPort descriptors in its own graph
or an explicitly imported graph. Each mapped port retains its graph as evidence.

A goal's n:requires and n:available are concept IRIs. A component's stable IRI
has type n:Component (or a subclass), n:requires and n:provides. It may declare
n:entry locally and use n:usesGraph to pin an external graph containing the state.
An independently published n:Implementation has its own IRI and n:version,
n:implements the component, pins its n:componentGraph and supplies its own n:entry.
Its n:scope can further restrict the contract. Its n:requiresCheck obligations
apply together with the contract's checks. Goal n:usesGraph can pin an implementation
release. Otherwise competing releases are identified in the candidate explanations.
Concepts match by identity, rdf:type and transitive rdfs:subClassOf. n:scope
on a component must cover each requested goal scope. n:componentType restricts
the producers of the final outputs. Supply ontology graph IRIs explicitly.

Every participating component must explicitly n:satisfies each named
n:hardConstraint. A numeric hard constraint instead names n:metric and an
inclusive n:min and/or n:max. Use n:minimize or n:maximize on the goal to
request Pareto comparison by metric predicate IRI. Values must be finite RDF
numbers in the unit of that predicate. For a multi-step route declare the
metric's n:aggregate as n:sum, n:min or n:max in a knowledge graph.
All hard bounds apply to the complete route. A Pareto goal requires selection of a
returned candidate IRI, even when only one candidate is nondominated. Pass choice=
to select a candidate while keeping the published goal immutable.
Without objectives we prefer fewer steps and ask for selection on ties.

An n:resource is information (shareable), exclusive (one use per invocation),
or consumable (one use per route). A concrete subjectInstance or subjectResource
identifies physical aliases. Otherwise a supply is identified by producer and output.
Goal deliveries are checked together. Generated Invoke steps run sequentially.

The search budget counts visited search states, examined producer alternatives
and Pareto-frontier comparisons. An unfinished search returns unknown, including
any provisional candidates. A goal's n:requiresEvidence IRIs are checked against
registered assessment graphs in the supplied graph set before enumerating routes.
Pass load_blob(digest) when a scope comparison needs the original material bytes.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from itertools import chain
import json

from pyoxigraph import Dataset, Literal, NamedNode, Quad, Store

from .rdf import NOEMA


TYPE = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")
SUBCLASS = NamedNode("http://www.w3.org/2000/01/rdf-schema#subClassOf")
XSD = "http://www.w3.org/2001/XMLSchema#"
DEFAULT_SEARCH_BUDGET = 10_000
NUMBERS = {
    XSD + t
    for t in (
        "decimal",
        "integer",
        "int",
        "long",
        "short",
        "byte",
        "nonNegativeInteger",
        "positiveInteger",
        "nonPositiveInteger",
        "negativeInteger",
        "unsignedInt",
        "unsignedLong",
        "unsignedShort",
        "unsignedByte",
        "float",
        "double",
    )
}


def n(local):
    return NamedNode(NOEMA + local)


def _iri(value):
    return value if isinstance(value, NamedNode) else NamedNode(value)


def _id(kind, parts):
    digest = sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()
    return NamedNode(NOEMA + kind + "/" + digest)


def _iris(values, field):
    if any(not isinstance(v, NamedNode) for v in values):
        raise ValueError(f"{field} requires concept or resource IRIs")
    return tuple(sorted(values, key=str))


def _number(value):
    if isinstance(value, Literal) and value.datatype.value in NUMBERS:
        try:
            number = Decimal(value.value)
            if number.is_finite():
                return number
        except InvalidOperation:
            pass
    raise ValueError(f"Expected a finite typed RDF number, got {value}")


class _Facts:
    def __init__(self, store, graph):
        if not store.contains_named_graph(graph):
            raise ValueError(f"Unknown graph {graph}")
        self.graph = graph
        self.rows = defaultdict(lambda: defaultdict(set))
        for q in store.quads_for_pattern(None, None, None, graph):
            self.rows[q.subject][q.predicate].add(q.object)

    def values(self, subject, predicate):
        return self.rows.get(subject, {}).get(predicate, set())

    def iris(self, subject, predicate):
        return _iris(self.values(subject, predicate), predicate)


class _Types:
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
class _Port:
    node: object
    graph: NamedNode
    name: str
    facets: dict

    def witness(self):
        result = {"graph": self.graph.value, "name": self.name}
        if isinstance(self.node, NamedNode):
            result["port"] = self.node.value
        return result


_FACETS = frozenset(
    """
    hasUnit unitCode quantityKind role subjectType subjectVariable subjectInstance subjectResource
    frame positiveDirection valueType encoding property environment geometry protocol tolerance
    samplingPeriod resource min max
""".split()
)


def _port_facets(facts, node):
    rows = facts.rows.get(node, {})
    result = {}
    supported = _FACETS | {"portName", "concept", "direction", "field", "pointer"}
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


def _read_port(facts, node):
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
    return concepts[0], _Port(node, facts.graph, name.value, facets)


def _match_port(source, target, bindings):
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
            elif key == "resource" and value == actual.get(key, Literal("information")):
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


def _bound_output(port, bindings):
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
    return _Port(port.node, port.graph, port.name, facets)


def _resource_mode(port):
    return port.facets[""].get("resource", Literal("information")).value if port else "information"


def _resource(port, concept, origin):
    mode = _resource_mode(port)
    if mode == "information":
        return mode, None
    facets = port.facets[""]
    for prop in ("subjectInstance", "subjectResource"):
        if prop in facets:
            if not isinstance(facets[prop], NamedNode):
                raise ValueError(f"Physical resource {prop} must be an IRI on {port.node}")
            return mode, ("subject", facets[prop].value)
    # An unnamed physical output belongs to this producer. A subtype match or
    # a second consumer port must not turn it into a fresh unit of material.
    return mode, ("supply", origin["graph"], origin.get("component"), concept.value)


@dataclass(frozen=True)
class _Implementation:
    root: NamedNode
    facts: _Facts
    version: str

    def ref(self):
        return {
            "implementation": self.root.value,
            "implementation_graph": self.facts.graph.value,
            "implementation_version": self.version,
        }


@dataclass(frozen=True)
class _Component:
    root: NamedNode
    facts: _Facts
    needs: tuple
    outputs: tuple
    entries: tuple
    membership: tuple
    implementation: _Implementation | None = None

    def ref(self):
        ref = {"component": self.root.value, "graph": self.facts.graph.value}
        if self.implementation:
            ref.update(self.implementation.ref())
        return ref

    def values(self, predicate):
        return self.facts.values(self.root, predicate)

    def implementation_values(self, predicate):
        impl = self.implementation
        return impl.facts.values(impl.root, predicate) if impl else set()

    def requirements(self, prop):
        predicate = n(prop)
        return _iris(self.values(predicate) | self.implementation_values(predicate), predicate)


class _Request:
    def __init__(self, facts):
        goals = [s for s in facts.rows if n("Goal") in facts.values(s, TYPE)]
        if len(goals) != 1 or not isinstance(goals[0], NamedNode):
            raise ValueError("The goal graph must contain exactly one named n:Goal")
        (self.root,) = goals
        self.graph = facts.graph
        self.facts = facts

        def iris(field):
            return facts.iris(self.root, n(field))

        self.needs = iris("requires")
        if not self.needs:
            raise ValueError("Goal has no n:requires")
        self.available = iris("available")
        self.scopes = iris("scope")
        self.types = iris("componentType")
        self.checks = iris("requiresCheck")
        self.evidence = iris("requiresEvidence")
        self.dependencies = iris("usesGraph")
        controls = {
            "requires",
            "available",
            "availablePort",
            "requiredPort",
            "scope",
            "componentType",
            "requiresCheck",
            "requiresEvidence",
            "usesGraph",
            "select",
            "minimize",
            "maximize",
            "hardConstraint",
            "version",
            "title",
            "description",
        }
        for predicate in facts.rows[self.root]:
            if predicate.value.startswith(NOEMA) and predicate.value[len(NOEMA) :] not in controls:
                raise ValueError(f"Unsupported n:Goal property {predicate}")
        self.selected = iris("select")
        if len(self.selected) > 1:
            raise ValueError("Goal permits only one n:select")
        self.minimize = iris("minimize")
        self.maximize = iris("maximize")
        if set(self.minimize) & set(self.maximize):
            raise ValueError("A metric cannot be both minimized and maximized")
        self.guarantees = []
        self.bounds = []
        for node in facts.values(self.root, n("hardConstraint")):
            props = facts.rows.get(node, {})
            if any(k in props for k in (n("metric"), n("min"), n("max"))):
                metrics = facts.iris(node, n("metric"))
                if len(metrics) != 1 or set(props) - {TYPE, n("metric"), n("min"), n("max")}:
                    raise ValueError(f"Unsupported numeric n:hardConstraint {node}")
                bounds = {}
                for endpoint in ("min", "max"):
                    values = facts.values(node, n(endpoint))
                    if values:
                        if len(values) != 1:
                            raise ValueError(f"Ambiguous constraint {endpoint} on {node}")
                        bounds[endpoint] = _number(next(iter(values)))
                if not bounds:
                    raise ValueError(f"Missing bound on n:hardConstraint {node}")
                self.bounds.append((metrics[0], bounds))
            elif isinstance(node, NamedNode):
                self.guarantees.append(node)
            else:
                raise ValueError(f"Unsupported anonymous n:hardConstraint {node}")
        self.guarantees.sort(key=str)
        self.bounds.sort(key=lambda bound: (str(bound[0]), str(bound[1])))


@dataclass
class _Call:
    component: _Component
    resolved: bool = False


class _BudgetExhausted(Exception):
    pass


class _Search:
    def __init__(self, request, graphs, types, budget):
        self.goal = request
        self.types = types
        self.budget = budget
        self.explored = 0
        self.facts_by_graph = {f.graph: f for f in graphs}
        self.components = []
        self.near = {}
        self.ports = lru_cache(maxsize=None)(self.ports)
        self.available_ports = self.goal_ports("availablePort", request.available)
        self.required_ports = self.goal_ports("requiredPort", request.needs)
        self.aggregation = defaultdict(set)
        declarations = {}
        implementations = []
        for facts in graphs:
            for root, properties in sorted(facts.rows.items(), key=lambda row: str(row[0])):
                for mode in properties.get(n("aggregate"), ()):
                    self.aggregation[root].add((mode, facts.graph))
                if n("implements") in properties and n(
                    "ImplementationBinding"
                ) not in properties.get(TYPE, ()):
                    implementations.append((facts, root))
                    continue
                if TYPE not in properties:
                    continue
                for cls in sorted(properties[TYPE], key=str):
                    parent_path = types.path(cls, n("Component"), class_only=True)
                    if parent_path is not None:
                        membership = ((root, TYPE, cls, facts.graph), *parent_path)
                        break
                else:
                    continue
                if not isinstance(root, NamedNode):
                    raise ValueError("n:Component needs a stable IRI")
                component = _Component(
                    root,
                    facts,
                    facts.iris(root, n("requires")),
                    facts.iris(root, n("provides")),
                    facts.iris(root, n("entry")),
                    membership,
                )
                declarations[facts.graph, root] = component
        alternatives = defaultdict(list)
        for facts, root in implementations:
            owner = facts.iris(root, n("componentGraph"))
            target = facts.iris(root, n("implements"))
            versions = facts.values(root, n("version"))
            if (
                not isinstance(root, NamedNode)
                or len(owner) != 1
                or len(target) != 1
                or len(versions) != 1
            ):
                raise ValueError(
                    f"Implementation {root} requires one component, contract graph and version"
                )
            (version,) = versions
            if (
                not isinstance(version, Literal)
                or version.datatype.value != XSD + "string"
                or not version.value
            ):
                raise ValueError(f"Expected an implementation version string on {root}")
            key = (owner[0], target[0])
            if key not in declarations:
                self.reject(
                    "missing_component_revision",
                    implementation=root.value,
                    component=target[0].value,
                    graph=owner[0].value,
                )
                continue
            impl = _Implementation(root, facts, version.value)
            alternatives[key].append(
                replace(
                    declarations[key], implementation=impl, entries=facts.iris(root, n("entry"))
                )
            )
        for key, component in declarations.items():
            pinned = [
                c for c in alternatives[key] if c.implementation.facts.graph in request.dependencies
            ]
            if pinned:
                self.components.extend(pinned)
                continue
            if component.entries or not alternatives[key]:
                self.components.append(component)
            self.components.extend(alternatives[key])

    def spend(self):
        if self.explored == self.budget:
            raise _BudgetExhausted
        self.explored += 1

    def reject(self, reason, **detail):
        record = {"reason": reason, **detail}
        self.near[json.dumps(record, sort_keys=True)] = record

    def checks(self, c, final):
        reasons = []
        evidence = []
        if len(c.entries) != 1:
            reasons.append(("invalid_entry", {}))
        for guarantee in self.goal.guarantees:
            if guarantee not in c.requirements("satisfies"):
                reasons.append(("unproven_constraint", {"constraint": guarantee.value}))
        for scope in self.goal.scopes:
            scopes = c.facts.iris(c.root, n("scope"))
            cover = next((w for s in scopes if (w := self.types.witness([scope], s))), None)
            if cover:
                evidence.append(cover)
            else:
                reasons.append(
                    (
                        "scope_mismatch",
                        {"scope": scope.value, "declared": [s.value for s in scopes]},
                    )
                )
            narrower = c.implementation_values(n("scope"))
            if narrower:
                for implementation_scope in sorted(narrower, key=str):
                    match = self.types.witness([scope], implementation_scope)
                    if match:
                        evidence.append(match)
                        break
                else:
                    reasons.append(
                        (
                            "implementation_scope_mismatch",
                            {"scope": scope.value, "declared": sorted(v.value for v in narrower)},
                        )
                    )
        if final:
            for cls in self.goal.types:
                match = self.types.witness(c.facts.iris(c.root, TYPE), cls, class_only=True)
                if match:
                    evidence.append(match)
                else:
                    reasons.append(("component_type_mismatch", {"required_type": cls.value}))
        return reasons, evidence

    def routes(self):
        # Keep continuations on an explicit DFS stack. Deep acyclic plans are limited
        # by the request's work budget, independently of Python's recursion limit.
        needs = tuple((concept, ()) for concept in self.goal.needs)
        stack = [iter([((), needs)])]
        while stack:
            item = next(stack[-1], None)
            if item is None:
                stack.pop()
                continue
            self.spend()
            built, pending = item
            if not pending:
                yield built
                continue
            current, rest = pending[0], pending[1:]
            if isinstance(current, _Call):
                c = current.component
                if any(p.root == c.root and p != c for p in built):
                    self.reject("component_version_conflict", **c.ref())
                    continue
                current.resolved = True
                stack.append(iter([(built if c in built else (*built, c), rest)]))
            else:
                need, active = current
                stack.append(self.producers(need, built, active, rest))

    def producers(self, need, built, active, rest):
        feasible = False
        final = not active
        if final:
            targets = [self.required_ports.get(need)]
        else:
            targets = [
                p for concept, p in self.ports(active[-1], "input").values() if concept == need
            ]
        typed = any(p is not None and p.facets != {"": {}} for p in targets)
        if not final or not (
            self.goal.guarantees or self.goal.types or self.goal.scopes or self.goal.checks
        ):
            raw = self.types.witness(self.goal.available, need)
            if raw:
                feasible = True
                yield built, rest
                port = self.available_ports.get(_iri(raw["actual"]))
                if (
                    not typed
                    and _resource_mode(port) == "information"
                    and not (
                        final and (self.goal.bounds or self.goal.minimize or self.goal.maximize)
                    )
                ):
                    return
        for c in built:
            source = self.types.witness(c.outputs, need)
            if source and not self.checks(c, final)[0]:
                feasible = True
                yield built, rest
                port = dict(self.ports(c, "output").values())[_iri(source["actual"])]
                if not typed and _resource_mode(port) == "information":
                    return
        for c in self.components:
            self.spend()
            match = self.types.witness(c.outputs, need)
            if not match:
                broader = next((o for o in c.outputs if self.types.path(need, o) is not None), None)
                if broader is not None:
                    self.reject(
                        "output_too_broad", **c.ref(), required=need.value, provided=broader.value
                    )
                continue
            ref = {**c.ref(), "required": need.value, "match": match}
            reasons, _ = self.checks(c, final)
            if reasons:
                for code, detail in reasons:
                    self.reject(code, **ref, **detail)
                continue
            if c in active:
                self.reject("cycle", **ref, via=[p.ref() for p in active])
                continue
            call = _Call(c)
            ancestors = (*active, c)
            inputs = tuple((concept, ancestors) for concept in c.needs)
            yield built, (*inputs, call, *rest)
            if call.resolved:
                feasible = True
            else:
                self.reject("unresolved_inputs", **ref, inputs=[v.value for v in c.needs])
        if not feasible and active:
            self.reject("missing_input", **active[-1].ref(), required=need.value)

    def goal_ports(self, prop, concepts):
        root = self.goal.root
        facts = self.goal.facts
        ports = {}
        imports = [
            self.facts_by_graph[g] for g in self.goal.dependencies if g in self.facts_by_graph
        ]
        for node in facts.values(root, n(prop)):
            owners = [f for f in [facts, *imports] if f.values(node, n("concept"))]
            if len(owners) != 1:
                raise ValueError(f"{prop} must cite one pinned port description for {node}")
            concept, port = _read_port(owners[0], node)
            if concept not in concepts or concept in ports:
                raise ValueError(f"Unbound or ambiguous {prop} for {concept}")
            ports[concept] = port
        return ports

    def ports(self, c, direction):
        ports = {}
        declared = set()
        concepts = c.needs if direction == "input" else c.outputs
        for node in c.values(n(direction + "Port")):
            concept, port = _read_port(c.facts, node)
            if (
                concept not in concepts
                or port.name in ports
                or direction == "output"
                and concept in declared
            ):
                raise ValueError(f"Unbound or ambiguous {direction}Port for {concept} on {c.root}")
            ports[port.name] = (concept, port)
            declared.add(concept)
        for concept in concepts:
            if concept not in declared:
                if concept.value in ports:
                    raise ValueError(f"Repeated {direction} port name on {c.root}: {concept}")
                ports[concept.value] = (concept, None)
        return dict(sorted(ports.items(), key=lambda item: (item[1][0].value, item[0])))

    def wire(self, need, target, supplies, bindings, consumed, in_use, *, consumer):
        matches = []
        mismatches = []
        conflicts = []
        for concept, (port, origin) in supplies.items():
            witness = self.types.witness([concept], need)
            if witness is None:
                continue
            trial = dict(bindings)
            reason = _match_port(port, target, trial)
            if reason:
                mismatches.append({"source": origin, "detail": reason})
                continue
            mode, resource = _resource(port, concept, origin)
            if resource in consumed or resource in in_use:
                conflicts.append(
                    {
                        "reason": "resource_consumed" if resource in consumed else "resource_alias",
                        "mode": mode,
                        "material": resource[-1],
                        "supply": concept.value,
                        "first_use": consumed.get(resource) or in_use[resource],
                    }
                )
                continue
            witness.update(origin)
            if port:
                witness["source_port"] = port.witness()
            if target:
                witness["target_port"] = target.witness()
            matches.append((witness, trial, mode, resource))
        if len(matches) == 1:
            witness, resolved, mode, resource = matches[0]
            bindings.update(resolved)
            if resource is not None:
                witness["resource"] = mode
                witness["material"] = resource[-1]
                in_use[resource] = {
                    "consumer": consumer,
                    "required": need.value,
                    "port": target.name if target else need.value,
                }
                if mode == "consumable":
                    consumed[resource] = in_use[resource]
            return witness
        if conflicts and not matches:
            for conflict in conflicts:
                self.reject(**conflict, consumer=consumer, required=need.value)
            return None
        self.reject(
            "ambiguous_input" if matches else "interface_mismatch",
            required=need.value,
            consumer=consumer,
            alternatives=[m[0]["actual"] for m in matches],
            mismatches=mismatches,
        )
        return None

    def dependency_closure(self, graphs):
        pending = list(graphs)
        visited = set()
        while pending:
            graph = pending.pop()
            if graph in visited:
                continue
            visited.add(graph)
            if facts := self.facts_by_graph.get(graph):
                pending.extend(facts.iris(graph, n("usesGraph")))
        return visited

    def reachable_checks(self, steps, pins):
        facts = [self.facts_by_graph[_iri(pin)] for pin in pins]
        pending = [step.entries[0] for step in steps]
        visited, checks = set(), set()
        while pending:
            state = pending.pop()
            if state in visited:
                continue
            visited.add(state)
            for graph in facts:
                if n("Check") in graph.values(state, TYPE):
                    checks.add(state.value)
                for edge in ("next", "then", "else", "body", "branch", "join"):
                    pending.extend(graph.values(state, n(edge)))
                for callee in graph.values(state, n("invokes")):
                    for source in facts:
                        pending.extend(source.values(callee, n("entry")))
        return checks

    def score(self, steps, route, pins):
        scores = {}
        metrics = set(self.goal.minimize + self.goal.maximize)
        metrics.update(metric for metric, _ in self.goal.bounds)
        for metric in sorted(metrics, key=str):
            values = []
            for c in steps:
                terms = c.implementation_values(metric) or c.values(metric)
                if len(terms) != 1:
                    self.reject(
                        "missing_or_ambiguous_metric", **c.ref(), metric=metric.value, steps=route
                    )
                    return None
                try:
                    values.append(_number(next(iter(terms))))
                except ValueError:
                    self.reject("invalid_metric", **c.ref(), metric=metric.value, steps=route)
                    return None
            if len(values) == 1:
                score = values[0]
            else:
                declarations = self.aggregation.get(metric, set())
                modes = {m for m, _ in declarations}
                if modes == {n("sum")}:
                    with localcontext() as ctx:
                        if values:
                            ctx.prec = (
                                max(v.adjusted() for v in values)
                                - min(v.as_tuple().exponent for v in values)
                                + len(str(len(values)))
                                + 2
                            )
                        score = sum(values, Decimal(0))
                elif values and modes == {n("max")}:
                    score = max(values)
                elif values and modes == {n("min")}:
                    score = min(values)
                else:
                    self.reject("unknown_aggregation", metric=metric.value, steps=route)
                    return None
                pins.update(graph.value for _, graph in declarations)
            scores[metric.value] = score
        violated = False
        for metric, bounds in self.goal.bounds:
            score = scores[metric.value]
            if (
                "min" in bounds
                and score < bounds["min"]
                or "max" in bounds
                and score > bounds["max"]
            ):
                self.reject(
                    "constraint_violation",
                    metric=metric.value,
                    value=str(score),
                    bounds={k: str(v) for k, v in bounds.items()},
                    steps=route,
                )
                violated = True
        if violated:
            return None
        return scores

    def assess(self, steps):
        pins = {self.goal.graph.value}
        proofs = []
        supplies = {
            c: (self.available_ports.get(c), {"graph": self.goal.graph.value})
            for c in self.goal.available
        }
        checks_required = {check.value for check in self.goal.checks}
        dependencies = set(self.goal.dependencies)
        consumed = {}
        for c in steps:
            checks_required.update(check.value for check in c.requirements("requiresCheck"))
            dependencies.update(c.requirements("usesGraph"))
            pins.add(c.facts.graph.value)
            if c.implementation:
                dependencies.update((c.facts.graph, c.implementation.facts.graph))
            pins.update(edge[3].value for edge in c.membership)
            final = any(self.types.witness(c.outputs, need) for need in self.goal.needs)
            _, checks = self.checks(c, final)
            local_inputs, local_outputs = self.ports(c, "input"), self.ports(c, "output")
            bindings = {}
            in_use = {}
            inputs = [
                self.wire(
                    need,
                    port,
                    supplies,
                    bindings,
                    consumed,
                    in_use,
                    consumer=c.root.value,
                )
                for need, port in local_inputs.values()
            ]
            if any(m is None for m in inputs):
                return None
            proofs.append(
                {
                    **c.ref(),
                    "entry": c.entries[0].value,
                    "inputs": inputs,
                    "checks": checks,
                    "satisfies": [g.value for g in self.goal.guarantees],
                    "evidence": [v.value for v in c.requirements("evidence")],
                    "input_keys": {name: m["actual"] for name, m in zip(local_inputs, inputs)},
                    "output_keys": {
                        name: concept.value for name, (concept, _) in local_outputs.items()
                    },
                }
            )
            issued = set()
            for concept, port in local_outputs.values():
                output = _bound_output(port, bindings)
                _, identity = _resource(output, concept, c.ref())
                if identity is not None:
                    if identity in issued or identity in consumed:
                        self.reject(
                            "resource_consumed" if identity in consumed else "resource_alias",
                            **c.ref(),
                            material=identity[-1],
                            provided=concept.value,
                        )
                        return None
                    issued.add(identity)
                supplies[concept] = (output, c.ref())
        closure = self.dependency_closure(dependencies)
        missing_graphs = closure - self.facts_by_graph.keys()
        if missing_graphs:
            self.reject(
                "missing_graph",
                graph=min(g.value for g in missing_graphs),
                steps=[c.ref() for c in steps],
            )
            return None
        pins.update(g.value for g in closure)
        for proof in proofs:
            proof["evidence_graphs"] = {}
            for evidence in proof["evidence"]:
                owners = [
                    g for g in sorted(pins) if _iri(evidence) in self.facts_by_graph[_iri(g)].rows
                ]
                if len(owners) != 1:
                    self.reject(
                        "ambiguous_evidence" if owners else "missing_evidence",
                        evidence=evidence,
                        component=proof["component"],
                        graphs=owners,
                    )
                    return None
                proof["evidence_graphs"][evidence] = owners[0]
        goals = []
        goal_bindings = {}
        delivered = {}
        for need in self.goal.needs:
            match = self.wire(
                need,
                self.required_ports.get(need),
                supplies,
                goal_bindings,
                consumed,
                delivered,
                consumer=self.goal.root.value,
            )
            if not match:
                return None
            goals.append(match)
        for proof in chain(goals, *(p["inputs"] + p["checks"] for p in proofs)):
            pins.update(edge[3] for edge in proof["path"])
            for key in ("source_port", "target_port"):
                if key in proof:
                    pins.add(proof[key]["graph"])
        route = [c.ref() for c in steps]
        scores = self.score(steps, route, pins)
        if scores is None:
            return None
        if checks_required:
            reachable = self.reachable_checks(steps, pins)
            missing = sorted(checks_required - reachable)
            if missing:
                self.reject("unreachable_check", checks=missing, steps=route)
                return None
        rank = tuple(scores[m.value] for m in self.goal.minimize) + tuple(
            scores[m.value].copy_negate() for m in self.goal.maximize
        )
        for c in steps:
            if c.implementation:
                allowed = self.dependency_closure(
                    [c.facts.graph, c.implementation.facts.graph, *c.requirements("usesGraph")]
                )
                owners = [
                    g for g in pins if self.facts_by_graph[_iri(g)].values(c.entries[0], TYPE)
                ]
                if len(owners) != 1 or _iri(owners[0]) not in allowed:
                    self.reject(
                        "invalid_implementation_entry",
                        **c.ref(),
                        entry=c.entries[0].value,
                        owners=sorted(owners),
                    )
                    return None
                required = {v.value for v in c.requirements("requiresCheck")}
                if required:
                    missing = required - self.reachable_checks([c], allowed)
                    if missing:
                        self.reject("unreachable_check", **c.ref(), checks=sorted(missing))
                        return None
                continue
            # An Invoke looks up the stable IRI across all pins. Two entries
            # for the same component would turn this choice into a runtime ambiguity.
            entries = set().union(
                *(
                    self.facts_by_graph[_iri(pin)].values(c.root, n("entry"))
                    for pin in pins
                    if _iri(pin) in self.facts_by_graph
                )
            )
            if entries != set(c.entries):
                self.reject("component_version_conflict", **c.ref(), steps=route)
                return None
        metrics = {m: str(v) for m, v in scores.items()}
        identifier = _id(
            "candidate",
            [
                self.goal.root.value,
                self.goal.graph.value,
                sorted(pins),
                route,
                metrics,
                sorted(checks_required),
                [p["entry"] for p in proofs],
            ],
        )
        return rank or (len(steps),), {
            "id": identifier.value,
            "steps": proofs,
            "outputs": goals,
            "graphs": sorted(pins),
            "metrics": metrics,
            "requires_checks": sorted(checks_required),
        }


def _bind_implementation(state, step, facts_by_graph, add):
    """Give this Invoke the contract's port checks and the selected revision's entry."""
    binding = NamedNode(state.value + "/binding")
    component, impl = _iri(step["component"]), _iri(step["implementation"])
    contract = facts_by_graph[_iri(step["graph"])]
    implementation = facts_by_graph[_iri(step["implementation_graph"])]
    add(binding, TYPE, n("ImplementationBinding"))
    add(binding, n("implements"), component)
    add(binding, n("componentGraph"), contract.graph)
    add(binding, n("usesImplementation"), impl)
    add(binding, n("implementationGraph"), implementation.graph)
    add(binding, n("version"), Literal(step["implementation_version"]))
    add(binding, n("entry"), _iri(step["entry"]))
    for owner, definition in ((contract, component), (implementation, impl)):
        for check in owner.iris(definition, n("requiresCheck")):
            add(binding, n("requiresCheck"), check)

    # Runtime checks ports in the callee's named graph. Copy its declared facets
    # and mint stable node names for anonymous author ports and fields.
    def copy_facets(source, target):
        for predicate, values in contract.rows[source].items():
            if predicate.value.startswith(NOEMA) and predicate != n("field"):
                for value in values:
                    add(target, predicate, value)

    for direction in ("inputPort", "outputPort"):
        for port in contract.values(component, n(direction)):
            concept, descriptor = _read_port(contract, port)
            local = _id("port", [binding.value, direction, concept.value, descriptor.name])
            add(binding, n(direction), local)
            copy_facets(port, local)
            for field in contract.values(port, n("field")):
                (pointer,) = contract.values(field, n("pointer"))
                local_field = _id("field", [local.value, pointer.value])
                add(local, n("field"), local_field)
                copy_facets(field, local_field)
    return binding


def _emit(goal, result, chosen, semantic_basis, facts_by_graph):
    # Include the decision in the identity, so different choices can coexist.
    root = _id("plan", [goal.graph.value, goal.root.value, semantic_basis, result])
    graph = Dataset()

    def add(s, p, o):
        graph.add(Quad(s, p, o, root))

    add(root, TYPE, n("Plan"))
    if semantic_basis:
        add(root, n("semanticBasis"), _iri(semantic_basis))
    add(root, n("goal"), goal.root)
    add(root, n("goalGraph"), goal.graph)
    add(root, n("status"), n(result["status"]))
    for graph_iri in result.get("evidence_graphs", ()):
        add(root, n("evidenceGraph"), _iri(graph_iri))
    for index, record in enumerate(result.get("evidence_decisions", ())):
        decision = NamedNode(f"{root.value}/evidence/{index}")
        record["decision_ref"] = decision.value
        add(root, n("requiresEvidence"), _iri(record["requirement"]))
        add(root, n("evidenceDecision"), decision)
        add(decision, TYPE, n("EvidenceDecision"))
        add(decision, n("status"), n(record["status"]))
        for key, prop in (
            ("requirement", "requirement"),
            ("requirement_graph", "requirementGraph"),
            ("judgment", "judgment"),
            ("assessment_graph", "assessmentGraph"),
            ("scope", "scope"),
            ("result_ref", "result"),
            ("witness", "witness"),
        ):
            if record.get(key):
                add(decision, n(prop), _iri(record[key]))
        for limit in record.get("limits", ()):
            add(decision, n("limit"), Literal(limit))
    for candidate in result["candidates"]:
        choice = _iri(candidate["id"])
        add(root, n("candidate"), choice)
        for step in candidate["steps"]:
            add(choice, n("usesComponent"), _iri(step["component"]))
            if "implementation" in step:
                add(choice, n("usesImplementation"), _iri(step["implementation"]))
                add(choice, n("usesGraph"), _iri(step["implementation_graph"]))
            for proof in step["inputs"]:
                wire = _id("wire", [choice.value, step["component"], proof])
                add(choice, n("connection"), wire)
                add(wire, n("requires"), _iri(proof["required"]))
                add(wire, n("provides"), _iri(proof["actual"]))
                if "resource" in proof:
                    add(wire, n("resource"), Literal(proof["resource"]))
                    add(wire, n("material"), _iri(proof["material"]))
                for side, prop in (("source_port", "fromPort"), ("target_port", "toPort")):
                    if desc := proof.get(side):
                        add(wire, n("usesGraph"), _iri(desc["graph"]))
                        if "port" in desc:
                            add(wire, n(prop), _iri(desc["port"]))
            add(choice, n("usesGraph"), _iri(step["graph"]))
            for evidence, owner in step["evidence_graphs"].items():
                add(choice, n("evidence"), _iri(evidence))
                add(choice, n("usesGraph"), _iri(owner))
        for metric, value in candidate["metrics"].items():
            observation = _id("score", [choice.value, metric])
            add(choice, n("score"), observation)
            add(observation, n("metric"), _iri(metric))
            add(
                observation,
                n("value"),
                Literal(format(Decimal(value), "f"), datatype=_iri(XSD + "decimal")),
            )
    for detail in result["near_matches"]:
        rejection = _id("rejection", [root.value, detail])
        add(root, n("nearMatch"), rejection)
        add(rejection, n("reason"), Literal(detail["reason"]))
        if detail["reason"] == "search_budget_exhausted":
            add(rejection, n("searchBudget"), Literal(detail["search_budget"]))
            add(rejection, n("explored"), Literal(detail["explored"]))
        if detail["reason"] in {"resource_alias", "resource_consumed"}:
            add(rejection, n("material"), _iri(detail["material"]))
            if first := detail.get("first_use"):
                add(rejection, n("firstConsumer"), _iri(first["consumer"]))
                add(rejection, n("firstPortName"), Literal(first["port"]))
        for field in (
            "component",
            "graph",
            "provided",
            "required",
            "constraint",
            "metric",
            "requirement",
        ):
            value = detail.get(field, [])
            for item in [value] if isinstance(value, str) else value:
                add(rejection, n(field), _iri(item))
    if chosen:
        for index, output in enumerate(chosen["outputs"]):
            binding = NamedNode(f"{root.value}/output/{index}")
            add(root, n("resultBinding"), binding)
            add(binding, n("concept"), _iri(output["required"]))
            add(binding, n("dataKey"), _iri(output["actual"]))
        add(root, n("selected"), NamedNode(chosen["id"]))
        for graph_iri in chosen["graphs"]:
            add(root, n("usesGraph"), NamedNode(graph_iri))
        for check in chosen["requires_checks"]:
            add(root, n("requiresCheck"), _iri(check))
        steps = chosen["steps"]
        states = [NamedNode(root.value + "/step/" + str(i)) for i in range(len(steps) + 1)]
        entry = states[0]
        for state, step, successor in zip(states, steps, states[1:]):
            add(state, TYPE, n("Invoke"))
            callee = _iri(step["component"])
            if "implementation" in step:
                callee = _bind_implementation(state, step, facts_by_graph, add)
                add(state, n("usesGraph"), root)
            add(state, n("invokes"), callee)
            add(state, n("next"), successor)
            for direction in ("input", "output"):
                for i, (local, key) in enumerate(step[direction + "_keys"].items()):
                    port = NamedNode(f"{state.value}/{direction}/{i}")
                    add(state, n(direction), port)
                    add(port, n("portName"), Literal(local))
                    add(port, n("dataKey"), Literal(key))
        add(states[-1], TYPE, n("Final"))
        add(root, n("entry"), entry)
        result["entry"] = entry.value
    result["plan_graph"] = root.value
    return graph, result


def _choose(search, goal):
    ranked = []
    seen = set()
    exhausted = False
    try:
        for steps in search.routes():
            if steps in seen:
                continue
            seen.add(steps)
            candidate = search.assess(steps)
            if candidate is None:
                continue
            rank, _ = candidate
            kept = []
            for other in ranked:
                search.spend()
                previous = other[0]
                if previous != rank and all(x <= y for x, y in zip(previous, rank)):
                    break
                if previous == rank or any(x > y for x, y in zip(rank, previous)):
                    kept.append(other)
            else:
                ranked = [*kept, candidate]
    except _BudgetExhausted:
        exhausted = True
        search.reject(
            "search_budget_exhausted", search_budget=search.budget, explored=search.explored
        )
    frontier = [candidate for _, candidate in ranked]
    frontier.sort(key=lambda candidate: candidate["id"])
    chosen = None
    if exhausted:
        status = "unknown"
    elif goal.selected:
        chosen = next((c for c in frontier if c["id"] == goal.selected[0].value), None)
        if chosen is None:
            search.reject("invalid_selection", selected=goal.selected[0].value)
    elif len(frontier) == 1 and not (goal.minimize or goal.maximize):
        chosen = frontier[0]
    if not frontier and not exhausted:
        search.reject("unsatisfied_goal", required=[need.value for need in goal.needs])
    if not exhausted:
        status = "ready" if chosen else "selection_required" if frontier else "blocked"
    result = {
        "status": status,
        "goal": goal.root.value,
        "candidates": frontier,
        "selected": chosen["id"] if chosen else None,
        "near_matches": [search.near[key] for key in sorted(search.near)],
    }
    if exhausted:
        result.update(search_budget=search.budget, explored=search.explored)
    return chosen, result


def plan(
    dataset: Store,
    goal_graph_iri,
    knowledge_graph_iris,
    *,
    choice=None,
    semantic_basis=None,
    search_budget=DEFAULT_SEARCH_BUDGET,
    load_blob=None,
):
    """Plan within a positive work budget. Incomplete searches have status unknown."""
    if type(search_budget) is not int or search_budget <= 0:
        raise ValueError("search_budget must be a positive integer")
    goal_facts = _Facts(dataset, _iri(goal_graph_iri))
    goal = _Request(goal_facts)
    if choice is not None:
        selected = (_iri(choice),)
        if goal.selected and goal.selected != selected:
            raise ValueError("choice conflicts with the goal's n:select")
        goal.selected = selected
    from .graph_workspace import KIND, REGISTRY

    selected_graphs = set(map(_iri, knowledge_graph_iris)) | {goal.graph}
    assessments = {
        g for g in selected_graphs if Quad(g, KIND, Literal("assessment"), REGISTRY) in dataset
    }
    graphs = [
        _Facts(dataset, name)
        for name in sorted(selected_graphs - assessments - {goal.graph}, key=str)
    ]
    facts_by_graph = {f.graph: f for f in [goal_facts, *graphs]}
    decisions = []
    if goal.evidence:
        from .scope_evidence import entails

        for requirement in goal.evidence:
            decision = entails(dataset, requirement, selected_graphs, load_blob=load_blob)
            record = {"requirement": requirement.value, **decision}
            owners = [f for f in facts_by_graph.values() if f.values(requirement, n("claim"))]
            if len(owners) == 1:
                (owner,) = owners
                record["requirement_graph"] = owner.graph.value
                scopes = owner.values(requirement, n("scope"))
                if len(scopes) == 1:
                    (scope,) = scopes
                    if isinstance(scope, NamedNode):
                        record["scope"] = scope.value
            decisions.append(record)
    gaps = [
        {
            "reason": "evidence_not_entailed",
            "requirement": d["requirement"],
            "limits": d.get("limits", []),
        }
        for d in decisions
        if d["status"] != "pass"
    ]
    chosen = None
    if gaps:
        result = {
            "status": "unknown",
            "goal": goal.root.value,
            "selected": None,
            "candidates": [],
            "near_matches": gaps,
        }
    else:
        types = _Types([goal_facts, *graphs])
        search = _Search(goal, graphs, types, search_budget)
        search.facts_by_graph[goal.graph] = goal_facts
        chosen, result = _choose(search, goal)
    if decisions:
        result["evidence_decisions"] = decisions
        result["evidence_graphs"] = sorted(g.value for g in selected_graphs)
    graph, result = _emit(goal, result, chosen, semantic_basis, facts_by_graph)
    name = _iri(result["plan_graph"])
    if name in selected_graphs:
        raise ValueError(f"Plan graph collides with a supplied graph: {name}")
    return graph, result
