"""A bounded RDF state machine. All control references are IRIs in the plan's scope.

A plan declares entry, usesGraph and optionally requiresCheck. Every state has
one executable rdf:type. Step advances to next. Guard compares guardKey against
equals and selects then/else. Loop enters body up to maxIterations times (an
optional guard tests before each iteration). Its body returns to the loop.
Fork starts every branch with a copy of the input. All branches must reach join.
Invoke enters the referenced component's entry. Final returns from an invocation.
External requests a typed, attributed answer using only mapped inputs.
Data reads pinned material. Bound and Check
run digest-pinned Python. A Check can cite the claim its evidence assesses.

Bound and Invoke map ports with input/output nodes carrying portName (local)
and dataKey (caller). Without mappings, the callee sees the current data and
returns its named values. A Python binding has source, function, optional
parameters (rdf:JSON), module nodes (name/source) and package nodes (name/version).
Data names a source blob, its mediaType and a resultKey. Binary values travel
between states as {"@id": "urn:noema:blob:sha256:..."} and reach Python as bytes.

The execution IRI names the execution graph. Its checkpoint points to the last
atomic microstep, including active tokens, call frames, loops and handoffs.
Local sources receive a stable action_key when their signature accepts it.
A durable intent precedes each external call. Automatic replay requires both
an idempotent binding declaration and a callable accepting the action key.
"""

from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cache, partial
from graphlib import CycleError, TopologicalSorter
from hashlib import file_digest, sha256
from importlib import import_module, metadata
from inspect import Parameter, signature
import json
import os
from pathlib import Path
import platform
import re
from shutil import which
import sys
from tempfile import TemporaryDirectory
from threading import Lock
from types import ModuleType
from uuid import uuid4

from pyoxigraph import (
    BlankNode,
    CanonicalizationAlgorithm,
    Dataset,
    Literal,
    NamedNode,
    Quad,
    Store,
)

from . import claim_proofs, context, cwl, inquiry, knowledge, mappings, material_values, resources
from .rdf import NOEMA

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XSD = "http://www.w3.org/2001/XMLSchema#"
PROV = "http://www.w3.org/ns/prov#"
TYPE = NamedNode(RDF + "type")
JSON = NamedNode(RDF + "JSON")
USED = NamedNode(PROV + "used")
GENERATED = NamedNode(PROV + "generated")
BLOB = "urn:noema:blob:"
_EXECUTION_LOCKS = tuple(Lock() for _ in range(127))


class WorkflowError(ValueError):
    """Invalid workflow, execution identity, or invocation data."""


@cache
def n(name):
    return NamedNode(NOEMA + name)


def _iri(value):
    if isinstance(value, NamedNode):
        return value
    if isinstance(value, str):
        return NamedNode(value)
    raise WorkflowError(f"Expected IRI, got {value!r}")


def _json(value):
    if isinstance(value, dict) and any(not isinstance(k, str) for k in value):
        raise WorkflowError("Data keys must be strings")
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False
    )


def _value(term):
    if isinstance(term, NamedNode):
        return term.value
    if isinstance(term, Literal):
        if term.datatype == JSON:
            return json.loads(term.value)
        kind = term.datatype.value.removeprefix(XSD)
        if kind == "string":
            return term.value
        if kind == "boolean":
            return term.value in {"true", "1"}
        if kind == "integer":
            return int(term.value)
        if kind in {"double", "float", "decimal"}:
            return float(term.value)
    raise WorkflowError(f"Expected a JSON-compatible value, got {term}")


def _key(term):
    if (
        isinstance(term, NamedNode)
        or isinstance(term, Literal)
        and term.datatype.value == XSD + "string"
    ):
        if term.value:
            return term.value
    raise WorkflowError(f"Expected a nonempty key, got {term}")


def _text(term, prop):
    if (
        not isinstance(term, Literal)
        or term.datatype.value != XSD + "string"
        or not term.value.strip()
    ):
        raise WorkflowError(f"Expected nonempty text for {prop}")
    return term.value


def _answer(answer):
    fields = {"request", "respondent", "role", "basis", "conditions"}
    if not isinstance(answer, dict) or set(answer) not in (fields | {"value"}, fields | {"unable"}):
        raise WorkflowError(
            "Answer requires request, respondent, role, basis, conditions and value or unable"
        )
    for name in ("request", "respondent", "role", "basis", "unable"):
        if name in answer and (not isinstance(answer[name], str) or not answer[name].strip()):
            raise WorkflowError(f"Expected nonempty text for {name}")
    for name in ("request", "respondent"):
        _iri(answer[name])
    conditions = answer["conditions"]
    if (
        not isinstance(conditions, list)
        or any(not isinstance(c, str) or not c.strip() for c in conditions)
        or len(set(conditions)) != len(conditions)
    ):
        raise WorkflowError("Answer conditions must be distinct nonempty strings")
    return {**answer, "conditions": sorted(conditions)}


def _one(values, subject, prop, required=True):
    if len(values) == 1:
        return next(iter(values))
    if values or required:
        raise WorkflowError(f"{subject} requires exactly one {prop}, found {len(values)}")


def _digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def _source(term):
    match = re.fullmatch(BLOB + r"(sha256:[0-9a-f]{64})", _iri(term).value)
    if match is None:
        raise WorkflowError(f"Expected a SHA-256 blob IRI, got {term}")
    return match.group(1)


EDGES = {
    "Step": ("next",),
    "Final": (),
    "Invoke": ("next",),
    "Guard": ("then", "else"),
    "Loop": ("body", "next"),
    "Fork": ("join",),
    "Join": ("next",),
    "Check": ("next",),
    "External": ("next",),
    "Bound": ("next",),
    "Data": ("next",),
}


@dataclass(frozen=True)
class Coverage:
    component: NamedNode
    revision: NamedNode
    claims: frozenset[NamedNode]


@dataclass
class State:
    kind: str
    edges: dict
    branches: tuple = ()
    inputs: dict = field(default_factory=dict)
    outputs: dict = field(default_factory=dict)
    guard: tuple | None = None
    converge: str = ""
    guarded_keys: set | None = field(default_factory=set)
    iterations: int = 0
    question: str | None = None
    respondent_roles: set = field(default_factory=set)
    acceptance_basis: str | None = None
    on_unable: str | None = None
    answer_port: knowledge.Port | None = None
    answer_concept: str | None = None
    result_key: str | None = None
    connection: dict | None = None
    source: str | None = None
    function: str = ""
    parameters: dict = field(default_factory=dict)
    modules: dict = field(default_factory=dict)
    packages: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    executables: tuple = ()
    environment_files: tuple = ()
    environment_commands: dict = field(default_factory=dict)
    media_type: str | None = None
    claim: NamedNode | None = None
    claims: set = field(default_factory=set)
    checker: NamedNode | None = None
    subject_ports: frozenset = frozenset()
    independent: bool = False
    premises: tuple = ()
    evidence_kind: str | None = None
    required_kind: str | None = None
    min_grade: int = 0
    evidence: tuple = ()
    required: set = field(default_factory=set)
    component: NamedNode | None = None
    revision: NamedNode | None = None
    implementation: NamedNode | None = None
    implementation_graph: NamedNode | None = None
    conditions: set = field(default_factory=set)
    coverage: dict = field(default_factory=dict)
    coverage_conditions: dict = field(default_factory=dict)
    upstream: dict = field(default_factory=dict)
    internal_inputs: set = field(default_factory=set)
    input_ports: dict = field(default_factory=dict)
    output_ports: dict = field(default_factory=dict)
    external: bool | None = None
    delegated: bool = False
    delegated_source: str | None = None
    idempotent: bool = False
    runtime: str | None = None


