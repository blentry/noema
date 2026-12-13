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


def context(store, goal, root_goal, previous_execution, *, read, inactive, executions=None):
    """Resolve the stage lineage and return the immediately preceding handoff."""
    from .workflow import completed_outputs

    history = {}
    simulation = False
    if goal:
        graph = NamedNode(goal)
        simulation = any(store.quads_for_pattern(None, n("simulation"), Literal(True), graph))
        for q in store.quads_for_pattern(None, n("availablePort"), None, graph):
            port = q.object
            execution = _iri_field(store, port, "fromExecution", graph, False)
            if execution is None:
                continue
            key = (_iri_field(store, port, "dataKey", graph, False)
                   or _iri_field(store, port, "concept", graph)).value
            history[key] = execution, _iri_field(store, port, "fromKey", graph).value
    if previous_execution is None and root_goal is None and not history:
        return None, {}
    outputs = {}
    stage = {}

    def check_mode(plan, delivery):
        if not simulation and delivery.get("material") and Quad(plan, n("simulation"), Literal(True), plan) in store:
            raise ValueError("A simulated material cannot supply a real object")

    for key, (execution, original) in history.items():
        if executions is not None and execution.value not in executions:
            raise ValueError("Historical delivery is outside the current project")
        plan = _previous_plan(store, execution)
        if execution.value in inactive or plan.value in inactive:
            raise ValueError("The source of the historical delivery is unavailable")
        deliveries = completed_outputs(store, execution, plan, load_blob=read)
        if original not in deliveries:
            raise ValueError(f"Unknown historical delivery {original}")
        check_mode(plan, deliveries[original])
        outputs[key] = deliveries[original]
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
                prior = completed_outputs(store, cursor, plan, load_blob=read)
                for delivery in prior.values():
                    check_mode(plan, delivery)
                if prior.keys() & outputs.keys():
                    raise ValueError("Duplicate historical and stage input")
                outputs.update(prior)
            cursor = _iri_field(store, plan, "previousExecution", plan, False)
        stage["previous_stage_plan"] = first_plan
    root = NamedNode(root_goal or goal)
    if root.value in inactive or Quad(root, KIND, Literal("goal"), REGISTRY) not in store:
        raise ValueError(f"Expected an available published root goal at {root}")
    stage["root_goal"] = root.value
    return stage, outputs


def inputs(store, plan, supplied, *, read, inactive):
    """Only checked stage keys enter the new frame; their conditions stay journal-owned."""
    previous = _iri_field(store, plan, "previousExecution", plan, False)
    if previous is None and not any(store.quads_for_pattern(plan, n("stageInput"), None, plan)):
        return supplied
    root = _iri_field(store, plan, "rootGoalGraph", plan)
    goal = _iri_field(store, plan, "goalGraph", plan)
    stage, outputs = context(store, goal.value, root.value, previous.value if previous else None,
                             read=read, inactive=inactive)
    previous_plan = _iri_field(store, plan, "previousStagePlan", plan, False)
    if previous_plan is not None and previous_plan.value != stage["previous_stage_plan"]:
        raise ValueError("The preceding execution belongs to a different stage plan")
    inherited = {}
    for quad in store.quads_for_pattern(plan, n("stageInput"), None, plan):
        binding = quad.object
        key = _iri_field(store, binding, "dataKey", plan).value
        concept = _iri_field(store, binding, "actualConcept", plan, False)
        if key not in outputs or outputs[key]["actual_concept"] != (
            concept.value if concept else key
        ):
            raise ValueError(f"Inherited data key or concept differs from the checked plan: {key}")
        inherited[key] = outputs[key]["value"]
    supplied = supplied or {}
    if duplicates := supplied.keys() & outputs.keys():
        raise ValueError(f"Cannot override inherited stage deliveries: {sorted(duplicates)}")
    return {**supplied, **inherited}
