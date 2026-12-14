"""Publication dispositions and reverse lookup of pinned graph revisions.

disposition writes an immutable event graph and advances its publication's head
in one Store update. It returns (event Dataset, JSON-compatible receipt).
Sequence numbers are local to each publication. Replaying a request returns
its original receipt, including after a subsequent change of state.

impact returns a shortest dependency path to each affected graph and the direct
edges for reconstructing other paths. Usage counts distinct execution IRIs
that pinned the revision, including unfinished executions. OWL imports resolve
by unambiguous graph, ontology, or version IRI. A run attached to a
qualification assessment is counted separately from ordinary project runs.
"""

from collections import Counter, deque
from hashlib import sha256

from pyoxigraph import Dataset, Literal, NamedNode, Quad, Store

from .graph_workspace import ABSENT, DIGEST, KIND, PROJECT, REGISTRY, fingerprint
from .ontology import ImportIndex, OWL_IMPORTS, OWL_ONTOLOGY, OWL_VERSION_IRI
from .rdf import NOEMA, RDF_TYPE


_LEDGER = NamedNode("urn:noema:graph:dispositions")
_STATES = {"active", "unavailable", "withdrawn"}
_USED = NamedNode("http://www.w3.org/ns/prov#used")


def _n(local):
    return NamedNode(NOEMA + local)


def _iri(value):
    if isinstance(value, NamedNode):
        return value
    if not isinstance(value, str):
        raise ValueError("Expected a graph or request IRI")
    return NamedNode(value)


def _event(dataset, node):
    quads = Dataset(dataset.quads_for_pattern(None, None, None, node))
    fields = {q.predicate: q.object for q in quads if q.subject == node}
    if fields.get(RDF_TYPE) != _n("Disposition"):
        raise ValueError(f"Invalid disposition event {node}")
    result = {
        "event": node.value,
        "graph": fields[_n("publication")].value,
        "state": fields[_n("state")].value.removeprefix(NOEMA),
        "reason": fields[_n("reason")].value,
        "request": fields[_n("request")].value,
        "sequence": int(fields[_n("sequence")].value),
    }
    previous = fields.get(_n("previous"))
    return quads, result, previous


def _revision_ledger(dataset, graph):
    marker = next(dataset.quads_for_pattern(graph, DIGEST, None, REGISTRY), None)
    digest = (
        marker.object.value
        if marker
        else fingerprint(dataset.quads_for_pattern(None, None, None, graph))
    )
    return NamedNode(_LEDGER.value + ":" + digest)


def sync_dispositions(dataset, workspace):
    """Project only exact local revisions from the workspace-wide event log."""
    directory = workspace / "dispositions"
    if not directory.exists():
        return
    log = Store(directory)
    head = _n("currentDisposition")
    for row in log.quads_for_pattern(None, head, None, None):
        graph, event = row.subject, row.object
        if not any(dataset.quads_for_pattern(graph, KIND, None, REGISTRY)):
            continue
        if row.graph_name != _revision_ledger(dataset, graph):
            continue
        link = Quad(graph, head, event, _LEDGER)
        if link in dataset:
            continue
        pending = [link]
        while event is not None and not dataset.contains_named_graph(event):
            quads, _, event = _event(log, event)
            pending.extend(quads)
        for prior in list(dataset.quads_for_pattern(graph, head, None, _LEDGER)):
            dataset.remove(prior)
        dataset.extend(pending)


def disposition(dataset: Store, graph, state, reason, request_iri, *, workspace=None):
    """Record active, unavailable, or withdrawn for a registered graph revision."""
    graph, request = _iri(graph), _iri(request_iri)
    if not isinstance(state, str) or state not in _STATES:
        raise ValueError("Expected active, unavailable, or withdrawn")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A disposition needs a nonempty reason")
    if not any(dataset.quads_for_pattern(graph, KIND, None, REGISTRY)):
        raise ValueError(f"Unknown publication {graph.value}")
    ledger = _revision_ledger(dataset, graph) if workspace else _LEDGER
    log = Store(workspace / "dispositions") if workspace else dataset
    node = NamedNode("urn:noema:graph:disposition:" + sha256(request.value.encode()).hexdigest())
    head = _n("currentDisposition")
    sequence = _n("sequence")
    # RDF term serialization also quotes the free-text reason for SPARQL.
    # The absent-event guard and the head read are inside the write transaction.
    log.update(f"""
        DELETE {{ GRAPH {ledger} {{ {graph} {head} ?prior }} }}
        INSERT {{
            GRAPH {ledger} {{ {graph} {head} {node} }}
            GRAPH {node} {{
                {node} a {_n("Disposition")} ; {_n("publication")} {graph} ;
                    {_n("ledger")} {ledger} ;
                    {_n("request")} {request} ; {_n("state")} {_n(state)} ;
                    {_n("reason")} {Literal(reason)} ; {sequence} ?next ;
                    {_n("previous")} ?prior .
            }}
        }}
        WHERE {{
            FILTER NOT EXISTS {{ GRAPH {node} {{ ?s ?p ?o }} }}
            OPTIONAL {{
                GRAPH {ledger} {{ {graph} {head} ?prior }}
                GRAPH ?prior {{ ?prior {sequence} ?seq }}
            }}
            BIND(COALESCE(?seq, 0) + 1 AS ?next)
        }}
    """)
    quads, receipt, _ = _event(log, node)
    if Quad(node, _n("ledger"), ledger, node) not in quads or (
        receipt["graph"],
        receipt["state"],
        receipt["reason"],
        receipt["request"],
    ) != (
        graph.value,
        state,
        reason,
        request.value,
    ):
        raise ValueError(
            f"Disposition request already used with different arguments: {request.value}"
        )
    return quads, receipt


