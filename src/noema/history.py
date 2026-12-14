"""Reconstruct deliveries from completed calls, not arbitrary keys in a checkpoint."""

import json
from types import SimpleNamespace

from pyoxigraph import Literal, NamedNode, Quad

from . import catalog, context, inquiry, material_values, resources, workflow
from .graph_workspace import KIND, REGISTRY
from .knowledge import Facts, n


def _fingerprints(facts, defaults):
    """An implicit attribution to the declaring goal is local to that investigation."""
    return {
        key: context.digest({**f, "source": None} if f["source"] in defaults else f)
        for key, f in facts.items() if "value" in f and not f.get("parameter")
    }


def _source_sensitive(store, graphs):
    return any(
        q.object in {Literal("read"), Literal("external"), n("read"), n("external")}
        for graph in graphs
        for q in store.quads_for_pattern(None, n("effect"), None, NamedNode(graph))
    )


def _default_sources(store, goal):
    if not goal:
        return set()
    return {workflow._iri(goal).value, *(g.value for g in _ancestors(store, goal, set()))}


def _dependencies(j, program, plan, items):
    """Top-level calls depend on all their input positions, including earlier deliveries."""
    initial = workflow._value(j.one(j.root, "initialData"))
    facts = context.for_plan(j.db, plan)
    goal = program.one(plan, "goalGraph", False, graph=plan)
    fingerprints = _fingerprints(facts, _default_sources(j.db, goal))
    known = {k: {k: digest} for k, digest in fingerprints.items() if k in initial
             and context.digest(facts[k]["value"]) == context.digest(initial[k])}
    graphs = {}
    defaults = {}
    for binding in j.values(j.root, "inherited"):
        if deps := j.one(binding, "inputDependencies", False):
            key = j.one(binding, "dataKey").value
            known[key] = workflow._value(deps)
            defaults[key] = {v.value for v in j.values(binding, "defaultFor")}
            graphs[key] = {v.value for v in j.values(binding, "usesGraph")}
    # A connection is a fixed unary expression. It cannot erase its source's dependencies.
    conversions = {state.outputs["output"]: state.inputs["input"]
                   for state in program.states.values() if state.connection}
    calls = {}
    for item in items.values():
        if "source_event" not in item:
            continue
        event = NamedNode(item["source_event"])
        while parent := j.one(event, "parentInvocation", False):
            if int(j.one(parent, "sequence").value) >= int(j.one(event, "sequence").value):
                raise ValueError("Invalid parent invocation order")
            event = parent
        calls.setdefault(event, []).append(item)
    for event in sorted(calls, key=lambda e: int(j.one(e, "sequence").value)):
        combined = {}
        absent = set()
        state = program.states[j.one(event, "state").value]
        pinned = {g.value for g in (state.revision, state.implementation_graph) if g}
        inputs = {v.value for v in j.values(event, "inputKey")}
        for item in calls[event]:
            item["dependency_graphs"] = sorted(pinned | {item["graph"]})
        if state.inputs and inputs != set(state.inputs.values()):
            continue
        # A fallback is valid only while the requester has not provided that concept.
        for name, port in state.input_ports.items():
            key = state.inputs.get(name, name)
            if (port.rules.get("preferGiven") == Literal(True)
                    and "value" not in facts.get(conversions.get(key, key), {})):
                absent.add(program.read_port(port.graph, port.node)[0].value)
        for key in inputs:
            if key not in known and key in conversions:
                key = conversions[key]
            dependency = known.get(key)
            if dependency is None or any(combined.get(k, v) != v for k, v in dependency.items()):
                break
            combined.update(dependency)
            absent.update(defaults.get(key, ()))
            pinned.update(graphs.get(key, ()))
        else:
            for item in calls[event]:
                item["dependencies"] = combined
                item["default_for"] = sorted(absent)
                item["dependency_graphs"] = sorted(pinned | {item["graph"]})
                known[item["key"]] = combined
                defaults[item["key"]] = absent
                graphs[item["key"]] = item["dependency_graphs"]