class Program:
    def __init__(self, db, plan, execution):
        self.db = db
        headers = {q.graph_name for q in db.quads_for_pattern(plan, n("usesGraph"), None, None)}
        self.header = plan if plan in headers else _one(headers, plan, "plan header graph")
        if not isinstance(self.header, NamedNode):
            raise WorkflowError("Plan header must be in a named graph")
        self.quads = Dataset(db.quads_for_pattern(None, None, None, self.header))
        self.entry = _iri(self.one(plan, "entry")).value
        self.required = {_iri(v).value for v in self.values(plan, n("requiresCheck"))}
        self.acceptance = {_iri(v).value for v in self.values(plan, n("acceptance"))}
        self.graphs = {self.header, *(_iri(obj) for obj in self.values(plan, n("usesGraph")))}
        if execution in self.graphs or execution == plan:
            raise WorkflowError("Execution IRI collides with the plan or its knowledge graphs")
        for graph in self.graphs - {self.header}:
            if not db.contains_named_graph(graph):
                raise WorkflowError(f"Missing pinned graph {graph}")
            for quad in db.quads_for_pattern(None, None, None, graph):
                self.quads.add(quad)
        owners = {
            q.subject
            for q in self.quads.quads_for_object(NamedNode(self.entry))
            if q.predicate == n("entry")
        }
        self.external = any(self.external_effect(owner) for owner in owners)
        self.states = {}
        self.port_facts = {}
        self.available_ports = {}
        self.result_ports = []
        self.results = {
            _key(self.one(binding, "dataKey", graph=self.header))
            for binding in self.values(plan, n("resultBinding"), self.header)
        }
        goal_graph = self.one(plan, "goalGraph", False, graph=self.header)
        if goal_graph is not None:
            if goal_graph not in self.graphs:
                raise WorkflowError(f"Unpinned goal graph {goal_graph}")
            goal = self.one(plan, "goal", graph=self.header)
            self.acceptance.update(
                _iri(v).value for v in self.values(goal, n("acceptance"), goal_graph)
            )
            imports = self.values(goal, n("usesGraph"), goal_graph)
            self.available_ports = self.ports(goal, "availablePort", goal_graph, imports=imports)
            required = self.ports(goal, "requiredPort", goal_graph, imports=imports)
            bindings = {}
            for item in self.values(plan, n("resultBinding"), self.header):
                name = self.one(item, "portName", False, graph=self.header)
                key = _key(name or self.one(item, "concept", graph=self.header))
                if key in bindings:
                    raise WorkflowError(f"Duplicate result binding for {key}")
                bindings[key] = _key(self.one(item, "dataKey", graph=self.header))
            for concept, port in required.items():
                if concept not in bindings:
                    raise WorkflowError(f"Missing result binding for {concept}")
                self.result_ports.append((bindings[concept], port))
        declared_inputs = self.available_ports.copy()
        stage_keys = set()
        subject_bindings = {}
        self.previous = self.one(plan, "previousExecution", False, graph=self.header)
        self.stage_sources = {}
        for binding in self.values(plan, n("stageInput"), self.header):
            key = _iri(self.one(binding, "dataKey", graph=self.header)).value
            if key in stage_keys:
                raise WorkflowError(f"Duplicate stage input for {key}")
            stage_keys.add(key)
            source = self.one(binding, "fromExecution", False, graph=self.header)
            original = self.one(binding, "fromKey", False, graph=self.header)
            if (source is None) != (original is None):
                raise WorkflowError("A stage input needs both fromExecution and fromKey")
            if source is not None:
                self.stage_sources[key] = _iri(source), _iri(original).value
            elif self.previous is not None:
                self.stage_sources[key] = self.previous, key
            concept = self.one(binding, "actualConcept", False, graph=self.header)
            port = self.bound_port(binding, _iri(concept).value if concept else key, required=True)
            declared = declared_inputs.get(key)
            if declared is not None:
                mismatch = knowledge.match_port(port, declared, subject_bindings)
                if mismatch:
                    raise WorkflowError(f"Inherited port mismatch for {key}: {mismatch}")
            self.available_ports[key] = port
        # A witnessed overlap still carries the goal's independent value constraints.
        self.initial_ports = list(self.available_ports.items())
        self.initial_ports.extend(
            (key, declared_inputs[key]) for key in sorted(stage_keys & declared_inputs.keys())
        )
        self.validate()
        self.conditions = self.plan_conditions(plan)

    def plan_conditions(self, plan):
        """Scope declared gaps to their calls; unidentified premises apply to the plan."""
        limits = {r: {r.value} for r in self.values(plan, n("unverified"), self.header)}
        for decision in self.values(plan, n("evidenceDecision"), self.header):
            if items := self.values(decision, n("limit"), self.header):
                req = self.one(decision, "requirement", graph=self.header)
                limits.setdefault(req, set()).update(v.value for v in items)
        global_limits = {v.value for v in self.values(plan, n("condition"), self.header)}
        for requirement, conditions in limits.items():
            components = self.values(requirement, n("component"))
            revisions = self.values(requirement, n("componentGraph"))
            claims = self.values(requirement, n("claim"))
            matched = False
            for state in self.states.values():
                if state.kind != "Invoke":
                    continue
                for mapping, target in ((None, state), *state.coverage.items()):
                    if components and target.component not in components:
                        continue
                    if revisions and target.revision not in revisions:
                        continue
                    if not (components or claims):
                        continue
                    if claims and target.claims and claims.isdisjoint(target.claims):
                        continue
                    if not components and not target.claims:
                        continue
                    if mapping is None:
                        state.conditions.update(conditions)
                    else:
                        state.coverage_conditions.setdefault(mapping, set()).update(conditions)
                    matched = True
            if not matched:
                global_limits.update(conditions)
        return frozenset(global_limits)

    def member_keys(self, invoke, mapping, direction):
        """The public boundary carries member port names or their default concept keys."""
        target = invoke.coverage[mapping]
        prop = n("provides" if direction == "output" else "requires")
        unported = self.values(target.component, prop, target.revision)
        keys = set()
        for node in self.values(target.component, n(direction + "Port"), target.revision):
            unported.discard(self.one(node, "concept", graph=target.revision))
            if direction == "input" and (mapping, node) in invoke.internal_inputs:
                continue
            keys.add(_key(self.one(node, "portName", graph=target.revision)))
        return keys | {v.value for v in unported}

    def read_port(self, graph, node):
        if graph not in self.port_facts:
            self.port_facts[graph] = knowledge.Facts(self.db, graph)
        return knowledge.read_port(self.port_facts[graph], node)

    def bound_port(self, binding, key, *, required=False):
        node = self.one(binding, "sourcePort", required, graph=self.header)
        graph = self.one(binding, "portGraph", required or node is not None, graph=self.header)
        if node is None and graph is None:
            return None
        if node is None or graph not in self.graphs:
            raise WorkflowError(f"Missing source port or unpinned port graph on {binding}")
        concept, port = self.read_port(graph, node)
        if concept.value != key:
            raise WorkflowError(f"Port {node} does not describe {key}")
        return port

    def ports(self, subject, prop, graph, *, imports=None):
        """Use the exact declaration revision. Goal ports may cite a directly imported graph."""
        result = {}
        for node in self.values(subject, n(prop), graph):
            owner = graph
            if imports is not None:
                owners = {g for g in {graph, *imports} if self.values(node, n("concept"), g)}
                owner = _one(owners, node, "pinned port description")
            concept, port = self.read_port(owner, node)
            if prop == "outputPort" and "projectFrom" in port.rules:
                continue
            key = knowledge.position(port, concept).value if imports is not None else port.name
            if key in result:
                raise WorkflowError(f"Duplicate {prop} for {key}")
            result[key] = port
        return result

    def fingerprint(self):
        quads = self.quads
        if any(isinstance(q.subject, BlankNode) or isinstance(q.object, BlankNode) for q in quads):
            quads = Dataset(quads)
            quads.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
        return _digest("\n".join(sorted(str(q) for q in quads)).encode())

    def values(self, subject, pred, graph=None):
        return {
            q.object
            for q in self.quads.quads_for_subject(subject)
            if q.predicate == pred and (graph is None or q.graph_name == graph)
        }

    def one(self, subject, prop, required=True, *, graph=None):
        return _one(self.values(subject, n(prop), graph), subject, prop, required)

    def external_effect(self, node, graph=None):
        effects = self.values(node, n("effect"), graph)
        if effects:
            return any(_key(v).removeprefix(NOEMA) not in {"pure", "read"} for v in effects)

    def mapping(self, node, prop, key, value, decode, *, graph=None):
        result = {}
        for item in self.values(node, n(prop), graph):
            name = _key(self.one(item, key, graph=graph))
            if name in result:
                raise WorkflowError(f"{node} repeats {prop} name {name!r}")
            result[name] = decode(self.one(item, value, graph=graph))
        return result

    def state(self, name):
        if name in self.states:
            return self.states[name]
        node = NamedNode(name)
        types = self.values(node, TYPE)
        kind = _one({k for k in EDGES if n(k) in types}, node, "executable type")
        edges = {p: _iri(self.one(node, p)).value for p in EDGES[kind]}
        s = State(kind, edges)
        s.external = self.external_effect(node)
        s.delegated = self.values(node, n("effect")) == {Literal("delegated")}
        for p in {"next", "then", "else", "body", "join", "branch", "invokes"} - edges.keys():
            if (kind, p) not in {("Fork", "branch"), ("Invoke", "invokes")} and self.values(
                node, n(p)
            ):
                raise WorkflowError(f"{node} has unexpected {p} on {kind}")
        if kind == "Invoke":
            callee = _iri(self.one(node, "invokes"))
            revision = self.one(node, "usesGraph", False)
            if revision is not None and revision not in self.graphs:
                raise WorkflowError(f"{node} invokes an unpinned revision {revision}")
            if revision is None:
                owners = {
                    q.graph_name
                    for q in self.quads.quads_for_subject(callee)
                    if q.predicate == n("entry")
                }
                revision = _one(owners, callee, "component revision")
            interface, declaration = callee, revision
            s.implementation, s.implementation_graph = callee, revision
            if n("ImplementationBinding") in self.values(callee, TYPE, revision):
                interface = self.one(callee, "implements", graph=revision)
                declaration = self.one(callee, "componentGraph", graph=revision)
                s.implementation = self.one(callee, "usesImplementation", False, graph=revision)
                s.implementation_graph = self.one(
                    callee, "implementationGraph", False, graph=revision
                )
                if declaration not in self.graphs:
                    raise WorkflowError("Unpinned component interface")
            s.input_ports = self.ports(interface, "inputPort", declaration)
            s.output_ports = self.ports(interface, "outputPort", declaration)
            s.component, s.revision = interface, declaration
            s.claims = {_iri(c) for c in self.values(interface, n("claim"), declaration)}
            inherited = self.external_effect(callee, revision)
            delegated = self.one(node, "delegatedSource", False)
            if (delegated is not None and s.external is False
                    and self.values(callee, n("effect"), revision) == {Literal("delegated")}):
                s.delegated_source = _source(delegated)
                inherited = False
            if inherited is not None:
                s.external = inherited or bool(s.external)
            entries = self.values(callee, n("entry"), revision)
            s.edges["entry"] = _iri(_one(entries, callee, "entry")).value
            s.required = {
                _iri(obj).value for obj in self.values(callee, n("requiresCheck"), revision)
            }
            s.required.update(_iri(obj).value for obj in self.values(node, n("requiresCheck")))
        if kind == "Fork":
            s.branches = tuple(sorted(_iri(v).value for v in self.values(node, n("branch"))))
            if len(s.branches) < 2:
                raise WorkflowError(f"{node} requires at least two distinct branches")
        if kind == "Loop":
            s.iterations = _value(self.one(node, "maxIterations"))
            if type(s.iterations) is not int or s.iterations < 0:
                raise WorkflowError(f"{node} needs a nonnegative integer maxIterations")
        if kind == "Data":
            s.source = _source(self.one(node, "source"))
            s.media_type = _key(self.one(node, "mediaType")).split(";", 1)[0].strip().lower()
        if kind == "Check":
            claim = self.one(node, "claim", False)
            if claim is not None:
                s.claim = _iri(claim)
                s.checker = _iri(self.one(node, "checker", False) or self.one(s.claim, "checker"))
                s.subject_ports = frozenset(_key(p) for p in self.values(s.claim, n("portName")))
                independent = self.one(node, "independent", False)
                if independent not in (None, Literal(True), Literal(False)):
                    raise WorkflowError(f"Invalid independent declaration on {node}")
                s.independent = independent == Literal(True)
                if s.independent and not s.subject_ports:
                    raise WorkflowError(
                        "Independent checks must identify the claim's subject portName"
                    )
                s.premises = tuple(
                    sorted(
                        _iri(v).value
                        for v in (
                            self.values(node, n("premise")) | self.values(s.claim, n("premise"))
                        )
                    )
                )
                if self.one(node, "source", False) is not None:
                    raise WorkflowError(f"{node} declares both a claim checker and a direct source")
                s.parameters = self.mapping(s.claim, "hasParameter", "key", "value", _value)
                kind_term = self.one(s.claim, "evidenceKind", False)
                if kind_term is not None:
                    s.required_kind = _key(kind_term)
                grade = self.one(s.claim, "minGrade", False)
                if grade is not None:
                    s.min_grade = _value(grade)
                    if type(s.min_grade) is not int or s.min_grade < 0:
                        raise WorkflowError(f"{s.claim} needs a nonnegative integer minGrade")
            s.evidence = tuple(_iri(obj) for obj in self.values(node, n("evidence")))
        if kind in {"Invoke", "Check"}:
            for mapping in self.values(node, n("coverage")):
                target = Coverage(
                    _iri(self.one(mapping, "component")),
                    _iri(self.one(mapping, "componentGraph")),
                    frozenset(_iri(c) for c in self.values(mapping, n("claim"))),
                )
                if not target.claims or target.revision not in self.graphs:
                    raise WorkflowError(f"Missing claims or unpinned coverage on {mapping}")
                if kind == "Check" and s.claim not in target.claims:
                    raise WorkflowError(f"{mapping} does not cover the claim of {node}")
                s.coverage[_iri(mapping) if kind == "Invoke" else mapping] = target
        if kind == "Invoke":
            upstream = {mapping: set() for mapping in s.coverage}
            for edge in self.values(node, n("internalBinding")):
                source = _iri(self.one(edge, "fromCoverage"))
                dest = _iri(self.one(edge, "toCoverage"))
                if source not in upstream or dest not in upstream:
                    raise WorkflowError(f"Internal binding {edge} crosses invocation boundaries")
                upstream[dest].add(source)
                s.internal_inputs.add((dest, _iri(self.one(edge, "targetPort"))))
            try:
                s.upstream = {m: upstream[m] for m in TopologicalSorter(upstream).static_order()}
            except CycleError as exc:
                raise WorkflowError(f"Cyclic internal bindings on {node}") from exc
        if kind in {"Bound", "Invoke", "Check", "External"}:
            s.inputs = self.mapping(node, "input", "portName", "dataKey", _key)
            s.outputs = self.mapping(node, "output", "portName", "dataKey", _key)
            if len(set(s.outputs.values())) != len(s.outputs):
                raise WorkflowError(f"{node} maps multiple outputs to the same data key")
        if kind in {"Bound", "Check"}:
            binding = s.checker or node
            runtime = self.one(binding, "runtime", False)
            s.runtime = _key(runtime).removeprefix(NOEMA) if runtime else None
            if s.runtime not in {None, "CWL12"}:
                raise WorkflowError(f"Unsupported runtime {s.runtime!r} on {binding}")
            if s.runtime == "CWL12" and kind != "Bound":
                raise WorkflowError("CWL12 is supported on Bound states")
            connection = self.one(node, "connection", False)
            if connection is not None:
                if (
                    kind != "Bound"
                    or s.runtime
                    or s.external
                    or not isinstance(connection, Literal)
                    or connection.datatype != JSON
                    or not isinstance(_value(connection), dict)
                    or set(s.inputs) != {"input"}
                    or set(s.outputs) != {"output"}
                    or self.values(node, n("source"))
                ):
                    raise WorkflowError(f"Invalid connection binding on {node}")
                s.connection = _value(connection)
                if self.values(node, n("sourcePort"), self.header):
                    concept = self.one(node, "concept", graph=self.header)
                    s.output_ports["output"] = self.bound_port(node, concept.value, required=True)
            source = self.one(
                binding, "source", s.connection is None and (kind == "Bound" or s.claim is not None)
            )
            if source is not None:
                s.source = _source(source)
                if s.runtime == "CWL12":
                    if self.values(binding, n("module")) or self.values(binding, n("function")):
                        raise WorkflowError(f"{binding} mixes CWL and Python binding declarations")
                s.resources = self.mapping(binding, "resource", "name", "source", _source)
                if s.runtime == "CWL12" and "main.cwl" in s.resources:
                    raise WorkflowError("CWL resource name main.cwl is reserved for the entry")
                replay = self.one(binding, "replay", False)
                s.idempotent = (
                    replay is not None and _key(replay).removeprefix(NOEMA) == "idempotent"
                )
                if s.checker is not None and self.external_effect(binding):
                    s.external = True
                fn = self.one(binding, "function", False)
                s.function = _key(fn) if fn else ("run" if kind == "Bound" else "check")
                s.modules = self.mapping(binding, "module", "name", "source", _source)
                if s.runtime is None:
                    _validate_resources(s)
                s.packages = self.mapping(binding, "package", "name", "version", _key)
                for dist in self.values(binding, n("requiredDistribution")):
                    s.packages.setdefault(_key(dist), None)
                s.executables = tuple(_key(v) for v in self.values(binding, n("executable")))
                s.environment_files = tuple(
                    _key(v) for v in self.values(binding, n("environmentFile"))
                )
                s.environment_commands = self.mapping(
                    binding, "environmentExecutable", "variable", "defaultCommand", _key
                )
                if not s.function.isidentifier() or any(
                    not k.isidentifier() or k in {"__init__", "__entry__"} for k in s.modules
                ):
                    raise WorkflowError(f"{node} contains an invalid Python binding name")
                parameters = self.one(binding, "parameters", False)
                if parameters is not None:
                    defaults = _value(parameters)
                    if not isinstance(defaults, dict):
                        raise WorkflowError(f"{binding} parameters must be a JSON object")
                    s.parameters = {**defaults, **s.parameters}
                evidence_kind = self.one(binding, "evidenceKind", False)
                if evidence_kind is not None:
                    s.evidence_kind = _key(evidence_kind)
        if kind in {"Loop", "Guard", "Check"}:
            key = self.one(node, "guardKey", False)
            equal = self.one(node, "equals", False)
            if key is not None and equal is not None and not s.source:
                s.guard = _key(key), _value(equal)
            elif (
                key is not None
                or equal is not None
                or (kind in {"Check", "Guard"} and not s.source)
            ):
                raise WorkflowError(f"{node} requires a guardKey/equals pair or a check source")
        if kind == "External":
            s.question = _text(self.one(node, "question"), "question")
            s.acceptance_basis = _text(self.one(node, "acceptanceBasis"), "acceptanceBasis")
            s.respondent_roles = {
                _text(role, "respondentRole") for role in self.values(node, n("respondentRole"))
            }
            if not s.respondent_roles or not s.respondent_roles <= {"author", "ai"}:
                raise WorkflowError(f"{node} requires respondentRole author or ai")
            s.on_unable = _text(self.one(node, "onUnable"), "onUnable")
            if s.on_unable not in {"reject", "retry"}:
                raise WorkflowError(f"{node} requires onUnable reject or retry")
            port = self.one(node, "answerPort")
            owner = _one(
                {g for g in self.graphs if self.values(port, n("concept"), g)},
                port,
                "answer port graph",
            )
            concept, s.answer_port = self.read_port(owner, port)
            s.answer_concept = concept.value
        if kind in {"Bound", "External", "Data"}:
            key = self.one(node, "resultKey", kind != "Bound")
            if key is not None:
                s.result_key = _key(key)
            if s.result_key and s.outputs:
                raise WorkflowError(f"{node} specifies both resultKey and output mappings")
        self.states[name] = s
        return s

    def validate(self):
        # A region must end at its declared loop header, join, or invocation Final.
        # Treat structured returns as leaves. Every remaining cycle is unbounded.
        jobs = [(self.entry, None)]
        dag = {}
        while jobs:
            job = jobs.pop()
            if job in dag:
                continue
            name, stop = job
            s = self.state(name)
            children = []
            if name != stop:
                if s.kind == "Final":
                    if stop is not None:
                        raise WorkflowError(f"{name} exits before required return to {stop}")
                elif s.kind == "Join":
                    raise WorkflowError(f"{name} reached outside its fork")
                elif s.kind == "Fork":
                    join = self.state(s.edges["join"])
                    if join.kind != "Join":
                        raise WorkflowError(f"{name} must target a Join")
                    children.extend((b, s.edges["join"]) for b in s.branches)
                    children.append((join.edges["next"], stop))
                elif s.kind == "Loop":
                    children.extend([(s.edges["body"], name), (s.edges["next"], stop)])
                elif s.kind == "Invoke":
                    children.extend([(s.edges["entry"], None), (s.edges["next"], stop)])
                else:
                    children.extend((target, stop) for target in s.edges.values())
            dag[job] = children
            jobs.extend(children)
        try:
            order = list(TopologicalSorter(dag).static_order())
        except CycleError as exc:
            raise WorkflowError("Unbounded transition or recursive invocation") from exc
        # Within a region, calls, loops and forks return to their last successor.
        # A guard controls writes up to the first state both paths must reach.
        post, depth = {}, {None: 0}
        for job in order:
            state = self.states[job[0]]
            children = dag[job]
            common = children[-1] if children else None
            if state.kind == "Guard":
                left, right = children
                while left != right:
                    if depth[left] >= depth[right]:
                        left = post[left]
                    else:
                        right = post[right]
                common = left
                state.converge = common[0] if common else ""
                state.guarded_keys = self.guarded_writes(state.edges.values(), state.converge)
            elif state.kind == "Loop" and state.guard:
                state.guarded_keys = self.guarded_writes([state.edges["body"]], job[0])
            post[job] = common
            depth[job] = 1 + depth[common]
        required = self.required.union(*(s.required for s in self.states.values()))
        if required - {name for name, s in self.states.items() if s.kind == "Check"}:
            raise WorkflowError("Plan requires an unreachable or undefined Check")

    def guarded_writes(self, entries, stop):
        """An untaken update also selects a value: the one retained at convergence."""
        todo, seen, keys = list(entries), {stop}, set()
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            state = self.states[name]
            if state.result_key:
                keys.add(state.result_key)
            elif state.kind in {"Bound", "Invoke"}:
                if not state.outputs:
                    return None
                keys.update(state.outputs.values())
            todo.extend(state.branches)
            todo.extend(value for edge, value in state.edges.items() if edge != "entry")
        return keys