def _heads(dataset):
    rows = dataset.query(f"""
        SELECT ?graph ?event ?state WHERE {{
            GRAPH {_LEDGER} {{ ?graph {_n("currentDisposition")} ?event }}
            GRAPH ?event {{ ?event {_n("state")} ?state }}
        }}
    """)
    return {row["graph"]: (row["event"], row["state"]) for row in rows}


def comparison_nodes(dataset, plan):
    """Candidate descriptions survive export but do not pin unselected revisions."""

    def objects(subject, prop):
        return {q.object for q in dataset.quads_for_pattern(subject, _n(prop), None, plan)}

    def with_wires(choices):
        return choices | {wire for choice in choices for wire in objects(choice, "connection")}

    candidates = objects(plan, "candidate") | objects(plan, "partialCandidate")
    return with_wires(candidates) - with_wires(objects(plan, "selected"))


class _GraphUses:
    """Look up only adjacent revisions, then check whether the edge is authoritative."""

    declaration_pins = {_n(p) for p in (
        "usesGraph", "componentGraph", "implementationGraph", "shapesGraph", "portGraph",
        "requiredGraph", "fromExecution",
    )}
    stage_pins = {_n(p) for p in ("rootGoalGraph", "previousExecution", "previousStagePlan")}
    pins = declaration_pins | stage_pins | {_n(p) for p in ("executesPlan", "goalGraph", "semanticBasis")}

    def __init__(self, dataset):
        self.dataset = dataset
        self.kinds = {}
        self.published = set()
        self.assessed_runs = set()
        self._providers = {}
        self._users = {}

    def kind(self, graph):
        if graph in self.kinds:
            return self.kinds[graph]
        marker = next(self.dataset.quads_for_pattern(graph, KIND, None, REGISTRY), None)
        if marker:
            self.published.add(graph)
            self.kinds[graph] = marker.object.value
            return marker.object.value
        for term, kind in (
            ("Plan", "plan"),
            ("WorkflowRun", "execution"),
            ("Assessment", "assessment"),
            ("ReasoningResult", "reasoning"),
            ("Receipt", "receipt"),
        ):
            if Quad(graph, RDF_TYPE, _n(term), graph) in self.dataset:
                self.kinds[graph] = kind
                return kind
        self.kinds[graph] = None

    def providers(self, graph):
        if graph in self._providers:
            return self._providers[graph]
        dataset = self.dataset
        kind = self.kind(graph)
        if not kind:
            return set()
        pins = set()
        for predicate in self.pins:
            for q in dataset.quads_for_pattern(None, predicate, None, graph):
                # A goal may name a prior output. The checked binding records
                # exactly which declarations support that output.
                if kind == "goal" and predicate == _n("fromExecution") and any(
                    dataset.quads_for_pattern(q.subject, _n("fromKey"), None, graph)
                ):
                    pins.update(self._delivery_pins(graph, q.subject, q.object))
                    continue
                if (
                    q.subject == graph
                    or (
                        kind in {"knowledge", "model", "ontology", "goal"}
                        and predicate in self.declaration_pins
                    )
                    or (
                        kind == "goal"
                        and predicate in self.stage_pins
                        and Quad(q.subject, RDF_TYPE, _n("Goal"), q.graph_name) in dataset
                    )
                ):
                    pins.add(q.object)
        if kind == "plan":
            pins.update(self._selected_pins(dataset, graph))
        elif kind == "assessment":
            for q in dataset.quads_for_pattern(graph, _USED, None, graph):
                if isinstance(q.object, NamedNode) and self.kind(q.object) == "execution":
                    self.assessed_runs.add(q.object)
                    pins.add(q.object)
        if kind in {"knowledge", "model", "ontology", "goal"}:
            for q in dataset.quads_for_pattern(None, OWL_IMPORTS, None, graph):
                owners = self._owners(q.object)
                if len(owners) == 1:
                    pins.add(NamedNode(owners[0]))
        self._providers[graph] = {p for p in pins if isinstance(p, NamedNode) and p != graph}
        return self._providers[graph]

    def _delivery_pins(self, goal, port, execution):
        lookup = self.dataset.quads_for_pattern
        for q in lookup(None, _n("goalGraph"), goal, None):
            plan = q.graph_name
            if q.subject != plan or self.kind(plan) != "plan":
                continue
            for binding in lookup(plan, _n("stageInput"), None, plan):
                if Quad(binding.object, _n("fromExecution"), execution, plan) not in self.dataset:
                    continue
                if any(Quad(port, _n("fromKey"), key.object, goal) in self.dataset
                       for key in lookup(binding.object, _n("fromKey"), None, plan)):
                    yield from (r.object for r in lookup(binding.object, _n("usesGraph"), None, plan))

    def _owners(self, alias):
        if not isinstance(alias, NamedNode):
            return ()
        candidates = {alias}
        candidates.update(q.graph_name for q in self.dataset.quads_for_pattern(alias, RDF_TYPE, OWL_ONTOLOGY, None))
        candidates.update(q.graph_name for q in self.dataset.quads_for_pattern(None, OWL_VERSION_IRI, alias, None))
        sources = {g for g in candidates if isinstance(g, NamedNode) and (
            self.kind(g) in {"knowledge", "model", "ontology", "goal"}
            or g.value.startswith("urn:noema:ontology:")
        )}
        return ImportIndex(self.dataset, sources).resolve(alias)

    def users(self, graph):
        if graph in self._users:
            return self._users[graph]
        lookup = self.dataset.quads_for_pattern
        candidates = {q.graph_name for q in lookup(None, None, graph, None)}
        for plan in tuple(candidates):
            if isinstance(plan, NamedNode) and self.kind(plan) == "plan":
                candidates.update(q.object for q in lookup(plan, _n("goalGraph"), None, plan))
        for header in lookup(None, RDF_TYPE, OWL_ONTOLOGY, graph):
            aliases = {header.subject, *(q.object for q in lookup(header.subject, OWL_VERSION_IRI, None, graph))}
            for alias in aliases:
                candidates.update(q.graph_name for q in lookup(None, OWL_IMPORTS, alias, None))
        self._users[graph] = {g for g in candidates if isinstance(g, NamedNode)
                              and g != REGISTRY and graph in self.providers(g)}
        return self._users[graph]

    def _selected_pins(self, dataset, plan):
        # Reachable Invoke states, including those nested in local bindings,
        # may declare a revision more narrowly than the plan header.
        rows = dataset.query(f"""
            PREFIX n: <{NOEMA}>
            SELECT DISTINCT ?pin WHERE {{
                GRAPH {plan} {{
                    {{ {plan} n:evidenceGraph|n:selected/n:usesGraph ?pin }}
                    UNION {{ {plan} (n:stageInput|n:proofSource)/n:usesGraph ?pin }}
                    UNION {{ {plan} (n:stageInput|n:proofSource) ?source .
                             ?source n:fromExecution ?pin .
                             FILTER NOT EXISTS {{ ?source n:usesGraph ?revision }} }}
                    UNION {{ {plan} n:selected/n:connection/n:usesGraph ?pin }}
                    UNION {{ {plan} n:evidenceDecision/(n:assessmentGraph|n:requirementGraph) ?pin }}
                    UNION {{
                        {plan} n:entry/(n:next|n:then|n:else|n:body|n:branch|n:join|n:invokes/n:entry)* ?call .
                        ?call a n:Invoke .
                        {{ ?call n:usesGraph ?pin }}
                        UNION {{
                            ?call n:invokes ?binding .
                            ?binding a n:ImplementationBinding ; n:componentGraph|n:implementationGraph ?pin
                        }}
                    }}
                }}
            }}
        """)
        return {row["pin"] for row in rows}


