"""Publication dispositions and reverse lookup of pinned graph revisions.

disposition writes an immutable event graph and advances its publication's head
in one Store update. It returns (event Dataset, JSON-compatible receipt).
Sequence numbers are local to each publication. Replaying a request returns
its original receipt, including after a subsequent change of state.

impact returns a shortest dependency path to each affected graph and the direct
edges for reconstructing other paths. Usage counts distinct execution IRIs
that pinned the revision, including unfinished executions. OWL imports resolve
by named graph or unambiguous version IRI. A run attached to a
qualification assessment is counted separately from ordinary project runs.
"""

from collections import Counter, defaultdict, deque
from hashlib import sha256

from pyoxigraph import Dataset, Literal, NamedNode, Store

from .graph_workspace import KIND, REGISTRY
from .ontology import OWL_IMPORTS, OWL_ONTOLOGY, OWL_VERSION_IRI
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


def disposition(dataset: Store, graph, state, reason, request_iri):
    """Record active, unavailable, or withdrawn for a registered graph revision."""
    graph, request = _iri(graph), _iri(request_iri)
    if not isinstance(state, str) or state not in _STATES:
        raise ValueError("Expected active, unavailable, or withdrawn")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A disposition needs a nonempty reason")
    node = NamedNode("urn:noema:graph:disposition:" + sha256(request.value.encode()).hexdigest())
    head = _n("currentDisposition")
    sequence = _n("sequence")
    # RDF term serialization also quotes the free-text reason for SPARQL.
    # The absent-event guard and the head read are inside the write transaction.
    dataset.update(f"""
        DELETE {{ GRAPH {_LEDGER} {{ {graph} {head} ?prior }} }}
        INSERT {{
            GRAPH {_LEDGER} {{ {graph} {head} {node} }}
            GRAPH {node} {{
                {node} a {_n("Disposition")} ; {_n("publication")} {graph} ;
                    {_n("request")} {request} ; {_n("state")} {_n(state)} ;
                    {_n("reason")} {Literal(reason)} ; {sequence} ?next ;
                    {_n("previous")} ?prior .
            }}
        }}
        WHERE {{
            GRAPH {REGISTRY} {{ {graph} {KIND} ?kind }}
            FILTER NOT EXISTS {{ GRAPH {node} {{ ?s ?p ?o }} }}
            OPTIONAL {{
                GRAPH {_LEDGER} {{ {graph} {head} ?prior }}
                GRAPH ?prior {{ ?prior {sequence} ?seq }}
            }}
            BIND(COALESCE(?seq, 0) + 1 AS ?next)
        }}
    """)
    if not dataset.contains_named_graph(node):
        raise ValueError(f"Unknown publication {graph.value}")
    quads, receipt, _ = _event(dataset, node)
    if (receipt["graph"], receipt["state"], receipt["reason"], receipt["request"]) != (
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


def _published(dataset):
    return {
        q.subject: q.object.value for q in dataset.quads_for_pattern(None, KIND, None, REGISTRY)
    }


class _GraphUses:
    def __init__(self, dataset):
        self.published = _published(dataset)
        self.kinds = self.published.copy()
        for term, kind in (
            ("Plan", "plan"),
            ("WorkflowRun", "execution"),
            ("Assessment", "assessment"),
            ("ReasoningResult", "reasoning"),
        ):
            for q in dataset.quads_for_pattern(None, RDF_TYPE, _n(term), None):
                if q.subject == q.graph_name:
                    self.kinds.setdefault(q.subject, kind)

        self.users = defaultdict(set)
        self.assessed_runs = set()
        for predicate in (
            _n("usesGraph"),
            _n("executesPlan"),
            _n("goalGraph"),
            _n("semanticBasis"),
            _n("componentGraph"),
            _n("shapesGraph"),
        ):
            for q in dataset.quads_for_pattern(None, predicate, None, None):
                user, dependency = q.graph_name, q.object
                kind = self.kinds.get(user)
                if kind is None or not isinstance(dependency, NamedNode) or user == dependency:
                    continue
                # The plan header pins the selected route. Candidate descriptions
                # in the same graph also mention revisions considered during search.
                if q.subject != user and (
                    kind in {"plan", "execution", "assessment", "reasoning"}
                    or predicate not in {_n("usesGraph"), _n("componentGraph"), _n("shapesGraph")}
                ):
                    continue
                self.users[dependency].add(user)

        for graph, kind in self.kinds.items():
            if kind == "assessment":
                for q in dataset.quads_for_pattern(graph, _USED, None, graph):
                    if self.kinds.get(q.object) == "execution":
                        self.assessed_runs.add(q.object)
                        self.users[q.object].add(graph)

        # Resolve an OWL import only when it names one concrete revision.
        # Copied ontology facts in reasoning evidence are not document owners.
        documents = defaultdict(set)
        for q in dataset.quads_for_pattern(None, RDF_TYPE, OWL_ONTOLOGY, None):
            owner = q.graph_name
            if not isinstance(owner, NamedNode) or not (
                self.published.get(owner) == "ontology"
                or owner.value.startswith("urn:noema:ontology:")
            ):
                continue
            self.kinds.setdefault(owner, "ontology")
            documents[owner].add(owner)
            for version in dataset.quads_for_pattern(q.subject, OWL_VERSION_IRI, None, owner):
                documents[version.object].add(owner)
        for q in dataset.quads_for_pattern(None, OWL_IMPORTS, None, None):
            owners = documents.get(q.object, ())
            if self.kinds.get(q.graph_name) == "ontology" and len(owners) == 1:
                (imported,) = owners
                if imported != q.graph_name:
                    self.users[imported].add(q.graph_name)


def _closure(edges, roots):
    """One deterministic shortest path via predecessor pointers."""
    parents = dict.fromkeys(roots)
    pending = deque(sorted(parents, key=str))
    while pending:
        provider = pending.popleft()
        for user in sorted(edges.get(provider, ()), key=str):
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


def unavailable(dataset: Store) -> set[str]:
    """IRIs of explicitly inactive publications and publications that depend on them."""
    roots = [graph for graph, (_, state) in _heads(dataset).items() if state != _n("active")]
    if not roots:
        return set()
    uses = _GraphUses(dataset)
    return {g.value for g in _closure(uses.users, roots) if g in uses.published}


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
    providers = defaultdict(set)
    for dependency, users in uses.users.items():
        for user in users:
            providers[user].add(dependency)
    dependencies = _closure(providers, [target])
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
            for user in sorted(uses.users.get(provider, ()), key=str)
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
