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

from .goal import check_objectives
from .knowledge import (
    Facts,
    Port,
    Types,
    bound_output,
    component_membership,
    match_port,
    n,
    position as port_position,
    read_port,
)
from . import context, inquiry, mappings, requirements, resources, selected_call, usage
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
    facets = port.facets[""] if port else {}
    return facets.get("resource", Literal("exclusive" if "resourceState" in facets else "information")).value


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
        for schema in source.values(port.node, n("schema")):
            add(node, n("schema"), schema)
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
        self.questions = inquiry.answers(facts, self.root)
        self.requested_questions = len(self.questions)
        self.activities = inquiry.activities(facts, self.root)
        self.adopt = set(iris("adopt"))
        if not (self.needs or self.questions or self.activities):
            raise ValueError("Goal needs a delivery, question or activity")
        self.available = iris("available")
        self.scopes = iris("scope")
        self.types = iris("componentType")
        self.checks = iris("requiresCheck")
        self.evidence = iris("requiresEvidence")
        self.dependencies = iris("usesGraph")
        policies = facts.values(self.root, n("selection"))
        if not policies <= {Literal("pareto")}:
            raise ValueError("Expected pareto selection with explicit metrics")
        simulations = facts.values(self.root, n("simulation"))
        if len(simulations) > 1 or not simulations <= {Literal(True), Literal(False)}:
            raise ValueError("Expected a boolean simulation declaration")
        self.simulation = Literal(True) in simulations
        self.selection = next(iter(policies)).value if policies else None
        controls = {
            "simulation", "acceptance", "revises", "inputValues", "assumptions",
            "decide", "activities", "adopt", "inherit", "adoptionBasis", "study",
            "selection",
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
        check_objectives(self.selection, self.minimize, self.maximize)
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
        self.prior_scores = {}
        self.cumulative = set()

    def constrain_stage(self, dataset, stage):
        if not stage:
            return
        graph = _iri(stage["root_goal"])
        if graph != self.graph:
            root = _Request(Facts(dataset, graph))
            self.guarantees = sorted(set(self.guarantees + root.guarantees), key=str)
            self.scopes = tuple(sorted(set(self.scopes + root.scopes), key=str))
            self.simulation |= root.simulation
            # Only an upper bound on an additive total constrains every prefix.
            # A minimum on the final result is not a minimum on each stage.
            self.bounds.extend((metric, {"max": b["max"]}) for metric, b in root.bounds if "max" in b)
        else:
            root = self
        self.cumulative = {m for m, _ in root.bounds} | set(root.minimize + root.maximize)
        if previous := stage.get("previous_stage_plan"):
            plan = _iri(previous)
            for row in dataset.quads_for_pattern(plan, n("selectedRoute"), None, plan):
                self.prior_scores = json.loads(row.object.value)["metrics"]


@dataclass
class _Call:
    component: _Component
    resolved: bool = False


class _BudgetExhausted(Exception):
    pass


class _Alternatives(Exception):
    """A search branch can be narrowed by an explicit port binding."""


def _allowed(port, origin):
    if port is None:
        return True
    rules = port.rules
    if (rules.get("requireActivity") == Literal(True) or "derivedFromActivity" in rules) and "position" not in origin:
        return False
    return all(prop not in rules or rules[prop].value == origin.get(key)
               for prop, key in (("requiredComponent", "component"), ("requiredGraph", "graph")))


def _relationships(bindings):
    for node, (port, source, witness) in bindings.items():
        for key in ("sameSourceAs", "differentFromPort"):
            other = port.rules.get(key)
            if other is None:
                continue
            if other not in bindings or other == node:
                return {"port": port.name, "relation": key, "other": other.value}
            _, peer, origin = bindings[other]
            if key == "sameSourceAs":
                def producer(record):
                    if "execution" in record:
                        return (record["execution"], record.get("source_event", record["key"]))
                    if "position" in record:
                        return (record["graph"], record["position"])
                    return (record["graph"], record["data_key"])
                if producer(witness) == producer(origin):
                    continue
            else:
                def subject(p):
                    f = p.facets[""] if p else {}
                    return f.get("subjectInstance", f.get("subjectResource"))
                if subject(source) and subject(peer) and subject(source) != subject(peer):
                    continue
            return {"port": port.name, "relation": key, "other": other.value}


class _Search:
    def __init__(self, request, graphs, types, budget, inherited, max_calls, submitted_length, dataset, history):
        self.dataset = dataset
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
        self.history = history or {}
        self.values = {k:v['value'] for k,v in context.read_json(request.facts,'inputValues',{}).items() if not v['parameter']}
        self.values.update({k:v['value'] for k,v in self.history.items() if 'value' in v})
        self.providers = {}
        self.hits = 0
        self.applications = {}
        self.bound_outputs = {}
        self.deliveries = {}
        self.invalid_inheritance = False
        self.initial_supplies = {
            key: (port, {"graph": request.graph.value, "concept": concept.value, "key": key.value})
            for key, (concept, port) in available_ports.items()
        }
        self.conversions = defaultdict(list)
        for facts in self.facts_by_graph.values():
            for signature, rule in mappings.conversions(facts):
                self.conversions[signature].append(rule)
        self.positions = {}
        self.inherited_concepts = {}
        self.contributions = defaultdict(set)
        self.inherited_type_graphs = set()
        bindings = {}
        for key, port in sorted(self.inherited.items()):
            source = self.facts_by_graph.get(port.graph) if port else None
            if port and source is None:
                raise ValueError(f"Missing inherited port graph {port.graph}")
            record = self.history.get(key.value, {})
            concept = read_port(source, port.node)[0] if port else _iri(record.get('actual_concept', key))
            self.inherited_concepts[key] = concept
            requested, declared = available_ports.get(key, (key, None))
            mismatch = match_port(port, declared, bindings)
            if key in self.initial_supplies:
                path = self.types.path(concept, requested)
                if path is None:
                    mismatch = f"{concept} does not satisfy {requested}"
                else:
                    self.inherited_type_graphs.update(edge[3] for edge in path)
            if mismatch:
                self.reject("inherited_port_mismatch", required=key.value, detail=mismatch)
                self.invalid_inheritance = True
            self.initial_supplies[key] = (port, {
                "graph": port.graph.value if port else request.graph.value,
                "concept": concept.value, "key": key.value,
                **{k: record[k] for k in ('execution', 'key', 'source_event', 'component', 'graph', 'automatic')
                   if k in record},
            })
        for key, (_, declared) in available_ports.items():
            if declared and "fromExecution" in declared.rules:
                if key not in self.inherited:
                    raise ValueError(f"No such earlier delivery for {key}")
                run = declared.rules["fromExecution"]
                origin = self.initial_supplies[key][1]
                origin.update(execution=run.value, key=declared.rules["fromKey"].value)
                if 'source_event' in origin:
                    continue
                # Two keys in the same run need not have the same producer.
                for link in dataset.quads_for_pattern(run, n("executesPlan"), None, run):
                    for binding in dataset.quads_for_pattern(link.object, n("resultBinding"), None, link.object):
                        if Quad(binding.object, n("dataKey"), declared.rules["fromKey"], link.object) in dataset:
                            for q in dataset.quads_for_pattern(binding.object, n("producer"), None, link.object):
                                origin["source_event"] = q.object.value
        # Caches must not capture the search object: it owns a live workspace lock.
        by_graph = self.facts_by_graph
        self.resolved = lru_cache(maxsize=None)(lambda c: selected_call.resolve(by_graph, c.call(), types))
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
        self.max_calls = max_calls or max(1, len(self.components), submitted_length, len(self.required_ports),
                                          len(request.activities) + len(request.questions))
        self.methods = {c: inquiry.assertions(c.facts, c.root) for c in self.components
                        if c.facts.graph in request.adopt and c.requirements('requiresCheck')}
        self.conflicts = context.conflicts(dataset, request.facts)

    def obligations(self):
        """A question or an activity selects a call, whose inputs use the normal search."""
        for activity in self.goal.activities:
            options = [(c, activity.get('arguments', {})) for c in self.components
                       if inquiry.describes(activity, c.ref())]
            if not options:
                self.reject('missing_activity', activity=activity)
            yield options

    def obligations_for(self, requirements, needs):
        # Activities are first, one occurrence per requirement. A question may
        # use such a call or a compatible call required by another question.
        pending = [((), requirements)]
        while pending:
            self.spend()
            selected, remaining = pending.pop()
            if not remaining:
                work = []
                for c, _ in selected:
                    work.extend((concept, port, (c,), (c.facts.graph.value, c.root.value, name))
                                for name, (concept, port) in self.ports(c, 'input').items())
                    work.append(_Call(c))
                yield (), (*work, *needs)
                continue
            for c, bindings in remaining[0]:
                fresh = len(requirements) - len(remaining) < len(self.goal.activities)
                for index, (other, prior) in enumerate(selected):
                    if not fresh and other == c and all(prior.get(k, v) == v for k, v in bindings.items()):
                        chosen = (*selected[:index], (c, prior | bindings), *selected[index+1:])
                        break
                else:
                    chosen = (*selected, (c, bindings))
                if len(chosen) <= self.max_calls:
                    pending.append((chosen, remaining[1:]))

    def describe_missing(self):
        """A missing left input should not hide an independent right-hand contribution."""
        pending = [(concept, port, (), (key.value,))
                   for key, (concept, port) in self.required_ports.items()]
        while pending:
            need, target, active, path = pending.pop()
            if path not in self.positions:
                for _ in self.producers(need, target, (), active, (), path):
                    pass
            record = self.positions[path]
            for provider in record["providers"]:
                for c in self.components:
                    if c.ref() != provider or c in active:
                        continue
                    self.spend()
                    for name, (concept, port) in self.ports(c, "input").items():
                        pending.append((concept, port, (*active, c), (*path, c.facts.graph.value, c.root.value, name)))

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

    def partials(self):
        """Only report matches actually encountered, never manufacture a runnable prefix."""
        results = []
        for component, needs in self.contributions.items():
            ref = component.ref()
            gaps = [reason for reason in self.near.values()
                    if all(reason.get(k) == v for k, v in ref.items())]
            results.append({
                **ref, "matched_outputs": sorted(needs),
                "requires": [v.value for v in component.needs],
                "gaps": sorted(gaps, key=lambda d: json.dumps(d, sort_keys=True)),
            })
        return sorted(results, key=lambda row: json.dumps(row, sort_keys=True))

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
        needs = tuple((concept, port, (), (key.value,))
                      for key, (concept, port) in self.required_ports.items())
        obligations = tuple(self.obligations())
        stack = [(item for choices in self.requirements.choices(self)
                  for item in (self.obligations_for((*obligations, *choices), needs)
                               if choices or obligations else [((), needs)]))]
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
                if len(built) == self.max_calls:
                    continue
                current.resolved = True
                stack.append(iter([((*built, c), rest)]))
            else:
                need, target, active, path = current
                stack.append(self.producers(need, target, built, active, rest, path))

    def providers_for(self, need):
        # Cache semantic reachability only. Object bindings, effects and occurrence
        # constraints are checked separately for each use of the same provider.
        if need in self.providers:
            self.hits += 1
        offers, remaining = self.providers.setdefault(need,([],iter(self.components)))
        cursor = 0
        while True:
            if cursor < len(offers):
                self.spend()
                cursor += 1
                yield offers[cursor-1]
                continue
            c = next(remaining,None)
            if c is None:
                return
            self.spend()
            if match := self.types.witness(c.outputs, need):
                offers.append((c, match))
                cursor += 1
                yield c, match
            elif broader := next((o for o in c.outputs if self.types.path(need,o) is not None),None):
                self.reject('output_too_broad',**c.ref(),required=need.value,provided=broader.value)

    def applicable(self, key, source, target, origin, trial):
        if not _allowed(target, origin):
            return None, 'The requested activity or source is not established', []
        adapted, rule = mappings.adapt(source,target,self.conversions)
        if 'position' not in origin and key.value in self.values and target:
            cache_key = key, target.graph, target.node
            if cache_key not in self.applications:
                from .material_values import point_port
                value = self.values[key.value]
                try:
                    if rule:
                        value = mappings.apply({'input':value},rule)['output']
                    if adapted:
                        adapted = point_port(adapted,target,value)
                    else:
                        point_port(target,target,value)
                    checked = adapted, None, []
                except ValueError as error:
                    mismatch = match_port(adapted,target,dict(trial))
                    checked = None, ' | '.join(filter(None,(mismatch,str(error)))),getattr(error,'issues',[])
                self.applications[cache_key] = checked
            adapted, reason, issues = self.applications[cache_key]
            if reason:
                return rule, reason, issues
        return rule,match_port(adapted,target,trial),[]

    def producers(self, need, target, built, active, rest, path):
        feasible = False
        final = not active
        record = self.positions.setdefault(path, {"path": list(path), "concept": need.value,
                                                  "supplies": [], "providers": []})
        if target:
            record["port"] = usage.describe(target)
        if not final or not (
            self.goal.guarantees or self.goal.types or self.goal.scopes or self.goal.checks
        ):
            for key, (source, origin) in self.initial_supplies.items():
                actual = _iri(origin.get("concept", key))
                if self.types.witness([actual], need):
                    _, reason, issues = self.applicable(key,source,target,origin,{})
                    if reason:
                        conflict = {'position':key.value,'detail':reason,'issues':issues}
                        if conflict not in record.setdefault('conflicts',[]):
                            record['conflicts'].append(conflict)
                            self.reject('interface_mismatch',required=need.value,path=list(path),**conflict)
                    else:
                        if key.value not in record["supplies"]:
                            record["supplies"].append(key.value)
                        feasible = True
            if feasible:
                yield built, rest
                if target and target.rules.get("preferGiven") == Literal(True) and any(
                    self.initial_supplies[_iri(k)][1]["graph"] == self.goal.graph.value
                    and "execution" not in self.initial_supplies[_iri(k)][1]
                    for k in record["supplies"]
                ):
                    return
                if (not self.goal.selection and not self.goal.checks and not self.goal.evidence
                        and any(self.initial_supplies[_iri(k)][1].get('automatic') for k in record['supplies'])
                        and not (target and {'sameSourceAs', 'differentFromPort'} & target.rules.keys())):
                    return
        reusable = set()
        for c in built:
            if self.types.witness(c.outputs, need) and not self.checks(c, final)[0]:
                for concept, port in self.ports(c, "output").values():
                    if (self.types.witness([concept], need) and _allowed(target, {**c.ref(), "position": 0})
                            and _resource_mode(port) == "information"
                            and not (port and "subjectVariable" in port.facets[""])
                            and not (target and (target.rules.get("requireActivity") == Literal(True)
                                                 or "differentFromPort" in target.rules))):
                        reusable.add(c)
                if not feasible:
                    feasible = True
                    yield built, rest
        for c,match in self.providers_for(need):
            if len(built) + len(active) >= self.max_calls:
                break
            ref = {**c.ref(), "required": need.value, "match": match}
            self.contributions[c].add(need.value)
            if c.ref() not in record["providers"]:
                record["providers"].append(c.ref())
            if c in reusable or not _allowed(target, {**c.ref(), "position": 0}):
                continue
            reasons, _ = self.checks(c, final)
            if reasons:
                for code, detail in reasons:
                    self.reject(code, **ref, **detail, path=list(path))
                if c.entries:
                    continue
            if c in active:
                self.reject("cycle", **ref, via=[p.ref() for p in active])
                continue
            call = _Call(c)
            ancestors = (*active, c)
            inputs = tuple((concept, port, ancestors, (*path, c.facts.graph.value, c.root.value, name))
                           for name, (concept, port) in self.ports(c, "input").items())
            yield built, (*inputs, call, *rest)
            if call.resolved:
                feasible = True
            else:
                self.reject("unresolved_inputs", **ref, inputs=[v.value for v in c.needs])
        if not feasible and active:
            self.reject("missing_input", **active[-1].ref(), required=need.value, path=list(path))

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
            key = port_position(port, concept)
            if concept not in concepts or key in ports:
                raise ValueError(f"Unbound or ambiguous {prop} for {concept}")
            ports[key] = (concept, port)
        declared = {concept for concept, _ in ports.values()}
        for concept in concepts:
            if concept not in declared:
                if concept in ports:
                    raise ValueError(f"Duplicate {prop} position {concept}")
                ports[concept] = (concept, None)
        return dict(sorted(ports.items(), key=lambda row: row[0].value))

    @staticmethod
    def ports(c, direction):
        ports = {}
        declared = set()
        concepts = c.needs if direction == "input" else c.outputs
        for node in c.values(n(direction + "Port")):
            concept, port = read_port(c.facts, node)
            if concept not in concepts or port.name in ports:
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
             required_key=None, preferred_key=None, revision=None, branch=None, relations=None):
        matches = []
        mismatches = []
        conflicts = []
        for data_key, (port, origin) in supplies.items():
            concept = _iri(origin.get("concept", data_key))
            witness = self.types.witness([concept], need)
            if witness is None:
                continue
            trial = dict(bindings)
            rule, reason, issues = self.applicable(data_key, port, target, origin, trial)
            if reason:
                mismatches.append({"source": origin, "detail": reason, "issues": issues})
                continue
            mode, resource = resources.identity(port, concept, origin, target)
            if resource and (resource in consumed or resource[0] in in_use):
                conflicts.append(
                    {
                        "reason": "resource_consumed" if resource in consumed else "resource_alias",
                        "mode": mode,
                        "material": resource[0],
                        "supply": concept.value,
                        "first_use": consumed.get(resource) or in_use[resource[0]],
                    }
                )
                continue
            witness.update(origin)
            witness["data_key"] = data_key.value
            if rule:
                witness["mapping"] = rule
            if port:
                witness["source_port"] = port.witness()
            if target:
                witness["target_port"] = target.witness()
            matches.append((witness, trial, mode, resource))
        if target and target.rules.get("preferGiven") == Literal(True):
            given = [m for m in matches if m[0]["graph"] == self.goal.graph.value
                     and "execution" not in m[0] and "position" not in m[0]]
            if given:
                matches = given
        if required_key is not None:
            matches = [m for m in matches if m[0]["data_key"] == required_key]
        preferred = [m for m in matches if m[0]["data_key"] == preferred_key
                     and m[0]["actual"] == need.value]
        if preferred:
            matches = preferred
        if len(matches) == 1:
            witness, resolved, mode, resource = matches[0]
            bindings.update(resolved)
            if resource is not None:
                witness["resource"] = mode
                witness["material"], witness["resource_state"] = resource
                in_use[resource[0]] = {
                    "consumer": consumer,
                    "required": need.value,
                    "port": target.name if target else need.value,
                }
                if mode == "consumable":
                    consumed[resource] = in_use[resource[0]]
            if target and relations is not None:
                relations[target.node] = (target, supplies[_iri(witness["data_key"])][0], witness)
            return witness
        if matches and branch is not None:
            raise _Alternatives(branch, [m[0]["data_key"] for m in matches])
        if conflicts and not matches:
            for conflict in conflicts:
                self.reject(**conflict, consumer=consumer, required=need.value, **(revision or {}))
            return None
        self.reject(
            "ambiguous_input" if matches else "interface_mismatch",
            required=need.value,
            consumer=consumer,
            alternatives=[m[0]["data_key"] for m in matches],
            mismatches=mismatches,
            **(revision or {}),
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
        metrics = set(self.goal.minimize + self.goal.maximize) | bounded | self.goal.cumulative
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
            if metric in self.goal.cumulative and metric.value in self.goal.prior_scores:
                values.append(Decimal(self.goal.prior_scores[metric.value]))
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

    def assess(self, steps, *, calls=None, deliveries=None, allow_unscored=False, searching=False):
        pins = {self.goal.graph.value}
        proofs = []
        supplies = self.initial_supplies.copy()
        checks_required = {check.value for check in self.goal.checks}
        dependencies = set(self.goal.dependencies)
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
            outputs = {}
            for name, (concept, port) in local_outputs.items():
                key = output_keys.get(name, concept.value)
                if name not in output_keys and (key in outputs.values() or (
                    concept in supplies and _resource_mode(port) == "information"
                )):
                    key = _id("value", [self.goal.graph.value, position, c.ref(), name]).value
                outputs[name] = key
            if len(set(outputs.values())) != len(outputs):
                self.reject("duplicate_output_binding", **c.ref())
                return None
            bindings = {}
            in_use = {}
            inputs = {}
            relations = {}
            transforms = []
            step_resources = {"input": {}, "output": {}}
            for name, (need, port) in local_inputs.items():
                match = self.wire(
                    need,
                    port,
                    supplies,
                    bindings,
                    consumed,
                    in_use,
                    consumer=c.root.value,
                    revision=c.ref(),
                    required_key=input_keys.get(name),
                    branch=(position, name) if searching else None,
                    relations=relations,
                )
                if match is None:
                    return None
                inputs[name] = match
                if "material" in match:
                    step_resources["input"][name] = {k: match[k] for k in ("resource", "material", "resource_state")}
                if rule := match.get("mapping"):
                    if "graph" in rule:
                        pins.add(rule["graph"])
                    dest = _id("mapped", [position, name, match]).value
                    transforms.append((match["data_key"], dest, rule))
                    match["mapped_key"] = dest
            if conflict := _relationships(relations):
                self.reject("relation_mismatch", **c.ref(), **conflict)
                return None
            projections = []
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
                    "input_keys": {name: match.get("mapped_key", match["data_key"]) for name, match in inputs.items()},
                    "output_keys": outputs,
                    "resources": step_resources,
                    "transforms": transforms,
                    "projections": projections,
                }
            )
            issued = set()
            for name, (concept, port) in local_outputs.items():
                output = bound_output(port, bindings)
                if deliveries is not None:
                    self.bound_outputs[outputs[name]] = concept, output
                origin = {**c.ref(), "position": position, "concept": concept.value, "output": name}
                mode, identity = resources.identity(output, concept, origin)
                if output and "projectFrom" in output.rules:
                    primary = [key for key, (_, p) in local_outputs.items()
                               if p and p.node == output.rules["projectFrom"] and "projectFrom" not in p.rules]
                    if len(primary) != 1 or identity or _resource_mode(local_outputs[primary[0]][1]) != "information":
                        self.reject("invalid_projection", **c.ref(), port=name)
                        return None
                    projections.append((outputs[primary[0]], outputs[name], {"pointer": output.rules["pointer"].value}))
                if identity is not None:
                    step_resources["output"][name] = dict(resource=mode, material=identity[0], resource_state=identity[1])
                    if identity in issued or identity in consumed:
                        self.reject(
                            "resource_consumed" if identity in consumed else "resource_alias",
                            **c.ref(),
                            material=identity[0],
                            provided=concept.value,
                        )
                        return None
                    issued.add(identity)
                key = _iri(outputs[name])
                if key in supplies and _resource_mode(output) == "information":
                    self.reject("duplicate_output_binding", **c.ref(), key=key.value)
                    return None
                supplies[key] = (output, origin)
        # Evidence about a revision outside this route cannot qualify its replacement.
        participants = {c.root.value for c in steps}
        participants.update(m["component"] for step in proofs for m in step["coverage"])
        for record in self.evidence:
            # A zero-call handoff checks a prerequisite, not a replacement implementation.
            if participants and record["status"] == "pass" and record.get("component") not in participants:
                self.reject("evidence_target_absent", requirement=record["requirement"])
                return None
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
        relations = {}
        for required_key, (need, target) in self.required_ports.items():
            match = self.wire(
                need,
                target,
                supplies,
                goal_bindings,
                consumed,
                delivered,
                consumer=self.goal.root.value,
                preferred_key=required_key.value,
                relations=relations,
            )
            if not match:
                return None
            match["goal_key"] = required_key.value
            if rule := match.get("mapping"):
                if "graph" in rule:
                    pins.add(rule["graph"])
                match["mapped_key"] = _id("goal-value", [required_key.value, match]).value
            producer = match.get("component") if 'position' in match else None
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
        if conflict := _relationships(relations):
            self.reject("relation_mismatch", **conflict)
            return None
        obligations = None
        targets = {key.value: port for key, (_, port) in self.required_ports.items()}
        if self.goal.questions or self.goal.activities or any(p and "derivedFromActivity" in p.rules for p in targets.values()):
            try:
                obligations = self.requirements.compile(self, proofs, [self.methods.get(c, ()) for c in steps])
                if derivations := list(requirements.derivations(obligations, proofs, targets, goals)):
                    obligations["derivations"] = derivations
                for entry in obligations['decisions']:
                    entry['contracts'] = {}
                    for arg, key in entry['question']['arguments'].items():
                        if _iri(key) not in supplies:
                            raise ValueError('unbound_decision_argument')
                        port, origin = supplies[_iri(key)]
                        entry['contracts'][arg] = context.semantic_contract(origin['concept'], port)
                        if port is not None:
                            pins.add(port.graph.value)
            except ValueError as exc:
                self.reject(str(exc))
                return None
        from .extraction import check as check_study
        if issue := check_study(self.goal.facts, proofs, goals, obligations, self.facts_by_graph):
            self.reject(**issue)
            return None
        if searching and not self.goal.checks:
            # Keep only calls whose results are used. An explicit check or effect
            # can be the purpose of a step even when its value is not consumed.
            used = {g["position"] for g in goals if "position" in g}
            if obligations:
                used.update(a['position'] for a in obligations['activities'])
                used.update(s['position'] for d in obligations['decisions'] for s in d['sources']
                            if 'position' in s)
            for proof, c in reversed(list(zip(proofs, steps, strict=True))):
                if proof["position"] not in used and not self.resolved(c).effects - {Literal('pure'), Literal('read')}:
                    return None
                used.update(item["position"] for item in proof["inputs"] if "position" in item)
        if conflict := resources.check(self.dataset, proofs, self.goal.simulation, deliveries=goals):
            reason, detail = conflict["reason"], {k: v for k, v in conflict.items() if k != "reason"}
            self.reject(reason, **detail)
            return None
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
            )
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
                source = supplies[_iri(output["data_key"])][0]
                target = self.required_ports[_iri(output["goal_key"])][1]
                deliveries[_iri(output["data_key"])] = target if output.get("mapping") else source
        return rank, {
            "id": identifier.value,
            "calls": calls,
            "steps": proofs,
            "outputs": goals,
            "graphs": sorted(pins),
            "metrics": metrics,
            "requires_checks": sorted(checks_required),
            **({'inquiry': obligations} if obligations else {}),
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
    for study in goal.facts.values(goal.root, n('study')):
        add(root, n('study'), study)
    if "coverage" in result:
        add(root, n("coverageRecord"), Literal(json.dumps(result["coverage"], sort_keys=True)))
    if goal.simulation:
        add(root, n("simulation"), Literal(True))
    for info in result.get("positions", ()):
        add(root, n("positionRecord"), Literal(json.dumps(info, sort_keys=True)))
    add(root, n("status"), n(result["status"]))
    if "selection" in result:
        add(root, n("selection"), Literal(goal.selection))
        add(root, n("selectionReason"), Literal(result["selection"]["reason"]))
        if result["selected"]:
            add(root, n("selected"), _iri(result["selected"]))
    for part in result.get("partial_candidates", ()):
        record = _id("contribution", [root.value, part])
        add(root, n("partialCandidate"), record)
        add(record, n("component"), _iri(part["component"]))
        add(record, n("componentGraph"), _iri(part["graph"]))
        if "implementation" in part:
            add(record, n("implementation"), _iri(part["implementation"]))
            add(record, n("implementationGraph"), _iri(part["implementation_graph"]))
        for concept in part["matched_outputs"]:
            add(record, n("provides"), _iri(concept))
        for concept in part["requires"]:
            add(record, n("requires"), _iri(concept))
        for gap in part["gaps"]:
            add(record, n("nearMatch"), _id("rejection", [root.value, gap]))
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
        add(root, n("selectedRoute"), Literal(json.dumps(chosen, sort_keys=True)))
        if 'inquiry' in chosen:
            add(root, n('decisionPlan'), Literal(json.dumps(chosen['inquiry'], sort_keys=True)))
        used = {m['data_key'] for m in chain(chosen['outputs'], *(step['inputs'] for step in chosen['steps']))}
        for item in chosen.get('inquiry', {}).get('decisions', ()):
            for source in item['sources']:
                if 'execution' in source:
                    binding = _id('proof-source', [root.value, source])
                    add(root, n('proofSource'), binding)
                    add(binding, n('fromExecution'), _iri(source['execution']))
                    for pin in source.get('dependency_graphs', ()):
                        add(binding, n('usesGraph'), _iri(pin))
                    used.update(item['question']['arguments'].values())
        for index, (key, port) in enumerate(sorted(search.inherited.items(), key=lambda item: item[0].value)):
            if key.value not in used and search.history.get(key.value, {}).get('automatic'):
                continue
            binding = _iri(f"{root.value}/input/{index}")
            add(root, n("stageInput"), binding)
            add(binding, n("dataKey"), key)
            concept = search.inherited_concepts[key]
            add(binding, n("actualConcept"), concept)
            _bind_port(add, root, binding, concept, port, search.facts_by_graph)
            source = search.initial_supplies[key][1]
            if "execution" in source:
                add(binding, n("fromExecution"), _iri(source['execution']))
                add(binding, n("fromKey"), _iri(source['key']))
                for pin in search.history.get(key.value, {}).get('dependency_graphs', ()):
                    add(binding, n('usesGraph'), _iri(pin))
                if 'source_event' in source:
                    add(binding, n('invocation'), _iri(source['source_event']))
            mode, identity = resources.identity(port, concept, {"graph": goal.graph.value})
            if identity is not None:
                add(binding, n("resource"), Literal(mode))
                add(binding, n("material"), Literal(identity[0]))
                add(binding, n("resourceState"), _iri(identity[1]))
        for index, output in enumerate(chosen["outputs"]):
            binding = NamedNode(f"{root.value}/output/{index}")
            add(root, n("resultBinding"), binding)
            add(binding, n("concept"), _iri(output["required"]))
            add(binding, n("portName"), Literal(output["goal_key"]))
            if "position" in output:
                add(binding, n("producer"), Literal(output["position"]))
            add(binding, n("dataKey"), _iri(output.get("mapped_key", output["data_key"])))
            concept = _iri(output["required"] if "mapping" in output else output["actual"])
            add(binding, n("actualConcept"), concept)
            key = _iri(output["data_key"])
            port = search.deliveries[key]
            if port is not None or key != concept:
                _bind_port(add, root, binding, concept, port, search.facts_by_graph, material=output.get("material"))
            if "resource" in output:
                add(binding, n("resource"), Literal(output["resource"]))
                add(binding, n("material"), Literal(output["material"]))
                add(binding, n("resourceState"), _iri(output["resource_state"]))
        add(root, n("selected"), NamedNode(chosen["id"]))
        for graph_iri in chosen["graphs"]:
            add(root, n("usesGraph"), NamedNode(graph_iri))
        for check in chosen["requires_checks"]:
            add(root, n("requiresCheck"), _iri(check))
        steps = chosen["steps"]
        operations = []
        for step, call in zip(steps, chosen["calls"], strict=True):
            operations.extend(step["transforms"])
            operations.append((step, call))
            operations.extend(step["projections"])
        operations.extend((o["data_key"], o["mapped_key"], o["mapping"])
                          for o in chosen["outputs"] if "mapping" in o)
        states = [NamedNode(root.value + "/step/" + str(i)) for i in range(len(operations) + 1)]
        entry = states[0]
        for state, op, successor in zip(states, operations, states[1:]):
            if len(op) == 3:
                mappings.emit(add, state, successor, *op)
                if op[1] in search.bound_outputs:
                    concept, port = search.bound_outputs[op[1]]
                    add(state, n('concept'), concept)
                    _bind_port(add, root, state, concept, port, search.facts_by_graph)
                continue
            step, call = op
            add(state, TYPE, n("Invoke"))
            add(state, n('stepPosition'), Literal(step['position']))
            selected = selected_call.resolve(search.facts_by_graph, call, search.types)
            selected_call.bind_invoke(selected, state, root, add)
            add(state, n("next"), successor)
            for direction in ("input", "output"):
                for i, (local, key) in enumerate(step[direction + "_keys"].items()):
                    if direction == "output" and any(p[1] == key for p in step["projections"]):
                        continue
                    port = NamedNode(f"{state.value}/{direction}/{i}")
                    add(state, n(direction), port)
                    add(port, n("portName"), Literal(local))
                    add(port, n("dataKey"), Literal(key))
                    if direction == 'output':
                        concept, bound = search.bound_outputs[key]
                        add(port, n('concept'), concept)
                        if bound:
                            _bind_port(add, root, port, concept, bound, search.facts_by_graph)
                    if use := step["resources"][direction].get(local):
                        add(port, n("resource"), Literal(use["resource"]))
                        add(port, n("material"), _iri(use["material"]))
                        add(port, n("resourceState"), _iri(use["resource_state"]))
        add(states[-1], TYPE, n("Final"))
        add(root, n("entry"), entry)
        result["entry"] = entry.value
    result[kind + "_graph"] = root.value
    return graph, result


def _bound_routes(search):
    seen = set()
    for steps in search.routes():
        if steps in seen:
            continue
        seen.add(steps)
        pending = [[c.call() for c in steps]]
        while pending:
            calls = pending.pop()
            try:
                assessed = search.assess(steps, calls=calls, searching=True)
            except _Alternatives as choices:
                (index, name), keys = choices.args
                for key in reversed(sorted(keys)):
                    search.spend()
                    branch = calls.copy()
                    branch[index] = {**calls[index], "inputs": {**calls[index].get("inputs", {}), name: key}}
                    pending.append(branch)
            else:
                if assessed is not None:
                    yield assessed


def _dominates(left, right):
    return left != right and all(x <= y for x, y in zip(left, right, strict=True))


def _uncertain(search):
    return any(
        d["reason"] in {"missing_or_ambiguous_metric", "unknown_aggregation",
                        "invalid_metric", "ambiguous_input"} for d in search.near.values()
    )


def _frontier(search, strategy="all"):
    ranked = []
    try:
        for assessed in _bound_routes(search):
            rank, route = assessed
            if not (search.goal.minimize or search.goal.maximize):
                ranked.append(assessed)
                if strategy == "any":
                    return ranked, "witness"
                if strategy == "sufficient" and not route["calls"] and (
                    route.get("inquiry") or all(o.get("automatic") for o in route["outputs"])
                ):
                    return ranked, "witness"
                continue
            kept = []
            for other in ranked:
                search.spend()
                if _dominates(other[0], rank):
                    break
                if not _dominates(rank, other[0]):
                    kept.append(other)
            else:
                ranked[:] = [*kept, assessed]
        if not ranked:
            search.describe_missing()
    except _BudgetExhausted:
        search.reject("search_budget_exhausted", search_budget=search.budget, explored=search.explored)
        return ranked, "budget"
    if not ranked:
        search.reject("unsatisfied_goal", required=[v.value for v in search.goal.needs])
    return ranked, "complete"


def _evidence(dataset, goal, facts, selected, load_blob):
    from .scope_evidence import entails

    records, dependencies = [], set()
    for requirement in goal.evidence:
        decision = entails(dataset, requirement, selected, load_blob=load_blob, adopted=goal.adopt)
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
              semantic_basis, search_budget, max_calls, semantic_unknown, load_blob, stage, inherited, history, proofs,
              strategy="all"):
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
        if inherited and stage is None:
            raise ValueError("Inherited data requires a previous_execution")
        normalized = {_iri(k): v for k, v in inherited.items()}
        if len(normalized) != len(inherited):
            raise ValueError("Repeated inherited data key")
        inherited = normalized
    if isinstance(knowledge_graph_iris, (str, bytes, dict)):
        raise ValueError("knowledge_graph_iris must be a collection of graph IRIs")
    goal_facts = Facts(dataset, _iri(goal_graph_iri))
    goal = _Request(goal_facts)
    goal.constrain_stage(dataset, stage)
    selected = set(map(_iri, knowledge_graph_iris)) | {goal.graph}
    assessments = {g for g in selected if Quad(g, KIND, Literal("assessment"), REGISTRY) in dataset}
    graphs = [Facts(dataset, g) for g in sorted(selected - assessments - {goal.graph}, key=str)]
    decisions, evidence_pins = _evidence(dataset, goal, [goal_facts, *graphs], selected, load_blob)
    # A semantic unknown removes reasoner-derived facts from the scope. Direct
    # declarations remain usable for exploration, while inferred connections
    # are withheld from final acceptance.
    types = Types([*graphs, goal_facts])
    search = _Search(goal, graphs, types, search_budget, inherited, max_calls, len(candidate or ()), dataset, history)
    search.requirements = requirements.Requirements(dataset, goal, search.history, proofs)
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
        if strategy not in {"sufficient", "any", "all"}:
            raise ValueError("Expected sufficient, any or all search")
        ranked, stop = _frontier(search, strategy)
        complete = stop == "complete"
        result["coverage"] = {"complete": complete and not semantic_unknown, "stop": stop,
                              "strategy": strategy, "candidates": len(ranked),
                              "expanded":len(search.positions), "shared_hits":search.hits}
        result["positions"] = [search.positions[path] for path in sorted(search.positions)]
        result["candidates"] = sorted((c for _, c in ranked), key=lambda c: c["id"])
        result["status"] = "unknown" if stop == "budget" else "proposed" if ranked else "blocked"
        if not ranked:
            result["partial_candidates"] = search.partials()
        if goal.selection:
            if not complete or gaps or _uncertain(search):
                reason = "inconclusive"
            elif not ranked:
                reason = "no_route"
            elif len(ranked) != 1:
                reason = "tie"
            else:
                reason = "unique_frontier"
                result["selected"] = ranked[0][1]["id"]
            result["selection"] = {"rule": goal.selection, "reason": reason}
    else:
        assessed = search.supplied(candidate)
        result["status"] = "blocked"
        if assessed is not None:
            rank, chosen = assessed
            result["feasibility"] = "feasible"
            if optimality:
                ranked, stop = _frontier(search)
                complete = stop == "complete"
                result["frontier"] = sorted(c["id"] for _, c in ranked)
                dominating = [c["id"] for other, c in ranked
                              if rank is not None and not gaps and _dominates(other, rank)]
                if dominating:
                    search.reject("dominated_candidate", candidate=chosen["id"],
                                  dominating=sorted(dominating))
                    result["optimality_status"] = "dominated"
                elif rank is None or gaps or not complete or _uncertain(search):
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
    result["explored"] = search.explored
    result["near_matches"] = [search.near[key] for key in sorted(search.near)]
    graph, result = _emit(goal, result, chosen, semantic_basis, stage, kind, search)
    if _iri(result[kind + "_graph"]) in selected:
        raise ValueError(f"{kind} graph collides with a supplied graph")
    return graph, result


