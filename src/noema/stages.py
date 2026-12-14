"""Connect checked stages using the actual deliveries of a completed execution."""

from pyoxigraph import Literal, NamedNode, Quad

from . import context as goal_context, history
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
    explicit = {}
    automatic = {}
    simulation = False
    if goal:
        graph = NamedNode(goal)
        simulation = any(store.quads_for_pattern(None, n("simulation"), Literal(True), graph))
        facts = goal_context.facts(store, goal)
        history.check_sources(store, facts, simulation)
        automatic = history.candidates(store, goal, read=read, inactive=inactive,
                                       executions=executions, facts=facts)
        for q in store.quads_for_pattern(None, n("availablePort"), None, graph):
            port = q.object
            execution = _iri_field(store, port, "fromExecution", graph, False)
            if execution is None:
                continue
            key = (_iri_field(store, port, "dataKey", graph, False)
                   or _iri_field(store, port, "concept", graph)).value
            explicit[key] = execution, _iri_field(store, port, "fromKey", graph).value
    if previous_execution is None and root_goal is None and not explicit and not automatic:
        return None, {}
    outputs = {}
    stage = {}

    cache = {}
    for key, (execution, original) in explicit.items():
        if executions is not None and execution.value not in executions:
            raise ValueError("Historical delivery is outside the current project")
        _previous_plan(store, execution)
        if execution not in cache:
            cache[execution] = history.deliveries(store, execution, read=read, inactive=inactive)
        deliveries = cache[execution]
        if original not in deliveries:
            raise ValueError(f"Unknown historical delivery {original} or unavailable revision")
        history.check_mode(deliveries[original], simulation)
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
                prior = history.deliveries(store, cursor, read=read, inactive=inactive, final_only=True)
                for delivery in prior.values():
                    history.check_mode(delivery, simulation)
                if prior.keys() & outputs.keys():
                    raise ValueError("Duplicate historical and stage input")
                outputs.update(prior)
            cursor = _iri_field(store, plan, "previousExecution", plan, False)
        stage["previous_stage_plan"] = first_plan
    root = NamedNode(root_goal or goal)
    if root.value in inactive or Quad(root, KIND, Literal("goal"), REGISTRY) not in store:
        raise ValueError(f"Expected an available published root goal at {root}")
    stage["root_goal"] = root.value
    return stage, {**automatic, **outputs}


def inputs(store, plan, supplied, *, read, inactive):
    """Read the pinned sources only. New executions cannot alter an existing choice."""
    previous = _iri_field(store, plan, "previousExecution", plan, False)
    if previous and _previous_plan(store, previous) != _iri_field(store, plan, "previousStagePlan", plan):
        raise ValueError("The preceding execution belongs to a different stage plan")
    simulation = Quad(plan, n("simulation"), Literal(True), plan) in store
    cache = {}
    inherited = {}
    for quad in store.quads_for_pattern(plan, n("stageInput"), None, plan):
        binding = quad.object
        key = _iri_field(store, binding, "dataKey", plan).value
        source = _iri_field(store, binding, "fromExecution", plan, False)
        original = _iri_field(store, binding, "fromKey", plan).value if source else key
        run = source or previous
        if run is None:
            raise ValueError(f"Missing historical source for {key}")
        if (run, source is None) not in cache:
            _previous_plan(store, run)
            cache[run, source is None] = history.deliveries(
                store, run, read=read, inactive=inactive, final_only=source is None
            )
        delivery = cache[run, source is None].get(original)
        concept = _iri_field(store, binding, "actualConcept", plan, False)
        if not delivery or delivery["actual_concept"] != (
            concept.value if concept else key
        ):
            raise ValueError(f"Inherited data key or concept differs from the checked plan: {key}")
        history.check_mode(delivery, simulation)
        event = _iri_field(store, binding, "invocation", plan, False)
        if event and delivery.get("source_event") != event.value:
            raise ValueError(f"Inherited invocation differs from the checked plan: {key}")
        inherited[key] = delivery["value"]
    if not inherited:
        return supplied
    supplied = supplied or {}
    if duplicates := supplied.keys() & inherited.keys():
        raise ValueError(f"Cannot override inherited stage deliveries: {sorted(duplicates)}")
    return {**supplied, **inherited}
