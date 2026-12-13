"""Calculate the semantic graph scope for one checked planning candidate.

The route search may inspect many candidate revisions. A checked plan needs a
smaller semantic basis containing the selected calls and the facts they depend
on. Comparison revisions enter that basis only when optimality is requested.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from pyoxigraph import Literal, NamedNode, Store

from . import ontology, selected_call
from .graph_workspace import KIND, REGISTRY
from .knowledge import Facts, Port, Types, n, read_port
from .rdf import RDF_TYPE as TYPE
from .governance import unavailable_graphs


@dataclass(frozen=True)
class PlanningScope:
    """The graph names used to classify one checked planning candidate."""

    graphs: tuple[str, ...]
    required_graphs: tuple[str, ...]
    comparison_graphs: tuple[str, ...]
    goal_graphs: tuple[str, ...]
    model_graphs: tuple[str, ...]
    ontology_graphs: tuple[str, ...]

    @property
    def graph_iris(self) -> tuple[str, ...]:
        """Alias for callers that name the classifier input ``graph_iris``."""
        return self.graphs


def _iri(value, field):
    if isinstance(value, NamedNode):
        return value
    if isinstance(value, str) and value:
        return NamedNode(value)
    raise ValueError(f"{field} requires an absolute IRI")


def _iris(values, field):
    if values is None:
        return set()
    if isinstance(values, (str, bytes, NamedNode)):
        values = (values,)
    result = {_iri(value, field).value for value in values}
    return result


def _published_kinds(dataset: Store):
    return {
        quad.subject.value: quad.object.value
        for quad in dataset.quads_for_pattern(None, KIND, None, REGISTRY)
        if isinstance(quad.subject, NamedNode) and isinstance(quad.object, Literal)
    }


def _require_graphs(dataset: Store, graphs):
    missing = sorted(graph for graph in graphs if not dataset.contains_named_graph(NamedNode(graph)))
    if missing:
        raise ValueError(f"Unknown planning-scope graph(s): {missing}")


def _graph_dependencies(dataset: Store, roots):
    """Follow graph-level dependency pins from selected source documents."""
    pending = list(roots)
    closure = set()
    predicates = (n("usesGraph"), n("componentGraph"), n("implementationGraph"))
    while pending:
        graph = pending.pop()
        if graph in closure:
            continue
        closure.add(graph)
        named = NamedNode(graph)
        for predicate in predicates:
            pending.extend(
                quad.object.value
                for quad in dataset.quads_for_pattern(None, predicate, None, named)
                if isinstance(quad.object, NamedNode)
            )
    _require_graphs(dataset, closure)
    return closure


def _call_roots(dataset: Store, calls):
    roots = set()
    normalized = []
    for call in calls:
        normalized_call = selected_call.call_spec(call)
        normalized.append(normalized_call)
        roots.add(normalized_call["graph"])
        implementation_graph = normalized_call.get("implementation_graph")
        if implementation_graph:
            roots.add(implementation_graph)
    _require_graphs(dataset, roots)
    return normalized, roots


def _selected_component_roots(dataset: Store, calls):
    """Include exact component and implementation declarations before closure."""
    roots = set()
    for call in calls:
        pairs = [(call["component"], call["graph"])]
        if "implementation" in call:
            pairs.append((call["implementation"], call["implementation_graph"]))
        for subject, graph in pairs:
            for predicate in (n("usesGraph"), n("componentGraph"), n("implementationGraph")):
                roots.update(
                    quad.object.value
                    for quad in dataset.quads_for_pattern(
                        NamedNode(subject), predicate, None, NamedNode(graph)
                    )
                    if isinstance(quad.object, NamedNode)
                )
    return roots


def _inherited_roots(inherited):
    if inherited is None:
        return set()
    if not isinstance(inherited, Mapping):
        raise ValueError("inherited must map concept IRIs to Port or None")
    roots = set()
    for concept, port in inherited.items():
        _iri(concept, "inherited concept")
        if port is not None:
            if not isinstance(port, Port):
                raise ValueError("inherited values must be Port or None")
            roots.add(port.graph.value)
    return roots


def _component_port_concepts(facts, component, direction):
    concepts = set(facts.iris(component, n("provides" if direction == "output" else "requires")))
    for port in facts.values(component, n(direction + "Port")):
        concepts.update(facts.iris(port, n("concept")))
    return concepts


def _goal_port_concepts(facts, root, predicate, graph_facts):
    concepts = set(facts.iris(root, n("available" if predicate == "availablePort" else "requires")))
    imports = set(facts.iris(root, n("usesGraph")))
    port_sources = [facts, *(source for source in graph_facts if source.graph.value in imports)]
    for port in facts.values(root, n(predicate)):
        owners = [source for source in port_sources if source.values(port, n("concept"))]
        if len(owners) == 1:
            concepts.update(owners[0].iris(port, n("concept")))
    return concepts


def _typed_connection_graphs(dataset, goal_graphs, calls, semantic_candidates, inherited):
    """Keep axiom graphs that witness selected-call membership, wiring, or scope."""
    facts_by_graph = {
        NamedNode(graph): Facts(dataset, NamedNode(graph))
        for graph in semantic_candidates
        if dataset.contains_named_graph(NamedNode(graph))
    }
    facts = list(facts_by_graph.values())
    types = Types(facts)
    witness_graphs = set()

    def add_path(path):
        if path:
            witness_graphs.update(edge[3].value for edge in path)

    supplies = {
        read_port(facts_by_graph[port.graph], port.node)[0] if port else _iri(key, "inherited key")
        for key, port in (inherited or {}).items()
    }
    requirements = set()
    goal_declarations = []
    for graph in goal_graphs:
        goal_facts = facts_by_graph.get(NamedNode(graph))
        if goal_facts is None:
            continue
        goals = [root for root in goal_facts.rows if n("Goal") in goal_facts.values(root, TYPE)]
        if len(goals) != 1:
            continue
        (goal,) = goals
        goal_declarations.append((goal_facts, goal))
        supplies.update(_goal_port_concepts(goal_facts, goal, "availablePort", facts))
        requirements.update(_goal_port_concepts(goal_facts, goal, "requiredPort", facts))

    for call in calls:
        declaration = facts_by_graph.get(NamedNode(call["graph"]))
        if declaration is None:
            continue
        component = NamedNode(call["component"])
        for declared_type in declaration.values(component, TYPE):
            if isinstance(declared_type, NamedNode):
                add_path(types.path(declared_type, n("Component"), class_only=True))
        for goal_facts, goal in goal_declarations:
            scopes = goal_facts.iris(goal, n("scope"))
            for scope in scopes:
                for declared_scope in declaration.iris(component, n("scope")):
                    add_path(types.path(scope, declared_scope))
            for declared_type in declaration.values(component, TYPE):
                for required_type in goal_facts.iris(goal, n("componentType")):
                    if isinstance(declared_type, NamedNode):
                        add_path(types.path(declared_type, required_type, class_only=True))

        inputs = _component_port_concepts(declaration, component, "input")
        outputs = _component_port_concepts(declaration, component, "output")
        required_concepts = set(declaration.iris(component, n("requires"))) | inputs
        supplied_concepts = set(declaration.iris(component, n("provides"))) | outputs
        for required in required_concepts:
            for supplied in supplies:
                add_path(types.path(supplied, required))
        for supplied in supplied_concepts:
            for required in requirements:
                add_path(types.path(supplied, required))
        supplies.update(supplied_concepts)

    for supplied in supplies:
        for required in requirements:
            add_path(types.path(supplied, required))
    for key, port in (inherited or {}).items():
        if port is not None:
            concept, _ = read_port(facts_by_graph[port.graph], port.node)
            add_path(types.path(concept, _iri(key, "inherited key")))
    # Keep the same exact unit declarations in search and independent checking.
    # Do not pull in a conversion for an unrelated unit or quantity kind.
    selected = goal_graphs | {call["graph"] for call in calls}
    units, kinds = set(), set()
    for item in facts:
        if item.graph.value in selected:
            for row in item.rows.values():
                units.update(row.get(n("unitCode"), ()))
                kinds.update(row.get(n("quantityKind"), ()))
    for item in facts:
        for row in item.rows.values():
            if (n("ExactConversion") in row.get(TYPE, ())
                    and units.intersection(row.get(n("fromUnit"), ()))
                    and units.intersection(row.get(n("toUnit"), ()))
                    and kinds.intersection(row.get(n("quantityKind"), ()))):
                witness_graphs.add(item.graph.value)
    return witness_graphs


def checked_semantic_scope(
    dataset: Store,
    goal_graph_iri: str | NamedNode,
    candidate: Sequence[Mapping[str, str]],
    *,
    knowledge_graph_iris: Iterable[str | NamedNode] = (),
    ontology_graph_iris: Iterable[str | NamedNode] = (),
    goal_graph_iris: Iterable[str | NamedNode] = (),
    inherited: Mapping[str | NamedNode, Port | None] | None = None,
    optimality: bool = False,
) -> PlanningScope:
    """Return the exact semantic scope for a checked candidate.

    ``candidate`` is the ordered call list submitted to ``route.check_plan``.
    The returned ``graphs`` contains the goal, selected call revisions, their
    transitive pins, explicit goal/model graphs, inherited witness graphs and
    the requested ontology closure. Published knowledge revisions that are not
    used by those calls are excluded. When ``optimality`` is true, every
    supplied knowledge revision is added as a comparison alternative.
    """
    if type(optimality) is not bool:
        raise ValueError("optimality must be boolean")
    if not isinstance(candidate, Sequence) or isinstance(candidate, (str, bytes)):
        raise ValueError("candidate must be an ordered sequence of calls")

    goal_graph = _iri(goal_graph_iri, "goal graph").value
    normalized_calls, call_roots = _call_roots(dataset, candidate)
    explicit_knowledge = _iris(knowledge_graph_iris, "knowledge graph")
    explicit_ontologies = _iris(ontology_graph_iris, "ontology graph")
    explicit_goals = _iris(goal_graph_iris, "goal graph") | {goal_graph}
    inherited_roots = _inherited_roots(inherited)
    published = _published_kinds(dataset)

    _require_graphs(dataset, explicit_knowledge | explicit_ontologies | explicit_goals | inherited_roots)
    model_graphs = {graph for graph in explicit_knowledge if published.get(graph) == "model"}
    supplied_goals = {graph for graph in explicit_knowledge if published.get(graph) == "goal"}
    explicit_goals.update(supplied_goals)
    knowledge_candidates = {
        graph
        for graph in explicit_knowledge
        if published.get(graph) not in {"model", "goal", "ontology", "assessment"}
    }

    selected_roots = {
        *explicit_goals,
        *model_graphs,
        *call_roots,
        *inherited_roots,
        *_selected_component_roots(dataset, normalized_calls),
    }
    # Search and typed wiring may rely on class axioms published separately
    # from component releases. Inspect active candidates for witnesses, then
    # preserve only graphs on paths actually used by selected calls.
    inactive = unavailable_graphs(dataset)
    witness_roots = (
        explicit_goals
        | model_graphs
        | call_roots
        | inherited_roots
        | (knowledge_candidates - inactive)
    )
    witness_scope = set(
        ontology.scope(dataset, witness_roots, explicit_ontologies)
    )
    witness_roots = _typed_connection_graphs(
        dataset, explicit_goals, normalized_calls, witness_scope, inherited
    )
    selected_roots.update(witness_roots)
    required_roots = _graph_dependencies(dataset, selected_roots)

    comparison_roots = set()
    if optimality:
        comparison_roots = knowledge_candidates - call_roots - inactive
    comparison_graphs = _graph_dependencies(dataset, comparison_roots)

    required_scope = set(ontology.scope(dataset, required_roots, explicit_ontologies))
    all_scope = set(required_scope)
    if optimality:
        all_scope.update(ontology.scope(dataset, comparison_graphs, explicit_ontologies))
    _require_graphs(dataset, all_scope)

    return PlanningScope(
        graphs=tuple(sorted(all_scope)),
        required_graphs=tuple(sorted(required_scope)),
        comparison_graphs=tuple(sorted(all_scope - required_scope)),
        goal_graphs=tuple(sorted(explicit_goals)),
        model_graphs=tuple(sorted(model_graphs)),
        ontology_graphs=tuple(sorted(set(all_scope) - required_roots - comparison_graphs)),
    )


checked_scope = checked_semantic_scope


__all__ = ["PlanningScope", "checked_scope", "checked_semantic_scope"]