def _port(program, state, invoke, local, projection):
    if projection is not None:
        owner = projection
    else:
        owner = next((item for item in program.values(state, n("output"), program.header)
                      if program.one(item, "portName", graph=program.header).value == local), None)
    if owner and program.values(owner, n("sourcePort"), program.header):
        concept = program.one(owner, "concept", graph=program.header)
        return concept.value, program.bound_port(owner, concept.value, required=True), owner
    for node in program.values(invoke.component, n("outputPort"), invoke.revision):
        concept, port = program.read_port(invoke.revision, node)
        if port.name == local:
            return concept.value, port, owner
    if local in {v.value for v in program.values(invoke.component, n("provides"), invoke.revision)}:
        return local, None, owner
    raise ValueError(f"Undeclared delivery from {state}: {local}")


def _anchor(key, digest):
    return Literal(context.digest([key, digest]))


def index_returns(j, program):
    """Commit lookup terms with the terminal checkpoint. They authorize no reuse."""
    plan = program.header
    if Quad(plan, KIND, Literal("plan"), REGISTRY) not in j.db:
        return
    items = {}
    for row in j.db.quads_for_pattern(None, n("returnedOutput"), None, j.root):
        event, record = row.subject, row.object
        if not j.values(record, "evidence"):
            continue
        state = j.one(event, "state")
        invoke = program.states[state.value]
        local = j.one(record, "portName").value
        view = j.one(record, "projection", False)
        concept, _, _ = _port(program, state, invoke, local, j.one(view, "state") if view else None)
        j.add(record, "actualConcept", NamedNode(concept))
        key = j.one(record, "dataKey").value
        items[key] = {"key": key, "record": record, "source_event": event.value,
                      "graph": invoke.revision.value}
    if not items:
        return
    _dependencies(j, program, plan, items)
    for item in items.values():
        if "dependencies" in item:
            deps = item["dependencies"]
            key = min(deps, default=None)
            j.add(item["record"], "historyAnchor", _anchor(key, deps.get(key)))
            j.add(item["record"], "inputDependencies", workflow._literal(deps))


def index_rows(store, execution):
    """Reconstruct retrieval terms from the execution without writing to the original graph."""
    run = workflow._iri(execution)
    plan = workflow.Journal(store, run).one(run, "executesPlan")
    journal, program, token = workflow.completed_frame(store, run, plan, individual=True)
    index_returns(journal, program)
    questions = program.one(plan, "decisionPlan", False, graph=plan)
    if questions:
        judgment = journal.one(run, "judgment")
        for entry in json.loads(questions.value)["decisions"]:
            _, _, proposition = inquiry.identity(entry, token)
            journal.add(judgment, "proposition", NamedNode(proposition))
    return {Quad(s, p, o, run) for s, p, o in journal.facts}


def _material(j, artifact, origins, invocation, read, projection):
    start = int(j.one(invocation, "sequence").value)
    end = int(j.one(j.one(invocation, "returnedBy"), "sequence").value)
    if not any(
        Quad(event, workflow.GENERATED, artifact, j.root) in j.db
        and Quad(j.root, n("event"), event, j.root) in j.db
        and (event == projection if projection else start < int(j.one(event, "sequence").value) < end)
        for event in origins
    ):
        raise ValueError(f"Missing production evidence for {artifact}")
    value = j.one(artifact, "value", False)
    if value is None:
        raw = workflow._raw(read, workflow._source(artifact))
        return {"@id": artifact.value}, raw
    if workflow._digest(value.value.encode()) != workflow._source(artifact):
        raise ValueError(f"Wrong material digest for {artifact}")
    if read:
        for origin in origins:
            if origin.value.startswith(workflow.BLOB):
                workflow._raw(read, workflow._source(origin))
    decoded = workflow._value(value)
    for ref in workflow._blob_references(decoded):
        workflow._raw(read, ref)
    return decoded, decoded


