"""Connect checked stages using the actual deliveries of a completed execution."""

from pyoxigraph import Literal, NamedNode, Quad

from .graph_workspace import KIND, REGISTRY
from .knowledge import n
from .rdf import RDF_TYPE


def _iri_field(store, subject, prop, graph, required=True):
    values = {q.object for q in store.quads_for_pattern(subject, n(prop), None, graph)}
    if not values and not required:
        return None
    if len(values) != 1 or not isinstance(value := values.pop(), NamedNode):
        raise ValueError(f"Expected one {prop} IRI on {subject} in {graph}")
    return value


def ready_plan(store, graph):
    if not all(
        quad in store
        for quad in (
            Quad(graph, KIND, Literal("plan"), REGISTRY),
            Quad(graph, RDF_TYPE, n("Plan"), graph),
            Quad(graph, n("status"), n("ready"), graph),
        )
    ):
        raise ValueError("A checked, ready plan is required")
    return graph


def _previous_plan(store, execution):
    if Quad(execution, RDF_TYPE, n("WorkflowRun"), execution) not in store or any(
        store.quads_for_pattern(execution, KIND, None, REGISTRY)
    ):
        raise ValueError(f"Expected a kernel execution journal at {execution}")
    return ready_plan(store, _iri_field(store, execution, "executesPlan", execution))


def context(store, goal, root_goal, previous_execution, *, read, inactive):
    """Resolve the stage lineage and return the immediately preceding handoff."""
    from .workflow import completed_outputs

    if previous_execution is None and root_goal is None:
        return None, {}
    outputs = {}
    stage = {}
    if previous_execution is not None:
        cursor = NamedNode(previous_execution)
        seen = set()
        stage["previous_execution"] = previous_execution
        first_plan = None
        while cursor is not None:
            if cursor in seen:
                raise ValueError("Cyclic stage history")
            seen.add(cursor)
            plan = _previous_plan(store, cursor)
            if first_plan is None:
                first_plan = plan.value
            if cursor.value in inactive or plan.value in inactive:
                raise ValueError("The preceding stage pins an unavailable revision")
            prior_root = (
                _iri_field(store, plan, "rootGoalGraph", plan, False)
                or _iri_field(store, plan, "goalGraph", plan)
            ).value
            if root_goal is not None and root_goal != prior_root:
                raise ValueError("The preceding execution belongs to a different root goal")
            root_goal = prior_root
            if cursor.value == previous_execution:
                outputs = completed_outputs(store, cursor, plan, load_blob=read)
            cursor = _iri_field(store, plan, "previousExecution", plan, False)
        stage["previous_stage_plan"] = first_plan
    root = NamedNode(root_goal or goal)
    if root.value in inactive or Quad(root, KIND, Literal("goal"), REGISTRY) not in store:
        raise ValueError(f"Expected an available published root goal at {root}")
    stage["root_goal"] = root.value
    return stage, outputs


def inputs(store, plan, supplied, *, read, inactive):
    previous = _iri_field(store, plan, "previousExecution", plan, False)
    if previous is None:
        return supplied
    root = _iri_field(store, plan, "rootGoalGraph", plan)
    stage, outputs = context(store, None, root.value, previous.value, read=read, inactive=inactive)
    previous_plan = _iri_field(store, plan, "previousStagePlan", plan, False)
    if previous_plan is not None and previous_plan.value != stage["previous_stage_plan"]:
        raise ValueError("The preceding execution belongs to a different stage plan")
    for quad in store.quads_for_pattern(plan, n("stageInput"), None, plan):
        binding = quad.object
        key = _iri_field(store, binding, "dataKey", plan).value
        concept = _iri_field(store, binding, "actualConcept", plan, False)
        if key not in outputs or outputs[key]["actual_concept"] != (concept.value if concept else key):
            raise ValueError(f"Inherited data key or concept differs from the checked plan: {key}")
    supplied = supplied or {}
    if duplicates := supplied.keys() & outputs.keys():
        raise ValueError(f"Cannot override inherited stage deliveries: {sorted(duplicates)}")
    return {**supplied, **{key: item["value"] for key, item in outputs.items()}}