def _closure(edges, roots):
    """One deterministic shortest path via predecessor pointers."""
    parents = dict.fromkeys(roots)
    pending = deque(sorted(parents, key=str))
    while pending:
        provider = pending.popleft()
        for user in sorted(edges(provider), key=str):
            if user not in parents:
                parents[user] = provider
                pending.append(user)
    return parents


def _path_to_root(parents, node):
    path = []
    while node is not None:
        path.append(node.value)
        node = parents[node]
    return path


def _inactive_roots(dataset):
    roots = {source for source, (_, state) in _heads(dataset).items() if state != _n("active")}
    roots.update(
        q.object
        for q in dataset.quads_for_pattern(REGISTRY, ABSENT, None, REGISTRY)
        if Quad(REGISTRY, PROJECT, q.object, REGISTRY) not in dataset
    )
    return roots


def unavailable_graphs(dataset: Store) -> set[str]:
    """All currently affected graph IRIs, including executions used by later stages."""
    roots = _inactive_roots(dataset)
    if not roots:
        return set()
    return {g.value for g in _closure(_GraphUses(dataset).users, roots)}


def unavailable(dataset: Store) -> set[str]:
    """Published revisions and plans with a current inactive prerequisite."""
    affected = unavailable_graphs(dataset)
    return {g for g in affected if any(dataset.quads_for_pattern(NamedNode(g), KIND, None, REGISTRY))}