def _raw(load_blob, ref):
    if load_blob is None:
        raise WorkflowError("Source-backed states require load_blob")
    try:
        raw = load_blob(ref)
    except KeyError as exc:
        raise WorkflowError(f"Missing pinned blob {ref}") from exc
    if not isinstance(raw, bytes) or _digest(raw) != ref:
        raise WorkflowError(f"Source bytes do not match {ref}")
    return raw


def _blob_value(value):
    if isinstance(value, dict) and set(value) == {"@id"}:
        iri = value["@id"]
        if isinstance(iri, str) and iri.startswith(BLOB):
            return _source(NamedNode(iri))
    return None


def _blob_references(value):
    """Return digest-pinned blobs referenced anywhere in a JSON binding value."""
    if reference := _blob_value(value):
        return {reference}
    if isinstance(value, dict):
        return set().union(*(_blob_references(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_blob_references(item) for item in value))
    return set()


def _materialize(value, load_blob):
    """Resolve exact blob-value objects while preserving surrounding JSON structure."""
    if reference := _blob_value(value):
        return _raw(load_blob, reference)
    if isinstance(value, dict):
        return {key: _materialize(item, load_blob) for key, item in value.items()}
    if isinstance(value, list):
        return [_materialize(item, load_blob) for item in value]
    return deepcopy(value)


def _validate_resources(state):
    reserved = {Path("__entry__.py"), *(Path(name + ".py") for name in state.modules)}
    for name in state.resources:
        path = Path(name)
        if (
            path.is_absolute()
            or not path.parts
            or ".." in path.parts
            or "\\" in name
            or path in reserved
            or reserved.intersection(path.parents)
            or any(path in other.parents for other in reserved)
        ):
            raise WorkflowError(f"Invalid or conflicting Python binding resource path {name!r}")
        reserved.add(path)


def _runtime(s, journal, event):
    journal.add(event, "pythonVersion", Literal(platform.python_version()))
    packages = s.packages.copy()
    if s.runtime == "CWL12":
        if packages.get("cwltool") not in (None, cwl.VERSION):
            raise WorkflowError(f"CWL12 requires cwltool {cwl.VERSION}")
        packages["cwltool"] = cwl.VERSION
        journal.add(event, "runtime", n("CWL12"))
    for dist, expected in packages.items():
        try:
            version = metadata.version(dist)
        except metadata.PackageNotFoundError as exc:
            raise WorkflowError(f"Required Python distribution is unavailable: {dist}") from exc
        if expected is not None and version != expected:
            raise WorkflowError(f"{dist} must have version {expected}")
        package = _node("distribution", dist, version)
        journal.add(event, USED, package)
        journal.add(package, TYPE, n("PythonDistribution"))
        journal.add(package, "name", Literal(dist))
        journal.add(package, "version", Literal(version))
    paths = [(cmd, which(cmd)) for cmd in s.executables]
    paths.extend(
        (var, which(os.environ.get(var, default)))
        for var, default in s.environment_commands.items()
    )
    paths.extend((var, os.environ.get(var)) for var in s.environment_files)
    for name, path in paths:
        if not path or not Path(path).is_file():
            raise WorkflowError(f"Required runtime dependency is unavailable: {name}")
        with open(path, "rb") as stream:
            ref = BLOB + "sha256:" + file_digest(stream, "sha256").hexdigest()
        journal.add(event, USED, NamedNode(ref))
        journal.add(NamedNode(ref), "dependencyName", Literal(name))


def _call(s, data, load_blob, action_key, *, on_keyed=None, require_key=False):
    # A private import namespace permits ordinary relative imports and decorators.
    package_name = "_noema_" + uuid4().hex
    with TemporaryDirectory(prefix="noema-source-") as directory:
        for name, ref in {**s.modules, "__entry__": s.source}.items():
            Path(directory, name + ".py").write_bytes(_raw(load_blob, ref))
        for name, ref in s.resources.items():
            target = Path(directory, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_raw(load_blob, ref))
        package = ModuleType(package_name)
        package.__path__ = [directory]
        sys.modules[package_name] = package
        try:
            entry = import_module(package_name + ".__entry__")
            fn = getattr(entry, s.function)
            params = signature(fn).parameters
            key_param = params.get("action_key")
            keyed = (
                key_param is not None
                and key_param.kind in (Parameter.KEYWORD_ONLY, Parameter.POSITIONAL_OR_KEYWORD)
            ) or any(p.kind == Parameter.VAR_KEYWORD for p in params.values())
            if require_key and not keyed:
                raise WorkflowError(
                    "The pending external action requires a key-capable entry point"
                )
            values = {key: _materialize(value, load_blob) for key, value in data.items()}
            if keyed and on_keyed is not None:
                on_keyed()
            parameters = _materialize(s.parameters, load_blob)
            return fn(values, parameters, **({"action_key": action_key} if keyed else {}))
        finally:
            for mod in sys.modules.copy():
                if mod == package_name or mod.startswith(package_name + "."):
                    sys.modules.pop(mod, None)


@dataclass
class Dependencies:
    values: dict[str, frozenset[str]] = field(default_factory=dict)
    origins: dict[str, frozenset[str]] = field(default_factory=dict)
    controls: dict[str, frozenset[str]] = field(default_factory=dict)
    written: set[str] = field(default_factory=set)

    def active(self):
        return frozenset().union(*self.controls.values())

    def guard(self, stop, conditions):
        if conditions:
            self.controls[stop] = self.controls.get(stop, frozenset()) | conditions

    def branch(self, state, data, stop):
        if conditions := self.values.get(state.guard[0]):
            self.guard(stop, conditions)
            for key in data if state.guarded_keys is None else data.keys() & state.guarded_keys:
                self.values[key] = conditions | self.values.get(key, frozenset())

    def inputs(self, state):
        if state.guard:
            local = state.guard[0]
            keys = [state.inputs.get(local)] if state.inputs else [local]
        elif state.inputs or state.kind == "External":
            keys = state.inputs.values()
        else:
            keys = self.values
        return self.active().union(*(self.values[k] for k in keys if k in self.values))

    def child(self, mapping=None):
        local = Dependencies()
        local.guard("", self.active())
        local.values = (
            {name: self.values[k] for name, k in mapping.items() if k in self.values}
            if mapping
            else self.values.copy()
        )
        local.origins = (
            {name: self.origins[k] for name, k in mapping.items() if k in self.origins}
            if mapping
            else self.origins.copy()
        )
        return local

    def sources(self, keys):
        return frozenset().union(*(self.origins.get(k, ()) for k in keys))

    def write(self, key, conditions, origins=None):
        self.written.add(key)
        if origins is not None:
            self.origins[key] = frozenset(origins)
        if conditions:
            self.values[key] = frozenset(conditions)
        else:
            self.values.pop(key, None)


@dataclass
class Frame:
    state: str
    data: dict
    loops: dict = field(default_factory=dict)
    passed: set = field(default_factory=set)
    external: bool = False
    deps: Dependencies = field(default_factory=Dependencies)
    witnesses: set = field(default_factory=set)
    invocation: NamedNode | None = None

    def binding(self, key):
        value = self.data[key]
        digest = _blob_value(value) or _digest(_json(value).encode())
        return key, BLOB + digest, tuple(sorted(self.deps.origins.get(key, ())))


@dataclass
class Token(Frame):
    stack: list[Frame] = field(default_factory=list)
    request: str | None = None
    # A suspended fork parent retains its pre-fork data at the join.
    joining: bool = False
    arrived: bool = False
    action: str | None = None


def _node(*parts):
    return NamedNode("urn:noema:workflow:" + sha256(_json(parts).encode()).hexdigest())


def _literal(value):
    return Literal(_json(value), datatype=JSON)


def _handoff(journal, token, state):
    request = NamedNode(token.request)
    port = state.answer_port
    return {
        "request": token.request,
        "state": token.state,
        "key": state.result_key,
        "question": state.question,
        "context": _value(journal.one(request, "context")),
        "conditions": sorted(c.value for c in journal.values(request, "condition")),
        "concept": state.answer_concept,
        "answer_port": {
            **port.witness(),
            "facets": {
                path: {key: getattr(v, "value", str(v)) for key, v in terms.items()}
                for path, terms in sorted(port.facets.items())
            },
        },
        "respondent_roles": sorted(state.respondent_roles),
        "acceptance_basis": state.acceptance_basis,
        "on_unable": state.on_unable,
    }


class Journal:
    """One atomic graph update publishes control, data, evidence and the current pointer."""

    def __init__(self, db, execution):
        self.db = db
        self.root = execution
        self.facts = []
        self.head = self.one(execution, "checkpoint", False)
        self.seq = int(self.one(self.head, "sequence").value) if self.head else -1

    def values(self, subject, prop):
        return [q.object for q in self.db.quads_for_pattern(subject, n(prop), None, self.root)]

    def one(self, subject, prop, required=True):
        return _one(self.values(subject, prop), subject, prop, required)

    def add(self, s, p, o):
        self.facts.append((s, n(p) if isinstance(p, str) else p, o))

    def conditions(self, node, conditions):
        for condition in conditions:
            self.add(node, "condition", Literal(condition))

    def claim_conditions(self, judgment=None):
        result = {}
        if judgment is None:
            pairs = (
                (q.subject, q.object)
                for q in self.db.quads_for_pattern(None, n("claim"), None, self.root)
            )
        else:
            pairs = (
                (item, self.one(item, "claim"))
                for item in self.values(judgment, "claimJudgment")
                if not self.values(self.one(item, "claimInstance"), "supersededBy")
            )
        for item, claim in pairs:
            if limits := self.values(item, "condition"):
                result.setdefault(claim.value, set()).update(c.value for c in limits)
        return result

    def completed(self, plan, *, individual=False):
        if self.head is None:
            raise WorkflowError("Execution has no checkpoint")
        status = self.one(self.head, "status")
        if status != Literal("completed") and not (individual and status == Literal("rejected")):
            raise WorkflowError("Execution is not completed")
        if self.one(self.root, "executesPlan") != plan:
            raise WorkflowError("Execution belongs to a different plan")
        if self.one(self.root, "status") != status:
            raise WorkflowError("Execution is not terminal and completed")
        judgment = self.one(self.root, "judgment")
        accepted = self.one(judgment, "accepted", False)
        if not individual and accepted != Literal(True) and (
            accepted is not None or not self.values(judgment, "condition")
        ):
            raise WorkflowError("Execution has no accepted judgment or conditional result")
        return self.tokens()["root"]

    def frame(self, node, frame):
        self.add(node, "state", NamedNode(frame.state))
        if frame.invocation is not None:
            self.add(node, "invocation", frame.invocation)
        if frame.external:
            self.add(node, "externalEffect", Literal(True))
        for name in frame.passed:
            self.add(node, "passedCheck", NamedNode(name))
        for event in frame.witnesses:
            self.add(node, "coverageEvidence", event)
        for key in frame.deps.written:
            self.add(node, "writtenKey", Literal(key))
        if frame.deps.controls:
            controls = {k: sorted(v) for k, v in frame.deps.controls.items()}
            self.add(node, "controlConditions", _literal(controls))
        for key, value in frame.data.items():
            conditions = sorted(frame.deps.values.get(key, ()))
            origins = sorted(frame.deps.origins.get(key, ()))
            binding = _node("binding", key, value, conditions, origins)
            self.add(node, "binding", binding)
            self.add(binding, "dataKey", Literal(key))
            self.add(binding, "value", _literal(value))
            self.conditions(binding, conditions)
            for origin in origins:
                self.add(binding, "origin", NamedNode(origin))
        for state, count in frame.loops.items():
            counter = _node("counter", state, count)
            self.add(node, "counter", counter)
            self.add(counter, "state", NamedNode(state))
            self.add(counter, "iterations", Literal(count))

    def read_frame(self, node):
        data = {}
        deps = Dependencies(written={v.value for v in self.values(node, "writtenKey")})
        if controls := self.one(node, "controlConditions", False):
            deps.controls = {k: frozenset(v) for k, v in _value(controls).items()}
        for binding in self.values(node, "binding"):
            key = self.one(binding, "dataKey").value
            data[key] = _value(self.one(binding, "value"))
            if conditions := self.values(binding, "condition"):
                deps.values[key] = frozenset(c.value for c in conditions)
            if origins := self.values(binding, "origin"):
                deps.origins[key] = frozenset(c.value for c in origins)
        loops = {
            self.one(c, "state").value: int(self.one(c, "iterations").value)
            for c in self.values(node, "counter")
        }
        passed = {s.value for s in self.values(node, "passedCheck")}
        return Frame(
            self.one(node, "state").value,
            data,
            loops,
            passed,
            bool(self.values(node, "externalEffect")),
            deps,
            set(self.values(node, "coverageEvidence")),
            self.one(node, "invocation", False),
        )

    def tokens(self):
        tokens = {}
        for node in self.values(self.head, "token"):
            frame = self.read_frame(node)
            frames = sorted(
                self.values(node, "frame"), key=lambda f: int(self.one(f, "index").value)
            )
            request = self.one(node, "request", False)
            action = self.one(node, "pendingAction", False)
            t = Token(
                **vars(frame),
                stack=[self.read_frame(f) for f in frames],
                request=request.value if request else None,
                joining=bool(self.values(node, "joining")),
                arrived=bool(self.values(node, "arrived")),
                action=action.value if action else None,
            )
            tokens[self.one(node, "tokenId").value] = t
        return tokens

    def commit(self, tokens, steps, status, reason=None):
        self.seq += 1
        head = _node(self.root.value, "checkpoint", self.seq)
        self.add(head, TYPE, n("Checkpoint"))
        self.add(head, "sequence", Literal(self.seq))
        self.add(head, "steps", Literal(steps))
        self.add(head, "status", Literal(status))
        if reason:
            self.add(head, "reason", Literal(reason))
        self.add(self.root, "checkpoint", head)
        self.add(self.root, "status", Literal(status))
        events = [o for s, p, o in self.facts if s == self.root and p == n("event")]
        for event in events:
            self.add(head, "event", event)
        if self.head:
            self.add(head, "previous", self.head)
        for key, token in tokens.items():
            node = _node(head.value, key)
            self.add(head, "token", node)
            self.add(node, "tokenId", Literal(key))
            self.frame(node, token)
            if token.request:
                self.add(node, "request", NamedNode(token.request))
            if token.action:
                self.add(node, "pendingAction", NamedNode(token.action))
            for attr in ("joining", "arrived"):
                if getattr(token, attr):
                    self.add(node, attr, Literal(True))
            for i, frame in enumerate(token.stack):
                saved = _node(node.value, i)
                self.add(node, "frame", saved)
                self.add(saved, "index", Literal(i))
                self.frame(saved, frame)
        data = "\n".join(f"{s} {p} {o} ." for s, p, o in self.facts)
        self.db.update(
            f"WITH {self.root} DELETE {{ {self.root} {n('checkpoint')} ?c ; {n('status')} ?s }} "
            f"WHERE {{ {self.root} {n('checkpoint')} ?c ; {n('status')} ?s }} ; "
            f"INSERT DATA {{ GRAPH {self.root} {{ {data} }} }}"
        )
        self.facts.clear()
        self.head = head

    def artifacts(self, event, predicate, data, save_blob=None):
        for key, value in data.items():
            ref = _blob_value(value)
            if ref is None:
                raw = _json(value).encode()
                ref = _digest(raw)
                if save_blob is not None and save_blob(raw) != ref:
                    raise WorkflowError("Output blob writer returned the wrong SHA-256 digest")
                self.add(NamedNode(BLOB + ref), "value", _literal(value))
            blob = NamedNode(BLOB + ref)
            self.add(event, predicate, blob)
            port = _node(event.value, predicate.value, key)
            self.add(event, "artifactBinding", port)
            self.add(port, "portName", Literal(key))
            self.add(port, "artifact", blob)
            self.add(blob, TYPE, n("InformationArtifact"))


def _inputs(s, data):
    try:
        if s.inputs or s.kind == "External":
            return {local: data[key] for local, key in s.inputs.items()}
        return data
    except KeyError as exc:
        raise WorkflowError(f"Missing mapped input {exc.args[0]!r}") from exc


def _outputs(s, result):
    if s.result_key:
        return {s.result_key: result}
    if not isinstance(result, dict):
        raise WorkflowError("Expected an output dictionary or a resultKey")
    if any(not isinstance(k, str) for k in result):
        raise WorkflowError("Output names must be strings")
    try:
        return {key: result[local] for local, key in s.outputs.items()} if s.outputs else result
    except KeyError as exc:
        raise WorkflowError(f"Missing mapped output {exc.args[0]!r}") from exc


def _guard(s, data):
    key, expected = s.guard
    return key in data and _json(data[key]) == _json(expected)


def _children(tokens, key):
    return [k for k in tokens if k.rpartition("/")[0] == key]


def _caller(tokens, branch):
    # Inside a fork the invocation frame remains on the suspended parent token.
    while branch in tokens:
        if stack := tokens[branch].stack:
            return stack[-1].invocation
        branch = branch.rpartition("/")[0]


def _merge(tokens, key):
    parent = tokens[key]
    changed = {}
    for branch in sorted(_children(tokens, key)):
        child = tokens.pop(branch)
        parent.passed.update(child.passed)
        for k, limits in child.deps.values.items():
            if k not in child.deps.written and k not in changed:
                parent.deps.values[k] = parent.deps.values.get(k, frozenset()) | limits
        for k in child.deps.written:
            v = child.data[k]
            if k in changed and _json(changed[k]) != _json(v):
                raise WorkflowError(f"Fork branches produced conflicting values for {k!r}")
            conditions = child.deps.values.get(k, frozenset())
            origins = child.deps.origins.get(k, frozenset())
            if k in changed:
                conditions |= parent.deps.values.get(k, frozenset())
                origins |= parent.deps.origins.get(k, frozenset())
            parent.deps.write(k, conditions, origins)
            changed[k] = v
    parent.data.update(changed)
    parent.joining = False


def _runnable(tokens):
    for key, token in tokens.items():
        if token.action:
            return key
    for k in sorted(tokens):
        t = tokens[k]
        if t.request or t.arrived:
            continue
        if not t.joining or all(tokens[c].arrived for c in _children(tokens, k)):
            return k
    return None


class _Pause(Exception):
    def __init__(self, reason, action=None):
        self.reason = reason
        self.action = action


def _deadline(value):
    if not isinstance(value, str):
        raise WorkflowError("deadline must be an ISO-8601 timestamp with a timezone")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise WorkflowError("Invalid deadline timestamp") from exc
    if parsed.tzinfo is None:
        raise WorkflowError("deadline requires an explicit timezone")
    return parsed.astimezone(timezone.utc)


class Actions:
    """External attempts share one execution budget. Each receipt belongs to one intent."""

    def __init__(self, journal, max_actions, deadline):
        self.j = j = journal
        if max_actions is not None and (type(max_actions) is not int or max_actions < 0):
            raise WorkflowError("max_actions must be a nonnegative integer")
        deadline = None if deadline is None else _deadline(deadline)
        if j.head:
            cap = j.one(j.root, "maxActions", False)
            stored_cap = 1000 if cap is None else int(cap.value)
            end = j.one(j.root, "deadline", False)
            stored_end = _deadline(end.value) if end else None
            if (max_actions is not None and max_actions != stored_cap) or (
                deadline is not None and deadline != stored_end
            ):
                raise WorkflowError("External action budget is fixed for this execution")
            max_actions, deadline = stored_cap, stored_end
        self.maximum = 1000 if max_actions is None else max_actions
        self.deadline = deadline
        self.count = len(j.values(j.root, "actionAttempt"))
        if not j.head:
            j.add(j.root, "maxActions", Literal(self.maximum))
            if deadline is not None:
                j.add(
                    j.root,
                    "deadline",
                    Literal(deadline.isoformat(), datatype=NamedNode(XSD + "dateTime")),
                )

    def check_budget(self, pending_action=None):
        if self.deadline is not None and datetime.now(timezone.utc) >= self.deadline:
            raise _Pause("deadline", pending_action)
        if self.count >= self.maximum:
            raise _Pause("max_actions", pending_action)

    def charge(self, action, pending_action=None):
        self.check_budget(pending_action)
        self.count += 1
        attempt = _node(self.j.root.value, "attempt", self.count)
        self.j.add(self.j.root, "actionAttempt", attempt)
        self.j.add(attempt, TYPE, n("ActionAttempt"))
        self.j.add(attempt, "action", action)
        self.j.add(attempt, "attemptNumber", Literal(self.count))
        self.j.add(action, TYPE, n("ActionIntent"))

    def receipt(self, action):
        return self.j.one(action, "receipt", False)

    def record(self, action, result, *, observed, native_status=None):
        j = self.j
        receipt = _node(action.value, "receipt")
        facts = []
        if native_status is not None:
            facts.append(Quad(receipt, n("nativeStatus"), Literal(native_status), j.root))
        j.db.extend(
            [
                *facts,
                Quad(action, n("receipt"), receipt, j.root),
                Quad(receipt, TYPE, n("ActionReceipt"), j.root),
                Quad(receipt, n("value"), _literal(result), j.root),
                Quad(receipt, n("observed"), Literal(observed), j.root),
            ]
        )
        j.db.flush()


class Machine:
    def __init__(self, journal, program, load_blob, save_blob, actions, revoked):
        self.j = journal
        self.p = program
        self.load_blob = load_blob
        self.save_blob = save_blob
        self.actions = actions
        self.revoked = revoked

    def event(self, state, key, occurrence):
        j = self.j
        event = _node(j.root.value, "action", occurrence, key, state)
        j.add(j.root, "event", event)
        j.add(event, TYPE, n("WorkflowEvent"))
        j.add(event, "state", NamedNode(state))
        j.add(event, "actionKey", Literal(event.value))
        j.add(event, "sequence", Literal(j.seq + 1))
        return event

    def materials_match(self, ports, data, event, mapping=None):
        for name, port in ports:
            key = mapping.get(name) if mapping else name
            try:
                if key not in data:
                    raise material_values.MaterialMismatch(f"Missing value for {name}")
                value = data[key]
                ref = _blob_value(value)
                if ref is not None:
                    value = _raw(self.load_blob, ref)
                material_values.point_port(port, port, value)
            except material_values.MaterialMismatch as error:
                self.j.add(self.j.root, "materialMismatch", Literal(f"{name}: {error}"))
                self.j.add(event, "portName", Literal(port.name))
                self.j.add(event, "portGraph", port.graph)
                if isinstance(port.node, NamedNode):
                    self.j.add(event, "port", port.node)
                return False
        return True

    def delivery(self, invocation, name, key, binding, conditions, evidence, projection=None):
        j = self.j
        record = _node(j.root.value, "delivery", key)
        _, artifact, origins = binding
        j.add(invocation, "returnedOutput", record)
        j.add(record, "invocation", invocation)
        j.add(record, "portName", Literal(name))
        j.add(record, "dataKey", Literal(key))
        j.add(record, "artifact", NamedNode(artifact))
        for origin in origins:
            j.add(record, "origin", NamedNode(origin))
        if projection is not None:
            j.add(record, "projection", projection)
        j.conditions(record, conditions)
        for check in evidence:
            j.add(record, "evidence", check)
            j.conditions(record, (v.value for v in j.values(check, "condition")))

    def returned(self, caller, invoke, token, mapping, event):
        j = self.j
        invocation = caller.invocation
        j.add(invocation, "returnedBy", event)
        declared = {v.value for v in self.p.values(invoke.component, n("provides"), invoke.revision)}
        nested = j.values(invocation, "parentInvocation")
        for local, key in mapping.items():
            if local not in token.deps.written or (
                local not in invoke.output_ports and local not in declared
            ):
                continue
            binding = token.binding(local)
            # Even an equal-value rewrite has new origins and needs its own check.
            tested = _node("tested", *binding)
            evidence = [check for check in j.values(invocation, "checkEvidence")
                        if tested in j.values(check, "testedBinding")]
            if nested:
                key = _node(invocation.value, "output", local).value
            conditions = token.deps.active().union(token.deps.values.get(local, ()))
            self.delivery(invocation, local, key, binding, conditions, evidence)

    def projected(self, token, state, event):
        j = self.j
        source = _node(j.root.value, "delivery", state.inputs["input"])
        invocation = j.one(source, "invocation", False)
        if invocation is None:
            return
        invoke = self.p.states[j.one(invocation, "state").value]
        port = invoke.output_ports.get(j.one(source, "portName").value)
        if not port:
            return
        key = state.outputs["output"]
        for node in self.p.values(invoke.component, n("outputPort"), invoke.revision):
            _, view = self.p.read_port(invoke.revision, node)
            if (view.rules.get("projectFrom") == port.node
                    and view.rules["pointer"].value == state.connection["pointer"]
                    and (not state.output_ports or state.output_ports["output"].name == view.name)):
                self.delivery(invocation, view.name, key, token.binding(key),
                              token.deps.values.get(key, ()), j.values(source, "evidence"), event)
                return

    def persist_value(self, value):
        if not isinstance(value, bytes):
            return value
        ref = _digest(value)
        if self.save_blob is None or self.save_blob(value) != ref:
            raise WorkflowError("Binary outputs require a digest-verified save_blob")
        return {"@id": BLOB + ref}

    def action_result(self, state, value, *, observed=False):
        if state.kind == "Check":
            if value is not None and type(value) is not bool:
                raise WorkflowError("Observed check result must be a boolean or null")
        else:
            if isinstance(value, dict) and not state.result_key:
                value = {key: self.persist_value(v) for key, v in value.items()}
            else:
                value = self.persist_value(value)
            outputs = _outputs(state, value)
            if observed:
                if state.runtime == "CWL12":
                    for iri in cwl.file_locations(value):
                        _raw(self.load_blob, _source(_iri(iri)))
                for v in outputs.values():
                    if (ref := _blob_value(v)) is not None:
                        _raw(self.load_blob, ref)
        return value

    def write_file(self, raw):
        return self.persist_value(raw)["@id"]

    def dispatch(self, s, values, event, tokens, key, step):
        """Commit intent plus budget before executing even the source's module body."""
        j = self.j
        t = tokens[key]
        pending = t.action is not None
        if pending:
            receipt = self.actions.receipt(event)
            if receipt:
                native = j.one(receipt, "nativeStatus", False)
                t.action = None
                return _value(j.one(receipt, "value")), native.value if native else None
            if j.values(event, "physicalUse") or not j.values(event, "keyedReplay"):
                raise _Pause("outcome_unknown", event.value)
        self.actions.check_budget(t.action)
        _runtime(s, j, event)

        def allow_replay():
            j.db.add(Quad(event, n("keyedReplay"), Literal(True), j.root))
            j.db.flush()

        with ExitStack() as stack:
            native = None
            if s.runtime == "CWL12":
                native = stack.enter_context(
                    cwl.prepare(
                        s.source,
                        s.resources,
                        {**s.parameters, **values},
                        partial(_raw, self.load_blob),
                        self.write_file,
                    )
                )
            if self.revoked():
                raise _Pause("recheck_required", t.action)
            self.actions.charge(event, t.action)
            resources.intent(j, event)
            t.action = event.value
            j.commit(tokens, step, "running")
            j.db.flush()
            try:
                native_status = None
                if native is not None:
                    value, native_status = native()
                else:
                    value = _call(
                        s,
                        values,
                        self.load_blob,
                        event.value,
                        on_keyed=allow_replay if s.idempotent else None,
                        require_key=pending,
                    )
                if native_status in (None, "success"):
                    value = self.action_result(s, value)
                self.actions.record(event, value, observed=False, native_status=native_status)
            except Exception as exc:
                raise _Pause("outcome_unknown", event.value) from exc
        t.action = None
        return value, native_status

    def observe(self, tokens, observation):
        if not isinstance(observation, dict) or set(observation) != {"action_key", "outputs"}:
            raise WorkflowError("observed_action requires action_key and outputs")
        action = _iri(observation["action_key"])
        result = observation["outputs"]
        receipt = self.actions.receipt(action)
        if receipt is not None:
            if self.j.one(receipt, "observed") != Literal(True) or self.j.one(
                receipt, "value"
            ) != _literal(result):
                raise WorkflowError("Conflicting observation for an action with a receipt")
            return
        token = next((t for t in tokens.values() if t.action == action.value), None)
        if token is None:
            raise WorkflowError("Observation does not identify a pending action in this execution")
        result = self.action_result(self.p.states[token.state], result, observed=True)
        self.actions.record(action, result, observed=True)

    def witness(self, state, event, tokens, branch):
        # A fork keeps its invocation frames on the suspended parent token.
        candidates = []
        caller = None
        while branch in tokens:
            for frame in reversed(tokens[branch].stack):
                caller = caller or frame
                for mapping, target in self.p.states[frame.state].coverage.items():
                    if state.claim in target.claims:
                        candidates.append((frame, mapping, target))
            branch = branch.rpartition("/")[0]
        if state.coverage:
            selected = []
            for ref, target in state.coverage.items():
                matches = [item for item in candidates if item[1] == ref]
                if not matches:
                    matches = [item for item in candidates if item[2] == target]
                if len(matches) != 1:
                    raise WorkflowError(f"Check coverage {ref} must identify one active mapping")
                selected.extend(matches)
        else:
            selected = candidates if len(candidates) == 1 else []
        for frame, mapping, _ in selected:
            self.j.add(event, "coverage", mapping)
            frame.witnesses.add(event)
        return selected or [(caller, None, None)]

    def subject(self, claim, invocation, bindings, invoke, mapping=None, scope=None):
        target = invoke.coverage[mapping] if mapping else invoke
        scope = scope or self.p.one(claim, "scope", False)
        return claim_proofs.Subject(
            claim.value,
            invocation.value,
            bindings,
            target.component.value if target else "",
            target.revision.value if target else "",
            invoke.implementation.value if invoke and invoke.implementation else "",
            invoke.implementation_graph.value if invoke and invoke.implementation_graph else "",
            mapping.value if mapping else "",
            scope.value if scope else "",
        )

    def observe_claim(self, state, event, tokens, branch, outcome, conditions):
        token = tokens[branch]
        inputs = state.inputs or {key: key for key in token.data}
        if not state.subject_ports <= inputs.keys():
            raise WorkflowError(f"Check inputs omit a subject port of {state.claim}")
        keys = (
            {inputs[k] for k in state.subject_ports}
            if state.subject_ports
            else set(inputs.values())
        )
        bindings = tuple(token.binding(k) for k in sorted(keys))
        independent = False
        if state.independent:
            # A reference has to be an actual separate input with pinned provenance.
            # Never subtract conditions by name: a control or reference may share it.
            reference = inputs.get("reference")
            origins = token.deps.origins.get(reference, frozenset())
            subject = token.deps.sources(keys)
            code = {
                BLOB + ref
                for ref in (
                    state.source,
                    *state.modules.values(),
                    *state.resources.values(),
                    *_blob_references(state.parameters),
                )
            }
            fixed = any(
                self.p.states[step.value].kind == "Data"
                for source in origins
                if not source.startswith(BLOB)
                for step in self.j.values(NamedNode(source), "state")
            )
            if (
                reference
                and reference not in keys
                and fixed
                and not state.external
                and subject.isdisjoint(origins | code)
            ):
                independent = True
                conditions = token.deps.active().union(
                    *(
                        token.deps.values.get(k, ())
                        for name, k in inputs.items()
                        if name not in state.subject_ports
                    )
                )
        step = NamedNode(token.state)
        scope = self.p.one(step, "scope", False)
        assessed = self.p.one(step, "assessesInvocation", False, graph=self.p.header)
        for frame, mapping, _ in self.witness(state, event, tokens, branch):
            invoke = self.p.states[frame.state] if frame else None
            invocation = frame.invocation if frame else self.j.root
            if assessed is not None:
                invoke = self.p.states[assessed.value]
                if frame or invoke.kind != "Invoke":
                    raise WorkflowError("An assessment must identify a completed invocation")
                invocation = _one(
                    {
                        q.subject
                        for q in self.j.db.quads_for_pattern(
                            None, n("state"), assessed, self.j.root
                        )
                        if self.j.values(q.subject, "actionKey")
                    },
                    assessed,
                    "invocation event",
                )
            subject = self.subject(state.claim, invocation, bindings, invoke, mapping, scope)
            claim_proofs.record(
                self.j,
                claim_proofs.Proof(
                    subject, event.value, outcome, conditions, state.premises, independent
                ),
            )

    def assess_coverage(self, invoke, caller, token, outputs, event):
        j = self.j
        witnessed = {}
        for instance in j.values(caller.invocation, "checkedInstance"):
            for mapping in j.values(instance, "coverage"):
                witnessed.setdefault((mapping, j.one(instance, "claim")), set()).add(instance)
        # Internal material can be consumed without ever becoming a public output.
        inputs = caller.deps.child(invoke.inputs)
        internal = set().union(*invoke.upstream.values())
        propagated = {}
        deliveries = {}
        for mapping, sources in invoke.upstream.items():
            target = invoke.coverage[mapping]
            j.add(event, "coverage", mapping)
            conditions = set(invoke.coverage_conditions.get(mapping, ()))
            for source in sources:
                conditions.update(propagated[source])
            for key in self.p.member_keys(invoke, mapping, "input"):
                conditions.update(inputs.values.get(key, ()))
            keys = self.p.member_keys(invoke, mapping, "output")
            exposed = keys.intersection(outputs)
            if not exposed and mapping not in internal:
                exposed = set(outputs)
            for key in keys | exposed:
                conditions.update(token.deps.values.get(key, ()))
            conditions.update(token.deps.active())
            propagated[mapping] = conditions.copy()
            for claim in target.claims:
                record = _node(event.value, mapping.value, claim.value)
                j.add(event, "coverageResult", record)
                j.add(record, "coverage", mapping)
                j.add(record, "claim", claim)
                if (mapping, claim) not in witnessed:
                    j.add(record, "unverified", claim)
                    limits = conditions | {mapping.value}
                    bindings = tuple(token.binding(k) for k in sorted(exposed))
                    subject = self.subject(claim, caller.invocation, bindings, invoke, mapping)
                    j.add(record, "claimInstance", claim_proofs.obligation(j, subject, limits))
                else:
                    limits = conditions.copy()
                    for instance in witnessed[mapping, claim]:
                        j.add(record, "claimInstance", instance)
                        j.conditions(instance, conditions)
                    for check in caller.witnesses:
                        if (
                            mapping in j.values(check, "coverage")
                            and j.one(check, "claim") == claim
                        ):
                            limits.update(c.value for c in j.values(check, "condition"))
                j.conditions(record, limits)
                propagated[mapping].update(limits)
            if propagated[mapping]:
                for key in exposed:
                    deliveries.setdefault(key, set()).update(propagated[mapping])
        for key, limits in deliveries.items():
            token.deps.write(key, limits)

    def advance(self, tokens, key, step):
        j = self.j
        t = tokens[key]
        s = self.p.states[t.state]
        t.deps.controls.pop(t.state, None)
        event = NamedNode(t.action) if t.action else self.event(t.state, key, step)
        target = s.edges.get("next")
        if s.kind == "Guard":
            t.deps.branch(s, t.data, s.converge)
            target = s.edges["then" if _guard(s, t.data) else "else"]
        elif s.kind == "Loop":
            count = t.loops.get(t.state, 0)
            if s.guard and count < s.iterations:
                t.deps.branch(s, t.data, target)
            if count < s.iterations and (not s.guard or _guard(s, t.data)):
                t.loops[t.state] = count + 1
                target = s.edges["body"]
            else:
                t.loops.pop(t.state, None)
        elif s.kind == "Invoke":
            for mapping in s.coverage:
                j.add(event, "coverage", mapping)
            if not self.materials_match(s.input_ports.items(), t.data, event, s.inputs):
                return "rejected"
            if not resources.acquire(j, self.p, t.state, event):
                return "rejected"
            local = _inputs(s, t.data).copy()
            if s.delegated_source and s.delegated_source not in _blob_references(local):
                raise WorkflowError("The delegated program differs from the pinned source")
            if parent := _caller(tokens, key):
                j.add(event, "parentInvocation", parent)
            for source in set(s.inputs.values() if s.inputs else t.data):
                j.add(event, "inputKey", Literal(source))
            t.stack.append(
                Frame(t.state, t.data, t.loops, t.passed, t.external, t.deps, invocation=event)
            )
            t.deps = t.deps.child(s.inputs)
            t.deps.guard("", s.conditions)
            t.external = t.external or bool(s.external) or resources.physical(self.p, t.state)
            t.data, t.loops, t.passed, target = local, {}, set(), s.edges["entry"]
        elif s.kind == "Final":
            if not t.stack:
                if not resources.deliver(j, self.p, event):
                    return "rejected"
                if not self.materials_match(self.p.result_ports, t.data, event):
                    return "rejected"
                claim_proofs.require_current(
                    j, j.root, {k: t.binding(k) for k in self.p.results if k in t.data}
                )
                if active := t.deps.active():
                    for name in self.p.results or t.data:
                        if name in t.data:
                            t.deps.write(name, active | t.deps.values.get(name, frozenset()))
                return "completed"
            caller = t.stack[-1]
            invoke = self.p.states[caller.state]
            if not self.materials_match(invoke.output_ports.items(), t.data, event):
                return "rejected"
            missing = invoke.required - t.passed
            if missing:
                for name in missing:
                    j.add(event, "missingCheck", NamedNode(name))
                return "rejected"
            resources.release(j, caller.state, event)
            t.stack.pop()
            outputs = _outputs(invoke, t.data)
            mapping = invoke.outputs or {k: k for k in outputs}
            claim_proofs.require_current(j, caller.invocation, {k: t.binding(k) for k in mapping})
            if invoke.coverage:
                self.assess_coverage(invoke, caller, t, mapping, event)
            self.returned(caller, invoke, t, mapping, event)
            active = t.deps.active()
            for local, dest in mapping.items():
                if invoke.outputs or invoke.inputs or local in t.deps.written:
                    caller.deps.write(
                        dest,
                        active | t.deps.values.get(local, frozenset()),
                        t.deps.origins.get(local, frozenset()),
                    )
                elif local in t.deps.values:
                    caller.deps.values[dest] = t.deps.values[local]
            checked = {
                j.one(node, "claim")
                for node in j.values(caller.invocation, "checkedInstance")
                if not j.values(node, "coverage")
            }
            # Assessment plans check the returned, renamed values in the caller.
            checked.update(
                self.p.states[q.subject.value].claim
                for q in self.p.quads.quads_for_object(NamedNode(caller.state))
                if q.predicate == n("assessesInvocation")
                and q.graph_name == self.p.header
                and q.subject.value in self.p.states
            )
            unknown = invoke.claims - checked
            if unknown:
                for claim in unknown:
                    j.add(event, "claim", claim)
                    ports = {_key(p) for p in self.p.values(claim, n("portName"))}
                    keys = sorted(set(mapping) & ports if ports else mapping)
                    bindings = tuple(t.binding(k) for k in keys)
                    subject = self.subject(claim, caller.invocation, bindings, invoke)
                    conditions = active.union(*(t.deps.values.get(k, ()) for k in keys))
                    claim_proofs.obligation(j, subject, conditions, optional=True)
                j.conditions(event, active.union(*(t.deps.values.get(k, ()) for k in mapping)))
            t.deps = caller.deps
            caller.data.update(outputs)
            t.passed.update(caller.passed)
            t.external = caller.external
            t.data, t.loops, target = caller.data, caller.loops, invoke.edges["next"]
        elif s.kind == "Fork":
            for i, branch in enumerate(s.branches):
                tokens[f"{key}/{i:08d}"] = Token(
                    branch, t.data.copy(), external=t.external, deps=t.deps.child()
                )
            t.joining, target = True, s.edges["join"]
        elif s.kind == "Join":
            if not t.joining:
                t.arrived = True
                return
            _merge(tokens, key)
        elif s.kind == "External":
            context = _inputs(s, t.data)
            self.actions.charge(event)
            request = _node(event.value, "request")
            t.request = request.value
            j.add(request, TYPE, n("Handoff"))
            j.add(request, "action", event)
            j.add(request, "state", NamedNode(t.state))
            j.add(request, "resultKey", Literal(s.result_key))
            j.add(request, "question", Literal(s.question))
            j.add(request, "context", _literal(context))
            j.conditions(request, t.deps.inputs(s))
            j.add(request, "acceptanceBasis", Literal(s.acceptance_basis))
            j.add(request, "onUnable", Literal(s.on_unable))
            for role in s.respondent_roles:
                j.add(request, "respondentRole", Literal(role))
            j.add(request, "portGraph", s.answer_port.graph)
            j.add(request, "portName", Literal(s.answer_port.name))
            j.add(request, "concept", NamedNode(s.answer_concept))
            if isinstance(s.answer_port.node, NamedNode):
                j.add(request, "answerPort", s.answer_port.node)
            j.artifacts(event, USED, context)
            j.add(event, GENERATED, request)
            return
        elif s.kind == "Data":
            raw = _raw(self.load_blob, s.source)
            iri = BLOB + s.source
            j.add(event, USED, NamedNode(iri))
            if s.media_type == "application/json" or s.media_type.endswith("+json"):
                value = json.loads(raw)
            else:
                value = {"@id": iri}
            j.artifacts(event, GENERATED, {s.result_key: value}, self.save_blob)
            t.data[s.result_key] = value
            t.deps.write(s.result_key, t.deps.active(), {event.value, iri})
        elif s.kind in {"Check", "Bound"}:
            values = _inputs(s, t.data)
            conditions = t.deps.inputs(s)
            j.conditions(event, conditions)
            j.artifacts(event, USED, values)
            if s.connection is not None:
                result = mappings.apply(values, s.connection)
                if not self.materials_match(s.output_ports.items(), result, event):
                    return "rejected"
            elif s.source:
                # Resolve all parameter blobs before creating an action intent. A
                # missing local model/resource must not leave a pending attempt.
                refs = {s.source, *s.modules.values(), *s.resources.values()}
                refs.update(_blob_references(s.parameters))
                refs.update(_blob_references(values))
                for ref in sorted(refs):
                    if t.action is None:
                        _raw(self.load_blob, ref)
                    j.add(event, USED, NamedNode(BLOB + ref))
                if s.runtime == "CWL12":
                    for iri in cwl.file_locations({**s.parameters, **values}):
                        j.add(event, USED, NamedNode(iri))
                external = s.external
                if s.delegated and s.kind == "Bound" and (caller := _caller(tokens, key)):
                    invoke = self.p.states[j.one(caller, "state").value]
                    if invoke.delegated_source and invoke.delegated_source in _blob_references(values):
                        external = False
                if s.runtime == "CWL12" or external or (s.kind == "Bound" and t.external):
                    result, native_status = self.dispatch(s, values, event, tokens, key, step)
                    if native_status not in (None, "success"):
                        j.add(j.root, "nativeStatus", Literal(native_status))
                        return "rejected"
                    if s.runtime == "CWL12":
                        for iri in cwl.file_locations(result):
                            j.add(event, GENERATED, NamedNode(iri))
                else:
                    _runtime(s, j, event)
                    result = _call(s, values, self.load_blob, event.value)
            else:
                result = _guard(s, values)
            if s.kind == "Check":
                if result is not None and type(result) is not bool:
                    raise WorkflowError("A check must return a boolean or None (unknown)")
                grade = 0 if result is None else 2
                evidence_kind = s.evidence_kind or "test"
                if s.min_grade > grade or (s.required_kind and s.required_kind != evidence_kind):
                    result = None
                j.add(event, TYPE, n("CheckEvidence"))
                j.add(event, "grade", Literal(grade))
                j.add(event, "evidenceKind", Literal(evidence_kind))
                outcome = {True: "pass", False: "fail", None: "unknown"}[result]
                if s.claim is not None:
                    j.add(event, "claim", s.claim)
                    j.add(event, USED, s.checker)
                    self.observe_claim(s, event, tokens, key, outcome, conditions)
                for basis in s.evidence:
                    j.add(event, USED, basis)
                j.add(event, "outcome", Literal(outcome))
                if result is not None:
                    j.add(event, "passed", Literal(result))
                if result is not True:
                    return "rejected"
                if invocation := _caller(tokens, key):
                    j.add(invocation, "checkEvidence", event)
                    names = [s.guard[0]] if s.guard else s.subject_ports or values
                    for name in names:
                        j.add(event, "testedBinding", _node("tested", *t.binding(s.inputs.get(name, name))))
                t.passed.add(t.state)
            else:
                outputs = _outputs(s, result)
                outputs = {port: self.persist_value(value) for port, value in outputs.items()}
                j.artifacts(event, GENERATED, outputs, self.save_blob)
                origins = t.deps.sources(s.inputs.values() if s.inputs else t.data) | {event.value}
                if s.source:
                    origins |= {BLOB + ref for ref in refs}
                t.data.update(outputs)
                for name in outputs:
                    t.deps.write(name, conditions, origins)
                if s.connection and "pointer" in s.connection and not _caller(tokens, key):
                    self.projected(t, s, event)
        t.state = target

    def answer(self, tokens, answer, status):
        answer = _answer(answer)
        j = self.j
        request = _iri(answer["request"])
        if Quad(request, TYPE, n("Handoff"), j.root) not in j.db:
            raise WorkflowError("Answer does not identify a request in this execution")
        action = j.one(request, "action")
        receipt = self.actions.receipt(action)
        payload = _literal(answer)
        if receipt is not None:
            if j.one(receipt, "value") != payload:
                raise WorkflowError("Conflicting replay of an answered request")
            return None
        if status in {"completed", "rejected"}:
            raise WorkflowError("Cannot answer a terminal execution")
        for key, t in tokens.items():
            if t.request != request.value:
                continue
            s = self.p.states[t.state]
            if answer["role"] not in s.respondent_roles:
                raise WorkflowError("Respondent role is not permitted for this request")
            if "value" in answer:
                value = answer["value"]
                ref = _blob_value(value)
                material_values.point_port(
                    s.answer_port, s.answer_port, _raw(self.load_blob, ref) if ref else value
                )
            t.request = None
            event = self.event(t.state, key, request.value)
            j.add(event, USED, request)
            j.add(action, "receipt", event)
            j.add(event, TYPE, n("ActionReceipt"))
            j.add(event, "value", payload)
            j.add(event, "observed", Literal(False))
            j.add(event, "respondent", _iri(answer["respondent"]))
            j.add(event, "respondentRole", Literal(answer["role"]))
            j.add(event, "basis", Literal(answer["basis"]))
            if "unable" in answer:
                j.add(event, "unable", Literal(answer["unable"]))
                return "rejected" if s.on_unable == "reject" else "running"
            conditions = t.deps.inputs(s).union(answer["conditions"])
            if answer["role"] == "ai":
                conditions |= {request.value}
            j.conditions(event, conditions)
            t.deps.write(
                s.result_key, conditions, t.deps.sources(s.inputs.values()) | {event.value}
            )
            t.data[s.result_key] = deepcopy(value)
            j.artifacts(event, GENERATED, {s.result_key: value}, self.save_blob)
            t.state = s.edges["next"]
            return "running"
        raise WorkflowError("Answer does not identify an outstanding request")

    def inherit(self, plan, root):
        from .history import check_mode, deliveries

        j, p = self.j, self.p
        prior_plan = p.one(plan, "previousStagePlan", False, graph=p.header)
        if p.previous is not None:
            prior = Journal(j.db, p.previous)
            prior.completed(prior_plan or prior.one(p.previous, "executesPlan"))
            j.add(j.root, USED, p.previous)
        simulation = p.one(plan, "simulation", False, graph=p.header) == Literal(True)
        history = {}
        for key, (source, original) in p.stage_sources.items():
            if source not in history:
                history[source] = deliveries(j.db, source, read=self.load_blob, include_finals=True)
                j.add(j.root, USED, source)
            item = history[source].get(original)
            if not item or key not in root.data or _json(item["value"]) != _json(root.data[key]):
                raise WorkflowError(f"Inherited data differs from execution at {key}")
            check_mode(item, simulation)
            if item["conditions"]:
                root.deps.values[key] = frozenset(item["conditions"])
            root.deps.origins[key] = frozenset(item["origins"]) | {source.value}
            binding = _node(j.root.value, "inherited", key)
            j.add(j.root, "inherited", binding)
            j.add(binding, "dataKey", Literal(key))
            j.add(binding, "fromExecution", source)
            j.add(binding, "fromKey", NamedNode(original))
            j.conditions(binding, item["conditions"])
            j.add(binding, "simulation", Literal(item["simulation"]))
            if event := item.get("source_event"):
                j.add(binding, "invocation", NamedNode(event))
                j.add(binding, "artifact", NamedNode(item["artifact"]))
                j.add(binding, "sourceJudgment", NamedNode(item["judgment"]))
                for check in item["evidence"]:
                    j.add(binding, "evidence", NamedNode(check))
                if "dependencies" in item:
                    j.add(binding, "inputDependencies", _literal(item["dependencies"]))
                    for graph in item["dependency_graphs"]:
                        j.add(binding, "usesGraph", NamedNode(graph))
                    for concept in item["default_for"]:
                        j.add(binding, "defaultFor", NamedNode(concept))

    def inherited_evidence(self, root, judgment):
        """Only unchanged, individually witnessed results can pass without a new check."""
        j = self.j
        supported = {}
        for binding in j.values(j.root, "inherited"):
            key = j.one(binding, "dataKey").value
            if (key not in self.p.results or key in root.deps.written or root.deps.values.get(key)
                    or j.values(binding, "condition") or not j.values(binding, "invocation")):
                continue
            checks = j.values(binding, "evidence")
            if checks and j.one(binding, "artifact").value == root.binding(key)[1]:
                supported[key] = binding
        if not supported or supported.keys() != self.p.results:
            return False
        for binding in supported.values():
            j.add(judgment, "inheritedEvidence", binding)
        return True

    def finish(self, status, root):
        from .history import index_returns

        j = self.j
        evidence = {
            q.subject for q in j.db.quads_for_pattern(None, TYPE, n("CheckEvidence"), j.root)
        }
        evidence.update(s for s, p, o in j.facts if p == TYPE and o == n("CheckEvidence"))
        passed = {
            q.subject for q in j.db.quads_for_pattern(None, n("passed"), Literal(True), j.root)
        }
        checked = {j.one(e, "state").value for e in passed}
        missing = self.p.required - checked
        missing.update(o.value for _, p, o in j.facts if p == n("missingCheck"))
        if missing and status == "completed":
            status = "rejected"
        resources.close(j, status)
        judgment = _node(j.root.value, "judgment")
        j.add(j.root, "judgment", judgment)
        j.add(judgment, TYPE, n("Judgment"))
        for e in evidence:
            j.add(judgment, "evidence", e)
        for m in missing:
            j.add(judgment, "missingCheck", NamedNode(m))
        decisions = claim_proofs.judge(j, judgment, self.p.acceptance)
        gaps = self.p.values(self.p.header, n("unverified"), self.p.header)
        gaps.update(q.object for q in j.db.quads_for_pattern(None, n("unverified"), None, j.root))
        gaps.update(o for _, pred, o in j.facts if pred == n("unverified"))
        limits = set(self.p.conditions)
        for subject, decision in decisions.items():
            if self.p.acceptance and subject.claim not in self.p.acceptance:
                continue
            if decision.verdict not in ("pass", "conditional"):
                gaps.add(NamedNode(subject.claim))
            limits.update(decision.conditions)
        if not self.p.acceptance:
            limits.update(c.value for e in evidence for c in j.values(e, "condition"))
            limits.update(
                c.value for e, pred, c in j.facts if pred == n("condition") and e in evidence
            )
            limits.update(c for cs in j.claim_conditions().values() for c in cs)
            for key in self.p.results or root.data:
                limits.update(root.deps.values.get(key, ()))
        for gap in gaps:
            j.add(judgment, "unverified", gap)
        j.conditions(judgment, limits)
        decision = inquiry.evaluate(self.p, j, root, judgment, status, read=self.load_blob)
        index_returns(j, self.p)
        answer = decision["accepted"] if decision is not None else None
        if status == "rejected" or answer is False:
            j.add(judgment, "accepted", Literal(False))
        elif not gaps and not limits and (decision is None or answer is True):
            if evidence or (answer is True and not self.p.results) or self.inherited_evidence(root, judgment):
                j.add(judgment, "accepted", Literal(True))
        return status


def run(
    dataset: Store,
    plan_iri,
    execution_iri,
    *,
    answer=None,
    load_blob=None,
    inputs=None,
    max_steps=1000,
    save_blob=None,
    max_actions=None,
    deadline=None,
    observed_action=None,
    revoked=None,
):
    """Run/resume an immutable plan in a PyOxigraph Store, returning a JSON-compatible dict.

    inputs is the initial data object. Retries may omit it or repeat it exactly.
    load_blob('sha256:...') returns bytes. Optional save_blob(bytes) returns that digest.
    An attributed handoff answer can be replayed with its full basis and conditions.
    max_steps is a cumulative ceiling, which can be raised on a subsequent call.
    max_actions bounds external dispatch attempts and handoffs (default 1000).
    deadline is an absolute ISO-8601 timestamp with timezone for starting them.
    These bounds persist across resumes. An interrupted action with no receipt
    can be reconciled with observed_action={'action_key': iri, 'outputs': result}.
    The result includes execution, plan, steps, data, status and accepted. Status
    is waiting (with request and requests), limit, recheck_required, completed or rejected.
    revoked accepts a bool or a zero-argument bool callback. A recheck_required
    checkpoint stays paused until an explicit check clears it. Answers and already
    received action results are durable even while the execution is paused.
    accepted is null until the workflow has a judgment based on checks.
    """
    plan, execution = _iri(plan_iri), _iri(execution_iri)
    if type(max_steps) is not int or max_steps < 1:
        raise WorkflowError("max_steps must be a positive integer")
    if inputs is not None and not isinstance(inputs, dict):
        raise WorkflowError("inputs must be an object")
    with _EXECUTION_LOCKS[hash(execution) % len(_EXECUTION_LOCKS)], resources.guard(dataset, plan):
        p = Program(dataset, plan, execution)
        fingerprint = p.fingerprint()
        from .assessment import rules_digest
        from .history import check_sources

        rules = Literal(rules_digest())
        j = Journal(dataset, execution)
        if not j.head or inputs is not None:
            inputs = context.inputs(dataset, plan, inputs)
        actions = Actions(j, max_actions, deadline)
        if revoked is not None and type(revoked) is not bool and not callable(revoked):
            raise WorkflowError("revoked must be a boolean or callable")
        sticky = j.head is not None and j.one(j.head, "status") == Literal("recheck_required")

        def is_revoked():
            if revoked is None:
                return sticky
            result = revoked() if callable(revoked) else revoked
            if type(result) is not bool:
                raise WorkflowError("revoked must return a boolean")
            return result

        machine = Machine(j, p, load_blob, save_blob, actions, is_revoked)
        if j.head:
            if (
                j.one(execution, "executesPlan") != plan
                or j.one(execution, "revision").value != fingerprint
                or j.one(execution, "rulesDigest", False) != rules
            ):
                raise WorkflowError("Execution is pinned to a different plan revision")
            if inputs is not None and j.one(execution, "initialData") != _literal(inputs):
                raise WorkflowError("Execution already has different initial inputs")
            steps = int(j.one(j.head, "steps").value)
            tokens = j.tokens()
            status = j.one(j.head, "status").value
        else:
            if dataset.contains_named_graph(execution):
                raise WorkflowError("Execution graph already exists")
            if answer is not None or observed_action is not None:
                raise WorkflowError("A new execution has no outstanding request")
            j.add(execution, TYPE, n("WorkflowRun"))
            j.add(execution, "executesPlan", plan)
            j.add(execution, "revision", Literal(fingerprint))
            j.add(execution, "rulesDigest", rules)
            simulation = p.one(plan, "simulation", False, graph=p.header) == Literal(True)
            goal_graph = p.one(plan, "goalGraph", False, graph=p.header)
            if goal_graph and any(dataset.quads_for_pattern(None, n("inputValues"), None, goal_graph)):
                check_sources(dataset, context.for_plan(dataset, plan), simulation)
            j.add(execution, "simulation", Literal(simulation))
            j.add(execution, "initialData", _literal(inputs or {}))
            for graph in p.graphs:
                j.add(execution, "usesGraph", graph)
            tokens = {"root": Token(p.entry, json.loads(_json(inputs or {})), external=p.external)}
            tokens["root"].deps.guard("", p.conditions)
            steps, status = 0, "running"
            if not machine.materials_match(p.initial_ports, tokens["root"].data, execution):
                status = machine.finish("rejected", tokens["root"])
            elif p.previous is not None or p.stage_sources:
                machine.inherit(plan, tokens["root"])
            j.commit(tokens, steps, status)

        if observed_action is not None:
            if answer is not None:
                raise WorkflowError("Supply one handoff answer or one observed action")
            machine.observe(tokens, observed_action)
        if answer is not None and (outcome := machine.answer(tokens, answer, status)):
            if outcome == "rejected":
                status = machine.finish(outcome, tokens["root"])
            else:
                status = "recheck_required" if is_revoked() else "running"
            j.commit(tokens, steps, status, status if status == "recheck_required" else None)
        reason = None
        unresolved = None
        while status not in {"completed", "rejected"}:
            key = _runnable(tokens)
            paused = is_revoked()
            pending = tokens[key].action if key is not None else None
            received = pending is not None and actions.receipt(NamedNode(pending)) is not None
            if paused and not received:
                reason = "recheck_required"
                if status != reason:
                    j.commit(tokens, steps, reason, reason)
                status, unresolved = reason, pending
                break
            if key is None or (steps >= max_steps and not (paused and received)):
                stop = "waiting" if key is None else "limit"
                if status != stop or j.values(j.head, "reason"):
                    j.commit(tokens, steps, stop)
                status = stop
                if key is not None and tokens[key].action:
                    pending = tokens[key].action
                    if actions.receipt(NamedNode(pending)) is None:
                        unresolved = pending
                break
            try:
                status = machine.advance(tokens, key, steps) or "running"
            except _Pause as pause:
                reason, unresolved = pause.reason, pause.action
                status = {"outcome_unknown": "waiting", "recheck_required": "recheck_required"}.get(
                    reason, "limit"
                )
                j.facts.clear()
                if j.one(j.head, "reason", False) != Literal(reason):
                    j.commit(tokens, steps, status, reason)
                break
            steps += 1
            if status in {"completed", "rejected"}:
                status = machine.finish(status, tokens["root"])
            if paused and status == "running":
                status = "recheck_required"
                j.commit(tokens, steps, status, status)
            else:
                j.commit(tokens, steps, status)

        result = {
            "execution": execution.value,
            "plan": plan.value,
            "status": status,
            "steps": steps,
            "data": tokens["root"].data,
            "accepted": None,
            "actions_used": actions.count,
        }
        judgment = j.one(execution, "judgment", False)
        if judgment is not None:
            result["judgment"] = judgment.value
            result["claim_results"] = claim_proofs.report(j, judgment)
            result.update(inquiry.report(j, judgment) or {})
            if conditions := j.values(judgment, "condition"):
                result["conditions"] = sorted(c.value for c in conditions)
            if gaps := j.values(judgment, "unverified"):
                result["unverified"] = sorted(item.value for item in gaps)
            accepted = j.one(judgment, "accepted", False)
            if accepted is not None:
                result["accepted"] = _value(accepted)
        result["output_conditions"] = {
            k: sorted(v)
            for k, v in tokens["root"].deps.values.items()
            if not p.results or k in p.results
        }
        result["claim_conditions"] = {k: sorted(v) for k, v in j.claim_conditions(judgment).items()}
        native = j.one(execution, "nativeStatus", False)
        if native is not None:
            result["native_status"] = native.value
        mismatch = j.one(execution, "materialMismatch", False)
        if mismatch is not None:
            result["material_mismatch"] = mismatch.value
        requests = [t.request for _, t in sorted(tokens.items()) if t.request]
        if requests:
            result["handoffs"] = sorted(
                (_handoff(j, t, p.states[t.state]) for t in tokens.values() if t.request),
                key=lambda item: item["request"],
            )
        conflict = j.one(execution, "resourceConflict", False)
        if conflict or reason:
            result["reason"] = conflict.value if conflict else reason
        if unresolved:
            result["action_key"] = unresolved
            requests.insert(0, unresolved)
        if requests and status in {"waiting", "limit", "recheck_required"}:
            result.update(request=requests[0], requests=requests)
        return result


def completed_frame(dataset, execution_iri, plan_iri, *, individual=False):
    execution, plan = _iri(execution_iri), _iri(plan_iri)
    journal = Journal(dataset, execution)
    root = journal.completed(plan, individual=individual)
    program = Program(dataset, plan, execution)
    fingerprint = Literal(program.fingerprint())
    if journal.one(execution, "revision") != fingerprint:
        raise WorkflowError("Execution is pinned to a different plan revision")
    return journal, program, root


def completed_outputs(dataset: Store, execution_iri, plan_iri, *, load_blob=None):
    """Read completed deliveries with their own conditions, preserving pinned blob IRIs."""
    _, program, root = completed_frame(dataset, execution_iri, plan_iri)
    return result_bindings(_iri(plan_iri), program, root, load_blob)


def result_bindings(plan, program, root, load_blob):
    data = root.data
    result = {}
    for binding in sorted(program.values(plan, n("resultBinding"), program.header), key=str):
        required = _iri(program.one(binding, "concept", graph=program.header)).value
        key = _iri(program.one(binding, "dataKey", graph=program.header)).value
        if key not in data:
            raise WorkflowError(f"Completed execution is missing output {key!r}")
        value = data[key]
        concept = program.one(binding, "actualConcept", False, graph=program.header)
        actual = concept.value if concept else key
        port = program.bound_port(binding, actual)
        if port is not None:
            ref = _blob_value(value)
            decoded = _raw(load_blob, ref) if ref else value
            material_values.point_port(port, port, decoded)
        resource = program.one(binding, "resource", False, graph=program.header)
        material = program.one(binding, "material", False, graph=program.header)
        item = {
            "value": value,
            "conditions": sorted(root.deps.values.get(key, ())),
            "data_key": key,
            "actual_concept": actual,
            "required_concept": required,
            "source_port": port,
            "resource": resource.value if resource is not None else None,
            "material": material.value if material is not None else None,
        }
        if key in result and any(
            result[key][k] != item[k] for k in ("source_port", "resource", "material")
        ):
            raise WorkflowError(f"Conflicting result bindings for {key}")
        result.setdefault(key, item)
    return result