def _tested(j, program, invocation, record, checks, projection, read):
    """A view is checked through the actual, tested source it projected."""
    if projection:
        state = program.states[j.one(projection, "state").value]
        source = workflow._node(j.root.value, "delivery", state.inputs["input"])
        if (j.one(source, "invocation") != invocation
                or state.outputs["output"] != j.one(record, "dataKey").value
                or not state.connection or "pointer" not in state.connection
                or projection not in j.values(record, "origin")):
            raise ValueError(f"Invalid projection evidence for {record}")
        material = j.one(source, "artifact")
        original, _ = _material(j, material, j.values(source, "origin"), invocation, read, None)
        expected = material_values.at(original, state.connection["pointer"])
        actual = j.one(record, "artifact")
        if (workflow._blob_value(expected) or workflow._digest(workflow._json(expected).encode())) != workflow._source(actual):
            raise ValueError(f"Projection material differs from its checked source for {record}")
        record = source
    tested = workflow._node("tested", j.one(record, "portName").value,
                            j.one(record, "artifact").value,
                            sorted(v.value for v in j.values(record, "origin")))
    for check in checks:
        if (tested not in j.values(check, "testedBinding")
                or Quad(check, workflow.TYPE, n("CheckEvidence"), j.root) not in j.db
                or Quad(j.root, n("event"), check, j.root) not in j.db
                or j.one(check, "outcome") != Literal("pass")
                or not set(j.values(check, "condition")) <= set(j.values(record, "condition"))):
            return False
        state = program.states[j.one(check, "state").value]
        if state.kind != "Check":
            return False
        if state.source:
            for ref in (state.source, *state.modules.values(), *state.resources.values(),
                        *workflow._blob_references(state.parameters)):
                if Quad(check, workflow.USED, NamedNode(workflow.BLOB + ref), j.root) not in j.db:
                    return False
                if read:
                    workflow._raw(read, ref)
    return True


def check_mode(item, simulation):
    if not simulation and item.get("simulation") is not False:
        raise ValueError("A simulated material or unmarked delivery cannot supply a real execution")


def check_sources(store, facts, simulation):
    """An attributed fact can cite an execution or event even without fromExecution."""
    for source in {f["source"] for f in facts.values() if "source" in f}:
        try:
            node = NamedNode(source)
        except ValueError:
            continue  # Free text is attribution, not a journal reference.
        for q in store.quads_for_pattern(node, workflow.TYPE, None, None):
            if q.object == n("Simulation") and not simulation:
                raise ValueError("A simulation cannot supply a real observation")
            if q.object not in {n("WorkflowRun"), n("WorkflowEvent")}:
                continue
            run = q.graph_name
            if Quad(run, workflow.TYPE, n("WorkflowRun"), run) not in store:
                raise ValueError("Unidentified observation execution")
            j = workflow.Journal(store, run)
            mode = _execution_mode(j, j.one(run, "executesPlan"))
            check_mode({"simulation": mode}, simulation)


def _execution_mode(j, plan):
    simulation = Quad(plan, n("simulation"), Literal(True), plan) in j.db
    if j.one(j.root, "simulation", False) != Literal(simulation):
        raise ValueError("Execution mode is missing or inconsistent with the plan")
    for binding in j.values(j.root, "inherited"):
        source = j.one(binding, "fromExecution")
        parent = workflow.Journal(j.db, source)
        declared = parent.one(source, "simulation", False)
        source_plan = parent.one(source, "executesPlan")
        if (declared != Literal(Quad(source_plan, n("simulation"), Literal(True), source_plan) in j.db)
                or declared != j.one(binding, "simulation", False)
                or declared not in (Literal(True), Literal(False))
                or declared == Literal(True) and not simulation):
            raise ValueError("Execution mode is inconsistent with an inherited source")
    return simulation