def revoked_prerequisites(dataset: Store, graph) -> set[str]:
    """Explicitly inactive roots of this graph's transitive dependencies, including itself."""
    target = _iri(graph)
    if not dataset.contains_named_graph(target):
        raise ValueError(f"Unknown graph {target.value}")
    roots = _inactive_roots(dataset)
    if not roots:
        return set()
    providers = _GraphUses(dataset).providers
    return {g.value for g in roots.intersection(_closure(providers, [target]))}


def _object(dataset, graph, subject, predicate):
    row = next(dataset.quads_for_pattern(subject, _n(predicate), None, graph), None)
    return row.object if row else None


def impact(dataset: Store, graph):
    """Explain direct and transitive users of a named graph without changing the store."""
    target = _iri(graph)
    if not dataset.contains_named_graph(target):
        raise ValueError(f"Unknown graph {target.value}")
    uses = _GraphUses(dataset)
    parents = _closure(uses.users, [target])
    affected = sorted(parents.keys() - {target}, key=str)
    heads = _heads(dataset)
    event, state = heads.get(target, (None, _n("active")))
    events = []
    while event is not None:
        _, receipt, event = _event(dataset, event)
        events.append(receipt)
    dependencies = _closure(uses.providers, [target])
    blockers = [
        {
            "graph": g.value,
            "state": heads[g][1].value.removeprefix(NOEMA),
            "event": heads[g][0].value,
            "path": _path_to_root(dependencies, g),
        }
        for g in sorted(dependencies.keys() & heads.keys(), key=str)
        if heads[g][1] != _n("active")
    ]
    for graph in sorted(dependencies, key=str):
        if (
            Quad(REGISTRY, ABSENT, graph, REGISTRY) in dataset
            and Quad(REGISTRY, PROJECT, graph, REGISTRY) not in dataset
        ):
            blockers.append(
                {
                    "graph": graph.value,
                    "state": "absent",
                    "event": None,
                    "path": _path_to_root(dependencies, graph),
                }
            )
    executions = [g for g in affected if uses.kinds[g] == "execution"]
    runs = []
    for run in executions:
        status = _object(dataset, run, run, "status")
        judgment = _object(dataset, run, run, "judgment")
        accepted = _object(dataset, run, judgment, "accepted") if judgment else None
        plan = _object(dataset, run, run, "executesPlan")
        runs.append(
            {
                "execution": run.value,
                "plan": plan.value if plan else None,
                "status": status.value if status else None,
                "judgment": judgment.value if judgment else None,
                "accepted": (accepted == Literal(True)) if accepted is not None else None,
                "assessment": run in uses.assessed_runs,
            }
        )
    return {
        "graph": target.value,
        "state": state.value.removeprefix(NOEMA),
        "unavailable": bool(blockers),
        "blocked_by": blockers,
        "events": events[::-1],
        "publications": [g.value for g in affected if g in uses.published],
        "plans": [g.value for g in affected if uses.kinds[g] == "plan"],
        "executions": [g.value for g in executions],
        "assessments": [g.value for g in affected if uses.kinds[g] == "assessment"],
        "paths": {g.value: _path_to_root(parents, g)[::-1] for g in affected},
        "edges": [
            {"dependency": provider.value, "user": user.value}
            for provider in sorted(parents, key=str)
            for user in sorted(uses.users(provider), key=str)
        ],
        "usage": {
            "runs": runs,
            "by_status": dict(sorted(Counter(r["status"] or "unknown" for r in runs).items())),
            "accepted_project_executions": sum(
                r["accepted"] is True and not r["assessment"] for r in runs
            ),
            "assessment_executions": sum(r["assessment"] for r in runs),
        },
    }