def propose(dataset: Store, goal_graph_iri, knowledge_graph_iris, *, semantic_basis=None, search="all",
            search_budget=DEFAULT_SEARCH_BUDGET, max_calls=None, semantic_unknown=False, load_blob=None, stage=None, inherited=None, history=None, proofs=None):
    """Return a non-executable proposal and ordered candidate calls."""
    return _planning(dataset, goal_graph_iri, knowledge_graph_iris, candidate=None, optimality=False,
                     semantic_basis=semantic_basis, search_budget=search_budget, max_calls=max_calls, semantic_unknown=semantic_unknown,
                     load_blob=load_blob, stage=stage, inherited=inherited, history=history, proofs=proofs, strategy=search)


def check_plan(dataset: Store, goal_graph_iri, knowledge_graph_iris, *, candidate, optimality=False,
               semantic_basis=None, search_budget=DEFAULT_SEARCH_BUDGET, max_calls=None, semantic_unknown=False, load_blob=None,
               stage=None, inherited=None, history=None, proofs=None):
    """Validate the supplied sequence. Only a ready result has an executable entry."""
    if not isinstance(candidate, list):
        raise ValueError("candidate must be an explicit ordered array of calls")
    calls = [selected_call.call_spec(c) for c in candidate]
    return _planning(dataset, goal_graph_iri, knowledge_graph_iris, candidate=calls, optimality=optimality,
                     semantic_basis=semantic_basis, search_budget=search_budget, max_calls=max_calls, semantic_unknown=semantic_unknown,
                     load_blob=load_blob, stage=stage, inherited=inherited, history=history, proofs=proofs)