def deliveries(store, execution, *, read, inactive=(), final_only=False, include_finals=False):
    """Check each return separately. Only a whole-stage handoff requires global success."""
    from .assessment import rules_digest

    run = workflow._iri(execution)
    catalog.count("history_reviews")
    plan = workflow.Journal(store, run).one(run, "executesPlan")
    if run.value in inactive or plan.value in inactive:
        from .governance import revoked_prerequisites

        roots = revoked_prerequisites(store, plan)
        if final_only or not roots or plan.value in roots:
            raise ValueError("The source of the historical delivery is unavailable")
    j, program, root = workflow.completed_frame(store, run, plan, individual=not final_only)
    judgment = j.one(run, "judgment")
    simulation = _execution_mode(j, plan)
    if j.one(run, "rulesDigest", False) != Literal(rules_digest()):
        raise ValueError("The historical execution used different verification rules")
    accepted = j.one(judgment, "accepted", False)
    whole = accepted == Literal(True) or (accepted is None and j.values(judgment, "condition"))
    finals = workflow.result_bindings(plan, program, root, read) if whole else {}
    for key, item in finals.items():
        item["origins"] = sorted(root.deps.origins.get(key, ()))
        item["simulation"] = simulation
    result = finals.copy() if final_only or include_finals else {}
    for edge in store.quads_for_pattern(None, n("returnedOutput"), None, run):
        invocation, record = edge.subject, edge.object
        key = j.one(record, "dataKey").value
        checks = j.values(record, "evidence")
        if not checks:
            continue
        # A final value must not mask a failed recheck of its original delivery.
        result.pop(key, None)
        state = j.one(invocation, "state")
        invoke = program.states[state.value]
        if (invoke.kind != "Invoke" or j.one(record, "invocation") != invocation
                or not j.values(invocation, "returnedBy")
                or Quad(run, n("event"), invocation, run) not in store
                or any(Quad(judgment, n("evidence"), e, run) not in store
                       or Quad(invocation, n("checkEvidence"), e, run) not in store
                       or j.one(e, "passed") != Literal(True) for e in checks)):
            continue
        local = j.one(record, "portName").value
        projection = j.one(record, "projection", False)
        concept, port, owner = _port(program, state, invoke, local,
                                     j.one(projection, "state") if projection else None)
        if j.one(record, "actualConcept", False) != NamedNode(concept):
            continue
        artifact = j.one(record, "artifact")
        origins = j.values(record, "origin")
        try:
            if not _tested(j, program, invocation, record, checks, projection, read):
                continue
            value, decoded = _material(j, artifact, origins, invocation, read, projection)
            if port:
                material_values.point_port(port, port, decoded)
        except (ValueError, OSError, KeyError):
            continue
        if key in finals:
            if workflow._json(finals[key]["value"]) != workflow._json(value):
                raise ValueError(f"Delivery differs from the final result: {key}")
        elif port and any("subjectVariable" in fields for fields in port.facets.values()):
            continue
        mode, physical = resources.identity(port, NamedNode(concept), {"event": invocation.value})
        material = program.one(owner, "material", False, graph=plan) if owner else None
        limits = {v.value for v in j.values(record, "condition")}
        limits.update(v.value for c in checks for v in j.values(c, "condition"))
        limits.update(program.conditions | invoke.conditions)
        limits.update(root.deps.values.get(key, ()))
        limits.update(finals.get(key, {}).get("conditions", ()))
        item = {
            "data_key": key, "actual_concept": concept, "required_concept": concept,
            "source_port": port, "resource": mode if physical else None,
            "material": material.value if material else (physical[0] if physical else None),
            **finals.get(key, {}),
            "value": value, "execution": run.value, "key": key, "plan": plan.value,
            "judgment": judgment.value, "component": invoke.component.value,
            "graph": invoke.revision.value, "source_event": invocation.value,
            "simulation": simulation, "artifact": artifact.value,
            "evidence": sorted(c.value for c in checks),
            "origins": sorted(v.value for v in origins),
            "conditions": sorted(limits),
        }
        if projection:
            item["projection"] = projection.value
        if invoke.implementation and invoke.implementation_graph:
            item["implementation"] = invoke.implementation.value
            item["implementation_graph"] = invoke.implementation_graph.value
        if j.values(invocation, "parentInvocation"):
            item["nested"] = True
        result[key] = item
    _dependencies(j, program, plan, result)
    for key, item in list(result.items()):
        if "source_event" not in item:
            continue
        record = workflow._node(run.value, "delivery", key)
        indexed = j.one(record, "inputDependencies", False)
        if (indexed is not None and workflow._value(indexed) != item.get("dependencies")):
            del result[key]
    if inactive:
        result = {
            key: item for key, item in result.items()
            if not set(item.get("dependency_graphs", ())).intersection(inactive)
            and (plan.value not in inactive or "dependencies" in item)
        }
    if final_only:
        if not finals.keys() <= result.keys():
            raise ValueError("A final delivery no longer has matching evidence")
        result = {key: result[key] for key in finals}
        # A handoff is not a new producer. Point the next stage to the original evidence.
        for binding in j.values(judgment, "inheritedEvidence"):
            key = j.one(binding, "dataKey").value
            if key not in result or j.one(binding, "artifact").value != root.binding(key)[1]:
                raise ValueError(f"Mismatched inherited artifact for {key}")
            result[key].update(
                execution=j.one(binding, "fromExecution").value,
                key=j.one(binding, "fromKey").value,
                source_event=j.one(binding, "invocation").value,
                evidence=sorted(v.value for v in j.values(binding, "evidence")),
                judgment=j.one(binding, "sourceJudgment").value,
                artifact=j.one(binding, "artifact").value,
                simulation=simulation or j.one(binding, "simulation") == Literal(True),
            )
    return result


