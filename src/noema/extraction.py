"""Re-open checked data dependencies, without exporting a run as an implementation."""

from hashlib import sha256
import json

from pyoxigraph import Literal, NamedNode

from .authoring import Workflow, draft as compile_spec, ref, literal
from .knowledge import Facts, n, read_port
from .stages import ready_plan


def _declaration(facts, owner, direction, local):
    for node in facts.iris(owner, n(direction + "Port")):
        concept, port = read_port(facts, node)
        if port.name == local:
            return concept.value, port
    return local, None


def _port(name, concept, source):
    result = {"name": name, "concept": concept}
    if source is not None:
        for path, facets in source.facets.items():
            target = result
            if path:
                target = {"pointer": path}
                result.setdefault("fields", []).append(target)
            for key, value in facets.items():
                if isinstance(value, NamedNode):
                    target[key] = value.value if key in {"hasUnit", "quantityKind", "subjectType",
                        "subjectVariable", "subjectResource", "subjectInstance", "frame", "resourceState"} else ref(value.value)
                else:
                    target[key] = value.value if isinstance(value, Literal) else str(value)
        for key in ("requiredComponent", "requiredGraph", "requireActivity"):
            if value := source.rules.get(key):
                result[key] = value == Literal(True) if key == "requireActivity" else value.value
    return result


def draft(dataset, *, from_plan, component=None, version="1", open_steps=()):
    plan = ready_plan(dataset, NamedNode(from_plan))
    facts = Facts(dataset, plan)
    (selection,) = facts.values(plan, n("selectedRoute"))
    route = json.loads(selection.value)
    steps = route["steps"]
    opened = set(open_steps)
    if not opened <= set(range(len(steps))):
        raise ValueError("Unknown step position")
    identity = sha256(json.dumps([from_plan, sorted(opened)]).encode()).hexdigest()
    component = component or "urn:noema:extracted:" + identity
    required, produced, pins, calls, checks = {}, {}, {}, [], set()
    blocked = set()
    for step in steps:
        if step["position"] in opened:
            continue
        declaration = Facts(dataset, NamedNode(step["graph"]))
        owner = NamedNode(step["component"])
        pins[str(step["position"])] = step["graph"]
        checks.update(c.value for c in declaration.iris(owner, n("requiresCheck")))
        if step.get("implementation") or step.get("coverage") or any(step["resources"].values()):
            blocked.add("review implementation, coverage and physical transitions")
        if declaration.values(owner, n("effect")) - {n("pure"), n("read")}:
            blocked.add("review effects")
        if step["transforms"]:
            blocked.add("review boundary transformations")
        for local, key in step["input_keys"].items():
            if key not in produced:
                concept, port = _declaration(declaration, owner, "input", local)
                value = _port(key, concept, port)
                if key in required and required[key] != value:
                    blocked.add("reconcile different input contracts")
                if port and {"differentFromPort", "sameSourceAs"} & port.rules.keys():
                    blocked.add("rebind cross-position requirements")
                required[key] = value
        for local, key in step["output_keys"].items():
            produced[key] = _port(key, *_declaration(declaration, owner, "output", local))
        calls.append(step)
    outputs = {}
    for delivery in route["outputs"]:
        key = delivery["data_key"]
        if key not in produced or "mapping" in delivery:
            blocked.add("review external result or conversion")
        outputs[key] = produced.get(key, {"name": key, "concept": delivery["actual"]})
    if facts.values(plan, n("unverified")) or facts.values(plan, n("requiresEvidence")):
        blocked.add("re-establish conditional evidence")
    if not opened:
        checks.update(c.value for c in facts.iris(plan, n("requiresCheck")))
    spec = dict(component=component, version=version, inputs=list(required.values()),
                outputs=list(outputs.values()), dependencies=pins,
                scope="Only the declared contracts of the selected steps; review applicability",
                promise="Deliver " + ", ".join(p["concept"] for p in outputs.values()),
                verification="Recheck each member and independently verify the composed result")
    draft = compile_spec(dataset, spec=spec)
    workflow = Workflow(draft["document"])
    # Do not invent object types or JSON encoding for underspecified native ports.
    for direction, contracts in (("inputPort", required), ("outputPort", outputs)):
        for node in workflow.component[direction]:
            for default in ("valueType", "resource", "encoding"):
                if default not in contracts[node["portName"]]:
                    node.pop(default, None)
    workflow.component["derivedPlan"] = ref(from_plan)
    if not blocked:
        workflow.component["requiresCheck"] = [ref(check) for check in sorted(checks)]
        for step in calls:
            projected = {target for _, target, _ in step["projections"]}
            workflow.step(str(step["position"]), "Invoke", step["input_keys"],
                          {k: v for k, v in step["output_keys"].items() if v not in projected},
                          invokes=ref(step["component"]), usesGraph=ref(step["graph"]))
            for i, (source, dest, rule) in enumerate(step["projections"]):
                workflow.step(f"project-{step['position']}-{i}", "Bound", {"input": source},
                              {"output": dest}, connection=literal(rule))
        workflow.finish(None, {}, {})
    return {**draft, "from_plan": from_plan, "open_steps": sorted(opened), "fixed": list(pins.values()),
            "blocked": sorted(blocked), "recheck": ["scope", "claims", "integration", *sorted(checks)]}
