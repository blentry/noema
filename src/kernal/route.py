"""Propose ordered component calls or check a supplied sequence against a pinned RDF scope.

Proposals carry non-executable candidates. Only a successful check produces a workflow.
Feasibility replays the submitted calls. Optional optimality compares feasible routes within
the call and search limits.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from itertools import chain
import json

from pyoxigraph import Dataset, Literal, NamedNode, Quad, Store

from .knowledge import (
    Facts,
    Port,
    Types,
    bound_output,
    component_membership,
    match_port,
    n,
    read_port,
)
from . import selected_call
from .rdf import NOEMA, RDF_TYPE as TYPE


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


def _iri(value):
    if not isinstance(value, (NamedNode, str)):
        raise ValueError("Expected an absolute IRI")
    return value if isinstance(value, NamedNode) else NamedNode(value)


def _id(kind, parts):
    digest = sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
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
    material = _id("material", [origin, concept.value]).value
    return mode, ("subject", material)


def _bind_port(add, root, binding, key, port, facts_by_graph, *, material=None):
    """Pin a reusable descriptor, freezing anonymous ports and resolved variables."""
    if port is not None:
        source = facts_by_graph[port.graph]
        original_key, original = read_port(source, port.node)
        if original_key != key:
            raise ValueError(f"Source port {port.node} describes {original_key}, expected {key}")
        facets = port.facets
        if material and not {"subjectInstance", "subjectResource"}.intersection(facets[""]):
            facets = {**facets, "": {**facets[""], "subjectResource": _iri(material)}}
        if isinstance(port.node, NamedNode) and original.facets == facets:
            add(binding, n("sourcePort"), port.node)
            add(binding, n("portGraph"), port.graph)
            return
    else:
        facets = {"": {}}
    node = _iri(binding.value + "/port")
    add(binding, n("sourcePort"), node)
    add(binding, n("portGraph"), root)
    add(node, n("concept"), key)
    add(node, n("portName"), Literal(port.name if port is not None else key.value))
    # Preserve the author's exact numeric RDF terms. Binding a variable only
    # changes subject identity, never the field bounds.
    fields = {}
    if port is not None:
        fields = {next(iter(source.values(field, n("pointer")))).value: field
                  for field in source.values(port.node, n("field"))}
        fields[""] = port.node
    for index, (pointer, terms) in enumerate(sorted(facets.items())):
        field = node
        if pointer:
            field = _iri(f"{node.value}/field/{index}")
            add(node, n("field"), field)
            add(field, n("pointer"), Literal(pointer))
        for prop, term in terms.items():
            if isinstance(term, Fraction):
                (term,) = source.values(fields[pointer], n(prop))
            add(field, n(prop), term)


@dataclass(frozen=True)
class _Implementation:
    root: NamedNode
    facts: Facts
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
    facts: Facts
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

    def call(self):
        ref = self.ref()
        ref.pop("implementation_version", None)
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
    def __init__(self, request, graphs, types, budget, inherited, max_calls, submitted_length):
        self.goal = request
        self.types = types
        self.budget = budget
        self.explored = 0
        self.facts_by_graph = {f.graph: f for f in graphs}
        self.components = []
        self.near = {}
        self.ports = lru_cache(maxsize=None)(self.ports)
        self.facts_by_graph[request.graph] = request.facts
        available_ports = self.goal_ports("availablePort", request.available)
        self.required_ports = self.goal_ports("requiredPort", request.needs)
        self.inherited = inherited or {}
        self.deliveries = {}
        self.invalid_inheritance = False
        self.initial_supplies = {
            concept: (available_ports.get(concept), {"graph": request.graph.value})
            for concept in request.available
        }
        self.inherited_concepts = {}
        self.incomplete_comparison = False
        self.inherited_type_graphs = set()
        bindings = {}
        for key, port in sorted(self.inherited.items()):
            source = self.facts_by_graph.get(port.graph) if port else None
            if port and source is None:
                raise ValueError(f"Missing inherited port graph {port.graph}")
            concept = read_port(source, port.node)[0] if port else key
            self.inherited_concepts[key] = concept
            declared = available_ports.get(key)
            mismatch = match_port(port, declared, bindings)
            if key in self.initial_supplies:
                path = self.types.path(concept, key)
                if path is None:
                    mismatch = f"{concept} does not satisfy {key}"
                else:
                    self.inherited_type_graphs.update(edge[3] for edge in path)
            if mismatch:
                self.reject("inherited_port_mismatch", required=key.value, detail=mismatch)
                self.invalid_inheritance = True
            self.initial_supplies[key] = (
                port, {"graph": port.graph.value if port else request.graph.value,
                       "concept": concept.value}
            )
        self.available_concepts = {
            _iri(origin.get("concept", key)) for key, (_, origin) in self.initial_supplies.items()
        }
        self.resolved = lru_cache(maxsize=None)(self.resolved)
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
                membership = component_membership(facts, root, types)
                if membership is None:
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
                    f"Implementation {root} requires one component, component graph and version"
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
        self.max_calls = max_calls or max(1, len(self.components), submitted_length)

    def resolved(self, c):
        return selected_call.resolve(self.facts_by_graph, c.call(), self.types)

    def supplied(self, calls):
        available = {tuple(sorted(c.call().items())): c for c in self.components}
        steps = []
        for call in calls:
            revision = tuple((k, v) for k, v in sorted(call.items()) if k not in {"inputs", "outputs"})
            c = available.get(revision)
            if c is None:
                self.reject("unavailable_call", **call)
                return None
            steps.append(c)
        return self.assess(steps, calls=calls, deliveries=self.deliveries, allow_unscored=True)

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

    def coverage_checks(self, selected):
        witnesses = []
        covered = defaultdict(set)
        for component, revision, claims in selected.coverage:
            covered[component.value].update((revision.value, claim.value) for claim in claims)
            facts = self.facts_by_graph[revision]
            for subject in (component, *claims):
                declared = facts.iris(subject, n("scope"))
                for scope in self.goal.scopes:
                    witness = next((w for s in declared if (w := self.types.witness([scope], s))), None)
                    if witness is None:
                        self.reject(
                            "coverage_scope_mismatch", component=component.value, graph=revision.value,
                            subject=subject.value, scope=scope.value,
                        )
                        return None
                    witnesses.append(witness)

        implementation = (selected.implementation or selected.component).value
        implementation_graph = (selected.implementation_graph or selected.graph).value
        for record in self.evidence:
            component = record.get("component")
            if component not in covered:
                continue
            revision = record.get("component_graph")
            if (
                (revision, record.get("claim")) not in covered[component]
                or record.get("implementation", component) != implementation
                or record.get("implementation_graph", revision) != implementation_graph
            ):
                self.reject("coverage_evidence_mismatch", component=component,
                            requirement=record["requirement"])
                return None
            for scope in self.goal.scopes:
                evidence_scope = record.get("scope")
                witness = self.types.witness([scope], _iri(evidence_scope)) if evidence_scope else None
                if witness is None:
                    self.reject("coverage_evidence_scope_mismatch", component=component,
                                requirement=record["requirement"], scope=scope.value)
                    return None
                witnesses.append(witness)
        return witnesses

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
                if c not in built and len(built) == self.max_calls:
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
            raw = self.types.witness(self.available_concepts, need)
            if raw:
                feasible = True
                yield built, rest
                matching_ports = [
                    port for key, (port, origin) in self.initial_supplies.items()
                    if origin.get("concept", key.value) == raw["actual"]
                ]
                if (
                    not typed
                    and all(_resource_mode(port) == "information" for port in matching_ports)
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
            if len(built) >= self.max_calls:
                break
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
            concept, port = read_port(owners[0], node)
            if concept not in concepts or concept in ports:
                raise ValueError(f"Unbound or ambiguous {prop} for {concept}")
            ports[concept] = port
        return ports

    def ports(self, c, direction):
        ports = {}
        declared = set()
        concepts = c.needs if direction == "input" else c.outputs
        for node in c.values(n(direction + "Port")):
            concept, port = read_port(c.facts, node)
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

    def wire(self, need, target, supplies, bindings, consumed, in_use, *, consumer,
             required_key=None, preferred_key=None):
        matches = []
        mismatches = []
        conflicts = []
        for data_key, (port, origin) in supplies.items():
            if required_key is not None and data_key.value != required_key:
                continue
            concept = _iri(origin.get("concept", data_key))
            witness = self.types.witness([concept], need)
            if witness is None:
                continue
            trial = dict(bindings)
            reason = match_port(port, target, trial)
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
            witness["data_key"] = data_key.value
            if port:
                witness["source_port"] = port.witness()
            if target:
                witness["target_port"] = target.witness()
            matches.append((witness, trial, mode, resource))
        preferred = [m for m in matches if m[0]["data_key"] == preferred_key
                     and m[0]["actual"] == need.value]
        if preferred:
            matches = preferred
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
            alternatives=[m[0]["data_key"] for m in matches],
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
        sources = {g: self.facts_by_graph[g] for g in map(_iri, pins)}
        pending = [step.entries[0] for step in steps]
        visited, checks = set(), set()
        while pending:
            state = pending.pop()
            if state in visited:
                continue
            visited.add(state)
            owners = [f for f in sources.values() if f.values(state, TYPE)]
            if len(owners) != 1:
                continue
            (graph,) = owners
            kinds = graph.values(state, TYPE)
            if n("Final") in kinds:
                continue
            if n("Check") in kinds:
                checks.add(state.value)
            for edge in ("next", "then", "else", "body", "branch", "join"):
                pending.extend(graph.iris(state, n(edge)))
            if n("Invoke") in kinds:
                revisions = graph.iris(state, n("usesGraph"))
                for callee in graph.iris(state, n("invokes")):
                    entries = [f.iris(callee, n("entry")) for g, f in sources.items()
                               if (not revisions or g in revisions) and f.values(callee, n("entry"))]
                    if len(entries) == 1 and len(entries[0]) == 1 and len(revisions) <= 1:
                        pending.extend(entries[0])
        return checks

    def score(self, steps, route, pins, *, allow_unscored):
        scores = {}
        bounded = {metric for metric, _ in self.goal.bounds}
        metrics = set(self.goal.minimize + self.goal.maximize) | bounded
        for metric in sorted(metrics, key=str):
            values = []
            for c in steps:
                terms = c.implementation_values(metric) or c.values(metric)
                if len(terms) != 1:
                    self.reject(
                        "missing_or_ambiguous_metric", **c.ref(), metric=metric.value, steps=route
                    )
                    break
                try:
                    values.append(_number(next(iter(terms))))
                except ValueError:
                    self.reject("invalid_metric", **c.ref(), metric=metric.value, steps=route)
                    break
            if len(values) != len(steps):
                if metric in bounded or not allow_unscored:
                    return None
                continue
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
                    if metric in bounded or not allow_unscored:
                        return None
                    continue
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

    def assess(self, steps, *, calls=None, deliveries=None, allow_unscored=False):
        pins = {self.goal.graph.value}
        proofs = []
        supplies = self.initial_supplies.copy()
        checks_required = {check.value for check in self.goal.checks}
        dependencies = set(self.goal.dependencies)
        pins.update(port.graph.value for port in self.inherited.values() if port is not None)
        pins.update(graph.value for graph in self.inherited_type_graphs)
        consumed = {}
        seen = {}
        calls = [c.call() for c in steps] if calls is None else calls
        for position, (c, spec) in enumerate(zip(steps, calls, strict=True)):
            if c.root in seen and seen[c.root] != c:
                reason = "component_version_conflict"
                self.reject(reason, **c.ref())
                return None
            seen[c.root] = c
            checks_required.update(check.value for check in c.requirements("requiresCheck"))
            dependencies.update(c.requirements("usesGraph"))
            pins.add(c.facts.graph.value)
            if c.implementation:
                dependencies.update((c.facts.graph, c.implementation.facts.graph))
            pins.update(edge[3].value for edge in c.membership)
            reasons, checks = self.checks(c, final=False)
            if reasons:
                for reason, detail in reasons:
                    self.reject(reason, **c.ref(), **detail)
                return None
            try:
                selected = self.resolved(c)
            except selected_call.SelectionError as exc:
                self.reject(exc.reason, **exc.detail)
                return None
            pins.update(g.value for g in selected.pins)
            dependencies.update(selected.pins)
            coverage_checks = self.coverage_checks(selected)
            if coverage_checks is None:
                return None
            checks.extend(coverage_checks)
            for record in self.evidence:
                if record.get("component") == c.root.value and (
                    record.get("component_graph") != c.facts.graph.value
                    or record.get("implementation", c.root.value) != (
                        selected.implementation or selected.component
                    ).value
                    or record.get("implementation_graph", c.facts.graph.value) != (
                        selected.implementation_graph or selected.graph
                    ).value
                ):
                    self.reject("evidence_revision_mismatch", **c.ref(), requirement=record["requirement"])
                    return None
            local_inputs, local_outputs = self.ports(c, "input"), self.ports(c, "output")
            input_keys = spec.get("inputs", {})
            output_keys = spec.get("outputs", {})
            if input_keys.keys() - local_inputs.keys() or output_keys.keys() - local_outputs.keys():
                self.reject("unknown_port_binding", **c.ref())
                return None
            outputs = {
                name: output_keys.get(name, concept.value)
                for name, (concept, _) in local_outputs.items()
            }
            if len(set(outputs.values())) != len(outputs):
                self.reject("duplicate_output_binding", **c.ref())
                return None
            bindings = {}
            in_use = {}
            inputs = {}
            for name, (need, port) in local_inputs.items():
                match = self.wire(
                    need,
                    port,
                    supplies,
                    bindings,
                    consumed,
                    in_use,
                    consumer=c.root.value,
                    required_key=input_keys.get(name),
                )
                if match is None:
                    return None
                inputs[name] = match
            proofs.append(
                {
                    **c.ref(),
                    "entry": c.entries[0].value,
                    "position": position,
                    "coverage": [{"component": part.value, "graph": graph.value, "claims": [claim.value for claim in claims]}
                                 for part, graph, claims in selected.coverage],
                    "inputs": list(inputs.values()),
                    "checks": checks,
                    "satisfies": [g.value for g in self.goal.guarantees],
                    "evidence": [v.value for v in c.requirements("evidence")],
                    "input_keys": {name: match["data_key"] for name, match in inputs.items()},
                    "output_keys": outputs,
                }
            )
            issued = set()
            for name, (concept, port) in local_outputs.items():
                output = bound_output(port, bindings)
                origin = {**c.ref(), "position": position, "concept": concept.value}
                _, identity = _resource(output, concept, origin)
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
                key = _iri(outputs[name])
                if not allow_unscored and key in supplies:
                    previous_port, previous_origin = supplies[key]
                    previous_concept = previous_origin.get("concept", key.value)
                    # A fresh data key can retain the overwritten source for later calls.
                    if (previous_concept != concept.value or previous_port != output
                            or _resource_mode(output) != "information"
                            or self.goal.types and previous_origin.get("component") != c.root.value):
                        self.incomplete_comparison = True
                supplies[key] = (output, origin)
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
                preferred_key=need.value,
            )
            if not match:
                return None
            producer = match.get("component")
            if producer is None:
                if self.goal.guarantees or self.goal.scopes or self.goal.types:
                    self.reject("unqualified_available_output", required=need.value)
                    return None
            else:
                c = seen[_iri(producer)]
                reasons, witnesses = self.checks(c, final=True)
                if reasons:
                    for reason, detail in reasons:
                        self.reject(reason, **c.ref(), **detail)
                    return None
                proof = proofs[match["position"]]
                proof["checks"].extend(w for w in witnesses if w not in proof["checks"])
            goals.append(match)
        for proof in chain(goals, *(p["inputs"] + p["checks"] for p in proofs)):
            pins.update(edge[3] for edge in proof["path"])
            for key in ("source_port", "target_port"):
                if key in proof:
                    pins.add(proof[key]["graph"])
        route = [c.ref() for c in steps]
        scores = self.score(steps, route, pins, allow_unscored=allow_unscored)
        if scores is None:
            return None
        if checks_required:
            reachable = self.reachable_checks(steps, pins)
            missing = sorted(checks_required - reachable)
            if missing:
                self.reject("unreachable_check", checks=missing, steps=route)
                return None
        objectives = self.goal.minimize + self.goal.maximize
        rank = None
        if all(metric.value in scores for metric in objectives):
            rank = tuple(scores[m.value] for m in self.goal.minimize) + tuple(
                scores[m.value].copy_negate() for m in self.goal.maximize
            ) or (len(steps),)
        for c in steps:
            call = self.resolved(c)
            owners = [g for g in pins if self.facts_by_graph[_iri(g)].values(call.entry, TYPE)]
            if len(owners) != 1:
                self.reject("ambiguous_entry", **c.ref(), entry=call.entry.value, owners=sorted(owners))
                return None
            other_revisions = [g for g in pins if _iri(g) != c.facts.graph
                               and component_membership(self.facts_by_graph[_iri(g)], c.root, self.types) is not None]
            if other_revisions:
                self.reject("component_version_conflict", **c.ref(), revisions=sorted(other_revisions))
                return None
            if call.checks:
                missing = {check.value for check in call.checks} - self.reachable_checks([c], call.pins)
                if missing:
                    self.reject("unreachable_check", **c.ref(), checks=sorted(missing))
                    return None
        metrics = {m: str(v) for m, v in scores.items()}
        identifier = _id(
            "candidate",
            [
                self.goal.root.value,
                self.goal.graph.value,
                sorted(pins),
                calls,
                metrics,
                sorted(checks_required),
                [[p["entry"], p["input_keys"], p["output_keys"]] for p in proofs],
                [[g["required"], g["actual"], g["data_key"]] for g in goals],
            ],
        )
        if deliveries is not None:
            for output in goals:
                deliveries[_iri(output["data_key"])] = supplies[_iri(output["data_key"])][0]
        return rank, {
            "id": identifier.value,
            "calls": calls,
            "steps": proofs,
            "outputs": goals,
            "graphs": sorted(pins),
            "metrics": metrics,
            "requires_checks": sorted(checks_required),
        }


def _emit(goal, result, chosen, semantic_basis, stage, kind, search):
    # Include the decision in the identity, so different choices can coexist.
    root = _id(kind, [goal.graph.value, goal.root.value, semantic_basis, stage, result])
    graph = Dataset()

    def add(s, p, o):
        graph.add(Quad(s, p, o, root))

    add(root, TYPE, n("Plan" if kind == "plan" else "Proposal"))
    add(root, n("usesGraph"), goal.graph)
    if stage:
        add(root, n("rootGoalGraph"), _iri(stage["root_goal"]))
        if "previous_execution" in stage:
            add(root, n("previousExecution"), _iri(stage["previous_execution"]))
        if "previous_stage_plan" in stage:
            add(root, n("previousStagePlan"), _iri(stage["previous_stage_plan"]))
    if semantic_basis:
        add(root, n("semanticBasis"), _iri(semantic_basis))
    add(root, n("maxCalls"), Literal(result["max_calls"]))
    for gap in result.get("unverified", ()):
        add(root, n("unverified"), _iri(gap))
    if "optimality_status" in result:
        add(root, n("optimalityStatus"), n(result["optimality_status"]))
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
                wire = _id("wire", [choice.value, step["position"], proof])
                add(choice, n("connection"), wire)
                add(wire, n("requires"), _iri(proof["required"]))
                add(wire, n("provides"), _iri(proof["actual"]))
                add(wire, n("dataKey"), _iri(proof["data_key"]))
                for edge in proof["path"]:
                    add(wire, n("usesGraph"), _iri(edge[-1]))
                if "resource" in proof:
                    add(wire, n("resource"), Literal(proof["resource"]))
                    add(wire, n("material"), Literal(proof["material"]))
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
        for index, (key, port) in enumerate(sorted(search.inherited.items(), key=lambda item: item[0].value)):
            binding = _iri(f"{root.value}/input/{index}")
            add(root, n("stageInput"), binding)
            add(binding, n("dataKey"), key)
            concept = search.inherited_concepts[key]
            add(binding, n("actualConcept"), concept)
            _bind_port(add, root, binding, concept, port, search.facts_by_graph)
            mode, identity = _resource(port, concept, {"graph": goal.graph.value})
            if identity is not None:
                add(binding, n("resource"), Literal(mode))
                add(binding, n("material"), Literal(identity[-1]))
        for index, output in enumerate(chosen["outputs"]):
            binding = NamedNode(f"{root.value}/output/{index}")
            add(root, n("resultBinding"), binding)
            add(binding, n("concept"), _iri(output["required"]))
            add(binding, n("dataKey"), _iri(output["data_key"]))
            add(binding, n("actualConcept"), _iri(output["actual"]))
            concept = _iri(output["actual"])
            key = _iri(output["data_key"])
            port = search.deliveries[key]
            if port is not None or key != concept:
                _bind_port(add, root, binding, concept, port, search.facts_by_graph, material=output.get("material"))
            if "resource" in output:
                add(binding, n("resource"), Literal(output["resource"]))
                add(binding, n("material"), Literal(output["material"]))
        add(root, n("selected"), NamedNode(chosen["id"]))
        for graph_iri in chosen["graphs"]:
            add(root, n("usesGraph"), NamedNode(graph_iri))
        for check in chosen["requires_checks"]:
            add(root, n("requiresCheck"), _iri(check))
        steps = chosen["steps"]
        states = [NamedNode(root.value + "/step/" + str(i)) for i in range(len(steps) + 1)]
        entry = states[0]
        for state, step, call, successor in zip(states, steps, chosen["calls"], states[1:]):
            add(state, TYPE, n("Invoke"))
            selected = selected_call.resolve(search.facts_by_graph, call, search.types)
            selected_call.bind_invoke(selected, state, root, add)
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
    result[kind + "_graph"] = root.value
    return graph, result


def _ordered_routes(search):
    """Enumerate bounded sequences with default data keys.

    Concept availability prunes impossible prefixes. Every remaining sequence still
    goes through assess, including calls which contribute solely a required check.
    """
    stack = [iter([((), frozenset(search.available_concepts))])]
    while stack:
        item = next(stack[-1], None)
        if item is None:
            stack.pop()
            continue
        search.spend()
        steps, supplies = item
        if all(search.types.witness(supplies, need) for need in search.goal.needs):
            yield steps

        def successors(steps, supplies):
            if len(steps) >= search.max_calls:
                return
            revisions = {step.root: step for step in steps}
            for c in search.components:
                search.spend()
                if (c.root in revisions and revisions[c.root] != c
                        or any(not search.types.witness(supplies, need) for need in c.needs)):
                    continue
                yield (*steps, c), supplies.union(c.outputs)

        stack.append(successors(steps, supplies))


def _dominates(left, right):
    return left != right and all(x <= y for x, y in zip(left, right, strict=True))


def _frontier(search, *, exhaustive):
    ranked = []
    seen = set()
    try:
        for steps in _ordered_routes(search) if exhaustive else search.routes():
            if len(steps) > search.max_calls or steps in seen:
                continue
            seen.add(steps)
            assessed = search.assess(steps)
            if assessed is None:
                continue
            rank, _ = assessed
            kept = []
            for other in ranked:
                search.spend()
                if _dominates(other[0], rank):
                    break
                if not _dominates(rank, other[0]):
                    kept.append(other)
            else:
                ranked = [*kept, assessed]
    except _BudgetExhausted:
        search.reject("search_budget_exhausted", search_budget=search.budget, explored=search.explored)
        return ranked, False
    if not ranked:
        search.reject("unsatisfied_goal", required=[v.value for v in search.goal.needs])
    return ranked, True


def _evidence(dataset, goal, facts, selected, load_blob):
    from .scope_evidence import entails

    records, dependencies = [], set()
    for requirement in goal.evidence:
        decision = entails(dataset, requirement, selected, load_blob=load_blob)
        record = {"requirement": requirement.value, **decision}
        owners = [f for f in facts if f.values(requirement, n("claim"))]
        if len(owners) == 1:
            (owner,) = owners
            record["requirement_graph"] = owner.graph.value
            for prop, key in (("scope", "scope"), ("component", "component"), ("claim", "claim"),
                              ("componentGraph", "component_graph"), ("implementation", "implementation"),
                              ("implementationGraph", "implementation_graph")):
                terms = owner.values(requirement, n(prop))
                if len(terms) == 1 and isinstance(term := next(iter(terms)), NamedNode):
                    record[key] = term.value
        records.append(record)
        if record["status"] == "pass":
            assessment = _iri(record["assessment_graph"])
            dependencies.add(assessment.value)
            dependencies.add(record["requirement_graph"])
            dependencies.update(q.object.value for q in dataset.quads_for_pattern(assessment, n("usesGraph"), None, assessment))
    return records, dependencies


def _planning(dataset, goal_graph_iri, knowledge_graph_iris, *, candidate, optimality,
              semantic_basis, search_budget, max_calls, semantic_unknown, load_blob, stage, inherited):
    from .graph_workspace import KIND, REGISTRY

    if type(search_budget) is not int or search_budget <= 0:
        raise ValueError("search_budget must be a positive integer")
    if max_calls is not None and (type(max_calls) is not int or max_calls < 1):
        raise ValueError("max_calls must be a positive integer")
    if type(optimality) is not bool:
        raise ValueError("optimality must be boolean")
    if semantic_basis is not None:
        semantic_basis = _iri(semantic_basis).value
    if stage is not None:
        if not isinstance(stage, dict) or set(stage) not in (
            {"root_goal"},
            {"root_goal", "previous_execution"},
            {"root_goal", "previous_execution", "previous_stage_plan"},
        ):
            raise ValueError("stage requires root_goal and optionally previous_execution")
        stage = {k: _iri(v).value for k, v in stage.items()}
    if inherited is not None:
        if not isinstance(inherited, dict) or any(not isinstance(p, (Port, type(None))) for p in inherited.values()):
            raise ValueError("inherited must map data-key IRIs to Port or None")
        if inherited and (stage is None or "previous_execution" not in stage):
            raise ValueError("Inherited data requires a previous_execution")
        normalized = {_iri(k): v for k, v in inherited.items()}
        if len(normalized) != len(inherited):
            raise ValueError("Repeated inherited data key")
        inherited = normalized
    if isinstance(knowledge_graph_iris, (str, bytes, dict)):
        raise ValueError("knowledge_graph_iris must be a collection of graph IRIs")
    goal_facts = Facts(dataset, _iri(goal_graph_iri))
    goal = _Request(goal_facts)
    selected = set(map(_iri, knowledge_graph_iris)) | {goal.graph}
    assessments = {g for g in selected if Quad(g, KIND, Literal("assessment"), REGISTRY) in dataset}
    graphs = [Facts(dataset, g) for g in sorted(selected - assessments - {goal.graph}, key=str)]
    decisions, evidence_pins = _evidence(dataset, goal, [goal_facts, *graphs], selected, load_blob)
    # A semantic unknown removes reasoner-derived facts from the scope. Direct
    # declarations remain usable for exploration, while inferred connections
    # are withheld from final acceptance.
    types = Types([*graphs, goal_facts])
    search = _Search(goal, graphs, types, search_budget, inherited, max_calls, len(candidate or ()))
    search.evidence = decisions
    kind = "proposal" if candidate is None else "plan"
    result = {"goal": goal.root.value, "candidates": [], "selected": None}
    result["max_calls"] = search.max_calls
    if candidate is not None:
        result.update(submitted_calls=candidate, optimality=optimality)
    if stage:
        result.update(stage)
    chosen = None
    if any(d["status"] != "pass" for d in decisions):
        for d in decisions:
            if d["status"] != "pass":
                search.reject("evidence_not_entailed", requirement=d["requirement"], limits=d["limits"])
    gaps = [d["requirement"] for d in decisions if d["status"] != "pass"]
    if semantic_unknown:
        gaps.append(semantic_basis or goal.graph.value)
    if gaps:
        result["unverified"] = sorted(gaps)
    exceeds_limit = candidate is not None and len(candidate) > search.max_calls
    if exceeds_limit:
        search.reject("route_length_exceeded", maximum=search.max_calls)
    if search.invalid_inheritance or exceeds_limit:
        result["status"] = "blocked"
    elif candidate is None:
        ranked, complete = _frontier(search, exhaustive=bool(goal.minimize or goal.maximize or max_calls is not None))
        result["candidates"] = sorted((c for _, c in ranked), key=lambda c: c["id"])
        result["status"] = "unknown" if not complete else "proposed" if ranked else "blocked"
    else:
        assessed = search.supplied(candidate)
        result["status"] = "blocked"
        if assessed is not None:
            rank, chosen = assessed
            result["feasibility"] = "feasible"
            if optimality:
                ranked, complete = _frontier(search, exhaustive=True)
                result["frontier"] = sorted(c["id"] for _, c in ranked)
                if search.incomplete_comparison:
                    search.reject("incomplete_data_key_search")
                dominating = [c["id"] for other, c in ranked
                              if rank is not None and not gaps and _dominates(other, rank)]
                if dominating:
                    search.reject("dominated_candidate", candidate=chosen["id"],
                                  dominating=sorted(dominating))
                    result["optimality_status"] = "dominated"
                elif (rank is None or gaps or not complete or search.incomplete_comparison
                      or any(d["reason"] in {"missing_or_ambiguous_metric", "unknown_aggregation",
                                             "invalid_metric", "ambiguous_input"}
                             for d in search.near.values())):
                    result["optimality_status"] = "unknown"
                else:
                    result["optimality_status"] = "non_dominated"
            if chosen is not None:
                result.update(status="ready", selected=chosen["id"], candidates=[chosen])
    if gaps and result["status"] == "blocked" and not (search.invalid_inheritance or exceeds_limit):
        result["status"] = "unknown"
    if decisions:
        result["evidence_decisions"] = decisions
        result["evidence_graphs"] = sorted({d["assessment_graph"] for d in decisions if d["status"] == "pass"})
    for item in result["candidates"]:
        item["graphs"] = sorted(set(item["graphs"]) | evidence_pins)
    if any(d["reason"] == "search_budget_exhausted" for d in search.near.values()):
        result.update(search_budget=search_budget, explored=search.explored)
    result["near_matches"] = [search.near[key] for key in sorted(search.near)]
    graph, result = _emit(goal, result, chosen, semantic_basis, stage, kind, search)
    if _iri(result[kind + "_graph"]) in selected:
        raise ValueError(f"{kind} graph collides with a supplied graph")
    return graph, result


def propose(dataset: Store, goal_graph_iri, knowledge_graph_iris, *, semantic_basis=None,
            search_budget=DEFAULT_SEARCH_BUDGET, max_calls=None, semantic_unknown=False, load_blob=None, stage=None, inherited=None):
    """Return a non-executable proposal and ordered candidate calls."""
    return _planning(dataset, goal_graph_iri, knowledge_graph_iris, candidate=None, optimality=False,
                     semantic_basis=semantic_basis, search_budget=search_budget, max_calls=max_calls, semantic_unknown=semantic_unknown,
                     load_blob=load_blob, stage=stage, inherited=inherited)


def check_plan(dataset: Store, goal_graph_iri, knowledge_graph_iris, *, candidate, optimality=False,
               semantic_basis=None, search_budget=DEFAULT_SEARCH_BUDGET, max_calls=None, semantic_unknown=False, load_blob=None,
               stage=None, inherited=None):
    """Validate the supplied sequence. Only a ready result has an executable entry."""
    if not isinstance(candidate, list):
        raise ValueError("candidate must be an explicit ordered array of calls")
    calls = [selected_call.call_spec(c) for c in candidate]
    return _planning(dataset, goal_graph_iri, knowledge_graph_iris, candidate=calls, optimality=optimality,
                     semantic_basis=semantic_basis, search_budget=search_budget, max_calls=max_calls, semantic_unknown=semantic_unknown,
                     load_blob=load_blob, stage=stage, inherited=inherited)