def _indexed(store, *, concepts=None, fingerprints=None):
    lookup = store.quads_for_pattern
    if fingerprints is not None:
        anchors = {_anchor(k, v) for k, v in fingerprints.items()} | {_anchor(None, None)}
        for anchor in anchors:
            for row in lookup(None, n("historyAnchor"), anchor, None):
                for deps in lookup(row.subject, n("inputDependencies"), None, row.graph_name):
                    values = workflow._value(deps.object)
                    if isinstance(values, dict) and values.items() <= fingerprints.items():
                        yield row.graph_name
        return
    for target in concepts if concepts is not None else (None,):
        for row in lookup(None, n("actualConcept"), target, None):
            yield row.graph_name


def _registered(store, run):
    return (
        Quad(run, workflow.TYPE, n("WorkflowRun"), run) in store
        and not any(store.quads_for_pattern(run, KIND, None, REGISTRY))
        and any(Quad(row.object, KIND, Literal("plan"), REGISTRY) in store
                for row in store.quads_for_pattern(run, n("executesPlan"), None, run))
        and any(Quad(run, n("status"), Literal(s), run) in store for s in ("completed", "rejected"))
    )


def records(store, *, read, inactive, executions=None, concepts=None):
    """Discovery and automatic selection only consider native checked-plan executions."""
    if concepts is not None:
        index = catalog.Index(store, inactive=inactive)
        concepts = {term for c in concepts for term in index.subtypes(c)}
    if executions is None:
        executions = _indexed(store, concepts=concepts)
    for run in sorted(set(map(workflow._iri, executions)), key=str):
        if not _registered(store, run):
            continue
        catalog.count("history_candidates")
        try:
            items = deliveries(store, run, read=read, inactive=inactive)
        except (ValueError, OSError, KeyError):
            # An unavailable material or unsupported judgment cannot supply a candidate.
            continue
        for key in sorted(items):
            if concepts is None or NamedNode(items[key]["actual_concept"]) in concepts:
                yield items[key]


def _ancestors(store, goal, inactive):
    graph = workflow._iri(goal)
    seen = {graph}
    while graph.value not in inactive:
        facts = Facts(store, graph)
        root = context.root(facts)
        if facts.values(root, n("inherit")) != {Literal(True)}:
            return
        parents = facts.iris(root, n("revises"))
        if len(parents) != 1 or parents[0] in seen:
            raise ValueError("A branch requires one acyclic parent goal")
        graph = parents[0]
        seen.add(graph)
        if graph.value in inactive:
            return
        yield graph


def _basis(store, goal, dependencies):
    """Assumptions on a different declared position do not constrain this output."""
    graph = Facts(store, goal)
    others = set(context.positions(store, graph, "available")) - set(dependencies)
    return {context.digest(a) for a in context.read_json(graph, "assumptions", [])
            if a["name"] not in others}


def _coincident(store, entries, token):
    # An amended witness can carry new counterevidence for the same point.
    # Only the arguments projected by the checked declaration can differ.
    result = {}
    for index, entry in enumerate(entries):
        projected = {entry["question"]["arguments"][name] for name, ptr in entry["argument_pointers"].items()
                     if ptr}
        if not projected:
            continue
        _, _, prop = inquiry.identity(entry, token)
        for q in store.quads_for_pattern(None, n("proposition"), NamedNode(prop), None):
            result.setdefault(q.graph_name, {})[index] = projected
    return result


