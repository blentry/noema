"""Select premises for a goal, independently checked calls and optional comparisons."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from pyoxigraph import Literal, NamedNode, Quad, Store

from . import catalog, ontology, reasoning, selected_call
from .governance import unavailable_graphs
from .graph_workspace import KIND, REGISTRY
from .knowledge import Facts, Port, n
from .rdf import RDF_TYPE


def _sorted(names):
    return tuple(sorted(names))


@dataclass(frozen=True)
class PlanningScope:
    graphs: tuple[str, ...]
    required_graphs: tuple[str, ...]
    comparison_graphs: tuple[str, ...]
    goal_graphs: tuple[str, ...]
    model_graphs: tuple[str, ...]
    ontology_graphs: tuple[str, ...]
    selected_graphs: tuple[str, ...]
    bridges: tuple[dict, ...] = ()
    mapping_opportunities: tuple[dict, ...] = ()
    conflicts: tuple[dict, ...] = ()
    unresolved: tuple[dict, ...] = ()
    metrics: dict = field(default_factory=dict)

    @property
    def graph_iris(self):
        return self.graphs

    @property
    def incomplete(self):
        return bool(self.unresolved)

    @property
    def pins(self):
        return _sorted(set(self.graphs) - set(self.selected_graphs))

    def diagnostics(self, semantic):
        return {
            "selected_graphs": list(self.selected_graphs),
            "pins": list(self.pins),
            "conflicts": list(self.conflicts),
            "unresolved": list(self.unresolved),
            "bridges": list(self.bridges),
            "mapping_opportunities": list(self.mapping_opportunities),
            "incomplete": self.incomplete,
            "cache": {"key": semantic["cache_key"], "hit": semantic["cache_hit"]},
        }

    def classify(self, dataset):
        """On a failed union, isolate optional revisions without weakening mandatory pins."""

        def check(graphs):
            return reasoning.classify(dataset, graphs, diagnostics=True)

        conflicts, unresolved = list(self.conflicts), list(self.unresolved)

        def record(semantic, roots):
            issue = {
                "graphs": sorted(roots),
                "result_ref": semantic["result_ref"],
                "reason": semantic.get("reason", semantic["status"]),
            }
            if "detail" in semantic:
                issue["detail"] = semantic["detail"]
            (conflicts if semantic["status"] == "inconsistent" else unresolved).append(issue)

        semantic = check(self.graphs)
        if semantic["status"] == "consistent":
            return self, semantic
        required = set(self.required_graphs)
        options = set(self.selected_graphs) - required
        base = check(required) if options else semantic
        retained = required.copy()
        if base["status"] != "consistent":
            record(base, required)
            semantic = base
        else:
            closure = ontology.Closure(dataset, self.selected_graphs)
            for graph in sorted(options):
                pins = closure.expand([graph])
                trial = check(required | pins)
                if trial["status"] == "consistent":
                    retained.update(pins)
                else:
                    record(trial, [graph])
            semantic = check(retained) if retained != required else base
            if semantic["status"] != "consistent":
                # The conflict exists only in combination. Do not choose a side.
                record(semantic, retained - required)
                unresolved.append({"reason": "incompatible_alternatives"})
                retained, semantic = required, base
        return replace(
            self,
            graphs=_sorted(retained),
            comparison_graphs=_sorted(retained - required),
            selected_graphs=_sorted(set(self.selected_graphs) & retained),
            ontology_graphs=_sorted(set(self.ontology_graphs) & retained),
            bridges=tuple(b for b in self.bridges if b["graph"] in retained),
            conflicts=tuple(conflicts),
            unresolved=tuple(unresolved),
        ), semantic


def _names(values):
    if isinstance(values, (str, NamedNode)):
        values = [values]
    return {v.value if isinstance(v, NamedNode) else NamedNode(v).value for v in values or ()}


def _calls(candidate):
    if candidate is None:
        return set()
    if not isinstance(candidate, Sequence) or isinstance(candidate, (str, bytes)):
        raise ValueError("candidate must be an ordered sequence of calls")
    roots = set()
    for value in candidate:
        call = selected_call.call_spec(value)
        roots.add(call["graph"])
        if "implementation_graph" in call:
            roots.add(call["implementation_graph"])
    return roots


def _inherited(inherited):
    if not isinstance(inherited, Mapping):
        raise ValueError("inherited must map data keys to Port or None")
    _names(inherited)
    roots = set()
    for port in inherited.values():
        if port is not None:
            if not isinstance(port, Port):
                raise ValueError("inherited values must be Port or None")
            roots.add(port.graph.value)
    return roots


def planning_scope(
    dataset: Store,
    goal_graph_iri: str | NamedNode,
    candidate=None,
    *,
    knowledge_graph_iris=None,
    ontology_graph_iris=(),
    goal_graph_iris=(),
    inherited=None,
    optimality=False,
    inactive=None,
) -> PlanningScope:
    """None discovers providers. Even an empty call list requests an independent check."""
    from .semantic_index import Relevance

    if type(optimality) is not bool:
        raise ValueError("optimality must be boolean")
    inactive = unavailable_graphs(dataset) if inactive is None else _names(inactive)
    knowledge = None if knowledge_graph_iris is None else _names(knowledge_graph_iris)
    extensions = _names(ontology_graph_iris)
    goals = _names(goal_graph_iris) | _names([goal_graph_iri])
    calls = _calls(candidate)
    roots = goals | extensions | calls | _inherited({} if inherited is None else inherited)
    missing = {
        g for g in roots | (knowledge or set()) if not dataset.contains_named_graph(NamedNode(g))
    }
    if missing:
        raise ValueError(f"Unknown planning-scope graph(s): {sorted(missing)}")

    def kind(name, purpose):
        return Quad(NamedNode(name), KIND, Literal(purpose), REGISTRY) in dataset

    models = {g for g in knowledge or () if kind(g, "model")}
    goals.update(g for g in knowledge or () if kind(g, "goal"))
    if knowledge is not None:
        knowledge -= models | goals
    index = catalog.Index(dataset, graphs=knowledge, inactive=inactive)
    goal = Facts(dataset, goal_graph_iri)
    (subject,) = [s for s in goal.rows if n("Goal") in goal.values(s, RDF_TYPE)]
    adopted = _names(goal.iris(subject, n("adopt"))) - inactive
    roots.update(models | goals | adopted)
    closure = ontology.Closure(dataset, roots | (knowledge or set()))
    query = Relevance(index, closure, goal, subject)
    roots.update(query.declarations())
    required = closure.expand(roots | ontology.BASE)
    search = candidate is None or optimality
    query.explore(required, search, calls)
    selected = roots | query.providers
    graphs = closure.expand(selected | ontology.BASE)
    models.update(g for g in graphs if kind(g, "model"))
    ontologies = {g for g in graphs if g.startswith("urn:noema:ontology:") or kind(g, "ontology")}
    return PlanningScope(
        _sorted(graphs),
        _sorted(required),
        _sorted(graphs - required),
        _sorted(goals),
        _sorted(models),
        _sorted(ontologies),
        _sorted(selected),
        bridges=query.bridges,
        mapping_opportunities=query.opportunities,
        unresolved=tuple(query.unresolved),
        metrics=query.metrics,
    )


def checked_semantic_scope(dataset, goal_graph_iri, candidate, **options):
    return planning_scope(dataset, goal_graph_iri, candidate, **options)


checked_scope = checked_semantic_scope