def eligible(store, goal, *, read, inactive, executions=None, facts=None, review=None):
    """Yield every independently supported, still applicable source, including ties."""
    ancestors = {graph: depth for depth, graph in enumerate(_ancestors(store, goal, inactive))}
    if facts is None:
        facts = context.facts(store, goal)
    defaults = _default_sources(store, goal)
    fingerprints = _fingerprints(facts, defaults)
    sensitive = {}
    assumptions = {}
    simulation = any(store.quads_for_pattern(None, n("simulation"), Literal(True), workflow._iri(goal)))
    coincident = _coincident(store, *review) if review else {}
    runs = set(_indexed(store, fingerprints=fingerprints))
    runs.update(coincident)
    if executions is not None:
        runs.intersection_update(map(workflow._iri, executions))
    supplied = {fact["concept"] for fact in facts.values()}
    for item in records(store, read=read, inactive=inactive, executions=runs):
        port = item["source_port"]
        if (item["conditions"] and not review or item["material"] or "dependencies" not in item
                or item["simulation"] and not simulation
                or port and "resourceState" in port.facets[""]
                or item["actual_concept"] in supplied or item["key"] in facts
                or supplied.intersection(item["default_for"])):
            continue
        plan = NamedNode(item["plan"])
        previous = next(store.quads_for_pattern(plan, n("goalGraph"), None, plan), None)
        if not previous:
            continue
        deps = item["dependencies"]
        if not deps.keys() <= fingerprints.keys():
            continue
        changed = {key for key, value in deps.items() if fingerprints[key] != value}
        if changed:
            allowed = coincident.get(NamedNode(item["execution"]), {})
            indices = {i for i, projected in allowed.items() if changed <= projected}
            if not indices:
                continue
            # Ignore extra certificate fields only. Substituting the prior values
            # must leave the original attribution and contracts unchanged.
            original = context.facts(store, previous.object)
            if any("value" not in original.get(k, {}) for k in changed):
                continue
            substituted = {k: {**facts[k], "value": original[k]["value"]} for k in changed}
            if any(deps[k] != value for k, value in _fingerprints(substituted, defaults).items()):
                continue
            item["review_indices"] = indices
        keys = frozenset(deps)
        for target in (previous.object, workflow._iri(goal)):
            if (target, keys) not in assumptions:
                assumptions[target, keys] = _basis(store, target, keys)
        if assumptions[previous.object, keys] != assumptions[workflow._iri(goal), keys]:
            continue
        depth = ancestors.get(previous.object, len(ancestors))
        if depth == len(ancestors):
            graphs = tuple(item["dependency_graphs"])
            if graphs not in sensitive:
                sensitive[graphs] = _source_sensitive(store, graphs)
            if sensitive[graphs] and (not item["dependencies"] or any(
                facts[k]["source"] in defaults for k in item["dependencies"]
            )):
                continue
        yield depth, item


def candidates(store, goal, *, read, inactive, executions=None, facts=None):
    """Prefer the closest inherited branch, falling back to other compatible studies."""
    choices = {}
    for depth, item in eligible(store, goal, read=read, inactive=inactive, executions=executions,
                                facts=facts):
        key = item["actual_concept"] if item.get("nested") else item["key"]
        choices.setdefault(key, {}).setdefault(depth, []).append(item)
    result = {}
    for key, options in choices.items():
        nearest = options[min(options)]
        if len(nearest) == 1:
            result[key] = dict(nearest[0], automatic=True)
    return result


def witness(source, record):
    if not record or (source["event"] != record["source_event"] or source["artifact"] != record["artifact"]
                      or source["graph"] != record["graph"] or source["component"] != record["component"]
                      or source["checks"] != record["evidence"]):
        return None
    observed = inquiry.decision(record["value"], source["pointer"])
    if (observed["verdict"] != source["verdict"]
            or observed.get("basis") != source["basis"]
            or record.get("dependencies") != source["dependencies"]
            or record["simulation"] != source["simulation"]
            or record["dependency_graphs"] != source["dependency_graphs"]):
        return None
    return {**source, "conditions": sorted(set(record["conditions"]) | set(observed.get("conditions", ())))}


def checked_sources(store, *, read, inactive, failures=None):
    """Reuse the checked returns of one original execution only within this review."""
    items = {}

    def available(iri):
        if iri not in items:
            try:
                items[iri] = deliveries(store, iri, read=read, inactive=inactive)
            except (ValueError, OSError, KeyError) as error:
                if failures is not None:
                    failures[iri] = str(error)
                items[iri] = {}
        return items[iri]

    return available


def _changes(then, now, failures, inactive):
    for prior, current in zip(then, now, strict=True):
        old = {p["event"]: p for p in prior["evidence"]}
        new = {p["event"]: p for p in current["evidence"]}
        changes = []
        for event in sorted(old.keys() - new.keys()):
            proof = old[event]
            pins = {proof["graph"], *proof.get("dependency_graphs", [])}
            reason = "inactive_revision" if pins & inactive else "missing_or_inactive_evidence"
            changes.append({"event": event, "kind": "invalidated", "execution": proof["execution"],
                            "reason": failures.get(proof["execution"], reason)})
        for event in sorted(new.keys() - old.keys()):
            proof = new[event]
            kind = {"fail": "counterexample", "pass": "support"}.get(proof["verdict"], proof["verdict"])
            changes.append({"event": event, "kind": kind, "execution": proof["execution"],
                            "usable": proof["usable"], "conditions": proof["conditions"]})
        if changes or prior["verdict"] != current["verdict"]:
            yield {"proposition": current["proposition"], "then": prior["verdict"],
                   "now": current["verdict"], "evidence": changes}


def recheck(store, execution, *, read, inactive):
    """Read the old judgment and recompute support today without running any component."""
    run = workflow._iri(execution)
    journal = workflow.Journal(store, run)
    judgment = journal.one(run, "judgment", False)
    if not judgment:
        return {"execution": run.value, "judgment": None, "then": None, "now": None}
    original = inquiry.report(journal, judgment)
    accepted = journal.one(judgment, "accepted", False)
    then = {"accepted": workflow._value(accepted) if accepted is not None else None,
            "decisions": original.get("decisions", []), "questions": original.get("questions", [])}
    now = {"decisions": [], "deliveries": [], "premises": [], "questions": [], "changes": []}
    result = {"execution": run.value, "judgment": judgment.value, "then": then, "now": now}
    plan = journal.one(run, "executesPlan")
    _, program, token = workflow.completed_frame(store, run, plan, individual=True)
    failures = {}
    available = checked_sources(store, read=read, inactive=inactive, failures=failures)
    active = available(run.value)
    for edge in sorted(store.quads_for_pattern(None, n("returnedOutput"), None, run), key=str):
        key = journal.one(edge.object, "dataKey").value
        row = active.get(key)
        now["deliveries"].append({
            "key": key, "artifact": journal.one(edge.object, "artifact").value,
            "usable": bool(row and not row["conditions"]),
            "limits": row["conditions"] if row else [failures.get(run.value, "missing_or_inactive_evidence")],
        })
    if not then["decisions"]:
        return result
    obligations = json.loads(program.one(plan, "decisionPlan", graph=plan).value)
    entries = obligations["decisions"]
    events = inquiry._events(program, journal)
    goal = program.one(plan, "goalGraph", graph=plan)
    facts = Facts(store, goal)
    request = SimpleNamespace(graph=goal, questions=[entry["question"] for entry in entries],
                              adopt=set(facts.iris(context.root(facts), n("adopt"))))
    inherited = dict(active)
    for key, (source, old_key) in program.stage_sources.items():
        if value := available(source.value).get(old_key):
            inherited[key] = value
    # Other executions may have supplied an independent proof or a counterexample since then.
    candidates = eligible(store, goal, read=read, inactive=inactive, review=(entries, token))
    current = inquiry.supported(store, request, candidates, inherited)
    for entry, extras in zip(entries, current, strict=True):
        sources = []
        seen = set()
        for source in [*entry["sources"], *extras]:
            if source["graph"] in inactive or set(source.get("dependency_graphs", ())) & inactive:
                continue
            if "execution" in source:
                event = source["event"]
            else:
                event = events.get(source["position"])
                event = event.value if event else None
            if event in seen or source["argument_pointers"] != entry["argument_pointers"]:
                continue
            if source["premises"] and "needs" not in source:
                continue
            seen.add(event)
            sources.append(source)
        entry["sources"] = sources

    def resolve(source):
        if "execution" in source:
            return witness(source, available(source["execution"]).get(source["output"]))
        if source["output"] in active:
            return inquiry._checked(source, events.get(source["position"]), journal, token)

    answers = inquiry.adjudicate(entries, token, resolve)
    now["decisions"] = answers[:obligations["requested"]]
    now["premises"] = answers[obligations["requested"]:]
    now["questions"] = inquiry.questions(now["decisions"])
    now["changes"] = list(_changes(then["decisions"], now["decisions"], failures, inactive))
    return result
