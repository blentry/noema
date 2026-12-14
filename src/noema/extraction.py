"""Extract an ordinary component, keeping selected obligations on its open positions."""

import json
from fractions import Fraction
from collections import Counter

from pyoxigraph import Literal, NamedNode

from . import context, graph_workspace as ws
from .authoring import Workflow, draft as compile_spec, ref, literal
from .knowledge import Facts, n, read_port
from .stages import ready_plan


def _recipe(facts, component):
    terms = facts.values(component, n("study"))
    if not terms:
        return None
    (term,) = terms
    return json.loads(term.value)


def _merge(node, controls):
    for name, value in controls.items():
        if name in {"activities", "decide", "assumptions", "inputValues", "adoptionBasis"}:
            old = json.loads(node[name]["@value"]) if name in node else type(value)()
            if isinstance(value, list):
                # Reapplying a recipe on a branch must preserve the multiplicity of
                # identical activity requests without requesting extra occurrences.
                already = Counter(map(context.digest, old))
                for item in value:
                    key = context.digest(item)
                    if already[key]:
                        already[key] -= 1
                    else:
                        old.append(item)
            else:
                for key, record in value.items():
                    if old.setdefault(key, record) != record:
                        raise ValueError(f"Conflicting fixed {name} at {key}")
            node[name] = literal(old)
        elif isinstance(value, list):
            items = node.setdefault(name, [])
            items.extend(v for v in value if v not in items)
        elif node.setdefault(name, value) != value:
            raise ValueError(f"Conflicting fixed {name}")


def expand(dataset, node):
    """Attach obligations only for processes explicitly selected in this question."""
    selected = {g["@id"] for g in node.get("adopt", ())}
    for port in node.get("requiredPort", ()):
        if "requiredGraph" in port:
            selected.add(port["requiredGraph"]["@id"])
        elif "requiredComponent" in port:
            target = NamedNode(port["requiredComponent"]["@id"])
            graphs = {
                q.graph_name.value
                for q in dataset.quads_for_pattern(target, n("study"), None, None)
                if ws.is_available(dataset, q.graph_name, "knowledge")
            }
            if len(graphs) == 1:
                selected.update(graphs)
    for graph in sorted(selected):
        if not any(dataset.quads_for_pattern(None, n("study"), None, NamedNode(graph))):
            continue
        facts = Facts(dataset, graph)
        for root in facts.rows:
            if recipe := _recipe(facts, root):
                _merge(node, recipe["controls"])


def _controls_match(goal, controls, obligations):
    root = context.root(goal)
    for name, expected in controls.items():
        if name == "availablePort":
            for port in expected:
                if "fromExecution" not in port:
                    continue
                key = NamedNode(port["@id"])
                if any(
                    goal.values(key, n(field)) != {NamedNode(port[field]["@id"])}
                    for field in ("fromExecution", "fromKey")
                ):
                    return False
        elif name in {"activities", "decide", "assumptions"}:
            actual = context.read_json(goal, name, [])
            if Counter(map(context.digest, expected)) - Counter(map(context.digest, actual)):
                return False
            if name == "assumptions":
                fixed = {i["name"]: context.digest(i["value"]) for i in expected}
                if any(
                    i["name"] in fixed and fixed[i["name"]] != context.digest(i["value"])
                    for i in actual
                ):
                    return False
            if name == "activities" and not (obligations or {}).get("activities"):
                return False
        elif name in {"inputValues", "adoptionBasis"}:
            actual = context.read_json(goal, name, {})
            if any(context.digest(actual.get(k)) != context.digest(v) for k, v in expected.items()):
                return False
        elif name == "simulation":
            if (Literal(True) in goal.values(root, n(name))) != expected:
                return False
        elif name == "hardConstraint":
            from .goal import _description

            actual = [_description(goal, term) for term in goal.values(root, n(name))]
            if any(value not in actual for value in expected):
                return False
        elif isinstance(expected, list):
            if not {NamedNode(v["@id"]) for v in expected} <= goal.values(root, n(name)):
                return False
        elif Literal(expected) not in goal.values(root, n(name)):
            return False
    return True


def check(goal, proofs, goals, obligations, facts_by_graph):
    """Check the concrete producers, even when the component is only an intermediate."""
    if goal.values(context.root(goal), n("study")):
        from .studies import check_bindings

        issue = check_bindings(goal, proofs, goals)
        if issue:
            return issue
    for step in proofs:
        owner = facts_by_graph[NamedNode(step["graph"])]
        recipe = _recipe(owner, NamedNode(step["component"]))
        if not recipe:
            continue
        if not _controls_match(goal, recipe["controls"], obligations):
            return {"reason": "missing_study_obligations", "graph": step["graph"]}
        if issue := _check_bindings(step, recipe, proofs, obligations, facts_by_graph):
            return {"reason": issue, "graph": step["graph"]}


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
                    target[key] = (
                        value.value
                        if key
                        in {
                            "hasUnit",
                            "quantityKind",
                            "subjectType",
                            "subjectVariable",
                            "subjectResource",
                            "subjectInstance",
                            "frame",
                            "resourceState",
                        }
                        else ref(value.value)
                    )
                elif isinstance(value, Fraction):
                    number = int(value) if value.denominator == 1 else float(value)
                    if Fraction(str(number)) != value:
                        raise ValueError(f"Inexact numeric endpoint on {name}")
                    target[key] = number
                else:
                    target[key] = value.value
        if source.schema is not None:
            result["schema"] = source.schema
        for key in ("requiredComponent", "requiredGraph", "requireActivity", "preferGiven"):
            if value := source.rules.get(key):
                result[key] = value == Literal(True) if isinstance(value, Literal) else value.value
    return result


def _plans(dataset, source, receipt):
    if (source is None) == (receipt is None):
        raise ValueError("Extract from one receipt or an ordered set of checked plans")
    if receipt:
        from .work import _read

        record = _read(dataset, receipt)
        source = record["summary"]["plans"]
        rounds = record["records"]["rounds"]
        if [
            r["plan"]["plan_graph"]
            for r in rounds
            if r.get("plan") and r["plan"]["status"] == "ready"
        ] != source:
            raise ValueError("Receipt and recorded plans disagree")
    if isinstance(source, str):
        source = [source]
    if not source or len(set(source)) != len(source):
        raise ValueError("Expected distinct checked plans")
    return source


def _controls(goal):
    from .goal import _description

    root = context.root(goal)
    for field in (
        "adopt",
        "acceptance",
        "usesGraph",
        "scope",
        "componentType",
        "requiresCheck",
        "requiresEvidence",
        "minimize",
        "maximize",
    ):
        if terms := goal.iris(root, n(field)):
            yield field, [ref(t.value) for t in terms]
    for field in ("activities", "decide", "assumptions", "adoptionBasis"):
        if value := context.read_json(goal, field, None):
            yield field, value
    if terms := goal.values(root, n("hardConstraint")):
        yield "hardConstraint", [_description(goal, node) for node in sorted(terms, key=str)]
    if terms := goal.values(root, n("selection")):
        yield "selection", next(iter(terms)).value
    if Literal(True) in goal.values(root, n("simulation")):
        yield "simulation", True


def _source_plan(dataset, execution):
    run = NamedNode(execution)
    (link,) = dataset.quads_for_pattern(run, n("executesPlan"), None, run)
    return link.object.value


def _read_plans(dataset, plans, blocked):
    """Only an explicit execution/key link joins two rounds. Same keys alone prove nothing."""
    from .goal import _description

    steps, controls, supplies, outputs, producers = [], {}, {}, {}, {}
    derivations = []
    for iri in plans:
        plan = ready_plan(dataset, NamedNode(iri))
        header = Facts(dataset, plan)
        (selection,) = header.values(plan, n("selectedRoute"))
        (original,) = header.iris(plan, n("goalGraph"))
        goal = Facts(dataset, original)
        route = json.loads(selection.value)
        if header.values(plan, n("unverified")):
            blocked.add("re-establish unverified evidence")
        for name, value in _controls(goal):
            if name in controls and controls[name] != value:
                if name == "activities":
                    controls[name].extend(value)
                elif isinstance(value, list):
                    controls[name].extend(v for v in value if v not in controls[name])
                else:
                    blocked.add(f"incompatible fixed {name}")
            else:
                controls[name] = value
        values = context.read_json(goal, "inputValues", {})
        for key, (concept, port) in context.positions(dataset, goal, "available").items():
            if key not in values:
                continue
            fact = {**values[key], "parameter": False}
            description = _description(goal, port.node)
            description.update({"@type": "Port", "@id": key, "dataKey": ref(key)})
            if key in supplies and supplies[key][0]["value"] != fact["value"]:
                blocked.add(f"separate differing facts at {key}")
            supplies[key] = fact, concept.value, description
        offset = len(steps)
        obligations = route.get("inquiry", {})
        derivations.extend(
            {**d, "position": d["position"] + offset} for d in obligations.get("derivations", ())
        )
        for step in route["steps"]:
            pos = step["position"]
            step["nested_study"] = any(
                dataset.quads_for_pattern(
                    NamedNode(step["component"]), n("study"), None, NamedNode(step["graph"])
                )
            )
            step["activity"] = [
                a for a in obligations.get("activities", ()) if a["position"] == pos
            ]
            step["decision"] = any(
                s.get("position") == pos
                for d in obligations.get("decisions", ())
                for s in d["sources"]
            )
            step["position"] += offset
            for wire in step["inputs"]:
                if "position" in wire:
                    wire["position"] += offset
                elif "execution" in wire:
                    origin = _source_plan(dataset, wire["execution"]), wire["key"]
                    if origin in producers:
                        wire["position"], wire["output"] = producers[origin]
                        old = wire["data_key"]
                        wire["data_key"] = wire["key"]
                        for name, key in step["input_keys"].items():
                            if key == old:
                                step["input_keys"][name] = wire["key"]
                        outputs.pop(origin, None)
                    else:
                        key = wire["data_key"]
                        supplies[key] = (
                            None,
                            wire["actual"],
                            {
                                "@type": "Port",
                                "@id": key,
                                "portName": key,
                                "dataKey": ref(key),
                                "concept": ref(wire["actual"]),
                                "fromExecution": ref(wire["execution"]),
                                "fromKey": ref(wire["key"]),
                            },
                        )
            for name, key in step["output_keys"].items():
                producers[iri, key] = step["position"], name
            steps.append(step)
        for item in route["outputs"]:
            key = item["data_key"]
            if (iri, key) in producers:
                item["position"] += offset
                outputs[iri, key] = item
            elif (
                "execution" not in item
                or (_source_plan(dataset, item["execution"]), item["key"]) not in producers
            ):
                blocked.add("an output has no producer in these plans")
    return steps, controls, supplies, list(outputs.values()), derivations


def _bindings(step):
    return {
        local: next(w for w in step["inputs"] if w.get("mapped_key", w["data_key"]) == key)
        for local, key in step["input_keys"].items()
    }


def _check_bindings(wrapper, recipe, proofs, obligations, facts):
    """Reconstruct open dependencies from the selected route, never from the author's example."""
    wires = _bindings(wrapper)
    pending = [(index, wires[local]) for local, index in recipe["boundary"].items()]
    matches = {}
    while pending:
        index, wire = pending.pop()
        if "position" not in wire:
            return "missing_study_call"
        actual = proofs[wire["position"]]
        if index in matches:
            if matches[index] != actual["position"]:
                return "different_study_occurrence"
            continue
        matches[index] = actual["position"]
        slot = recipe["slots"][str(index)]
        if any(actual.get(k) != v for k, v in slot["fixed"].items()):
            return "fixed_study_method"
        if actual.get("coverage", []) != slot["coverage"]:
            return "changed_study_coverage"
        checks = {
            check
            for k, owner in [("graph", "component"), ("implementation_graph", "implementation")]
            if k in actual
            for check in facts[NamedNode(actual[k])].values(
                NamedNode(actual[owner]), n("requiresCheck")
            )
        }
        if slot["checked"] and not checks:
            return "unchecked_study_method"
        if slot["activities"] and not all(
            any(
                a["position"] == actual["position"] and a.get("name") == activity.get("name")
                for a in (obligations or {}).get("activities", ())
            )
            for activity in slot["activities"]
        ):
            return "missing_study_activity"
        inputs = _bindings(actual)
        if len(slot["inputs"]) != len(inputs):
            return "changed_study_input"
        for name, expected in slot["inputs"].items():
            choices = [v for v in inputs.values() if v["required"] == expected["concept"]]
            source = (
                inputs.get(name) if name in inputs else choices[0] if len(choices) == 1 else None
            )
            if not source or source["required"] != expected["concept"]:
                return "changed_study_input"
            if "position" in expected:
                pending.append((expected["position"], source))
            elif source["data_key"] != expected["key"] or "position" in source:
                return "changed_study_source"
    for derivation in recipe["derivations"]:
        if derivation["position"] not in matches or not obligations:
            return "missing_study_derivation"
        binding = {
            "position": matches[derivation["position"]],
            "activity": derivation["activity"],
            "key": wrapper["output_keys"][derivation["key"]],
        }
        if binding not in obligations.setdefault("derivations", []):
            obligations["derivations"].append(binding)


def _exposed(steps, methods, implementations, removed):
    # Leave fresh activities, proof providers and joint implementations visible to
    # the normal planner so each receives its own actual event and evidence.
    exposed = methods | implementations
    for step in reversed(steps):
        if (
            step["activity"]
            or step["decision"]
            or step["nested_study"]
            or step.get("coverage")
            or step.get("implementation")
            or step["position"] in exposed
            or any(step["resources"].values())
        ):
            exposed.add(step["position"])
            exposed.update(w["position"] for w in step["inputs"] if "position" in w)
    if exposed & removed:
        raise ValueError("Cannot remove a required activity or proof dependency")
    return exposed


def _sources(dataset, steps, exposed, opened, methods, implementations):
    slots, ports, checks, pins, effects = {}, {}, set(), set(), set()
    for step in steps:
        pos = step["position"]
        if pos in opened:
            continue
        facts = Facts(dataset, step["graph"])
        owner = NamedNode(step["component"])
        fixed = {}
        if pos not in methods:
            fixed.update(component=step["component"], graph=step["graph"])
            pins.add(step["graph"])
            if pos not in implementations:
                fixed.update(
                    implementation=step.get("implementation"),
                    implementation_graph=step.get("implementation_graph"),
                )
                if step.get("implementation_graph"):
                    pins.add(step["implementation_graph"])
        required = facts.iris(owner, n("requiresCheck"))
        if step.get("implementation_graph"):
            required += Facts(dataset, step["implementation_graph"]).iris(
                NamedNode(step["implementation"]), n("requiresCheck")
            )
        if pos in exposed:
            slots[str(pos)] = {
                "fixed": fixed,
                "checked": bool(required),
                "activities": step["activity"],
                "coverage": step["coverage"],
                "inputs": {
                    name: {
                        "key": w["data_key"],
                        "concept": w["required"],
                        **({"position": w["position"]} if "position" in w else {}),
                    }
                    for name, w in _bindings(step).items()
                },
            }
        else:
            checks.update(c.value for c in required)
            effects.update(facts.values(owner, n("effect")) or {None})
        for name, key in step["output_keys"].items():
            if key in ports:
                raise ValueError(f"Duplicate result position across plans: {key}")
            ports[key] = _port(key, *_declaration(facts, owner, "output", name))
    return slots, ports, checks, pins, effects


def _compile(workflow, calls, constants, checks, passthrough, save_blob):
    workflow.component["requiresCheck"] = [ref(c) for c in sorted(checks)]
    for i, (key, fact) in enumerate(sorted(constants.items())):
        raw = json.dumps(fact["value"], sort_keys=True, allow_nan=False).encode()
        workflow.step(
            f"fixed-{i}",
            "Data",
            source=ref("urn:noema:blob:" + save_blob(raw)),
            resultKey=key,
            mediaType="application/json",
        )
    for step in calls:
        projected = {target for _, target, _ in step["projections"]}
        workflow.step(
            str(step["position"]),
            "Invoke",
            step["input_keys"],
            {k: v for k, v in step["output_keys"].items() if v not in projected},
            invokes=ref(step["component"]),
            usesGraph=ref(step["graph"]),
        )
        for i, (source, dest, rule) in enumerate(step["projections"]):
            workflow.step(
                f"project-{step['position']}-{i}",
                "Bound",
                {"input": source},
                {"output": dest},
                connection=literal(rule),
            )
    for i, key in enumerate(passthrough):
        workflow.step(
            f"return-{i}",
            "Bound",
            {"input": key},
            {"output": key},
            connection=literal({"pointer": ""}),
        )
    workflow.finish(None, {}, {})


def draft(
    dataset,
    *,
    from_plan=None,
    from_receipt=None,
    component=None,
    version="1",
    open_steps=None,
    open_facts=None,
    open_methods=(),
    open_implementations=(),
    save_blob=None,
):
    plans = _plans(dataset, from_plan, from_receipt)
    blocked = set()
    steps, controls, supplies, deliveries, derivations = _read_plans(dataset, plans, blocked)
    opened, methods, implementations = map(
        set, (open_steps or (), open_methods, open_implementations)
    )
    if not (opened | methods | implementations) <= set(range(len(steps))):
        raise ValueError("Unknown step position")
    if (opened & (methods | implementations)) or methods & implementations:
        raise ValueError("Open a step, method or implementation only once")
    # An explicit step cut exposes the resulting data boundary. Other extractions
    # keep every fact fixed until the author names it.
    facts = set(supplies if open_steps is not None and open_facts is None else open_facts or ())
    if not facts <= supplies.keys():
        raise ValueError(f"Unknown fact positions: {sorted(facts - supplies.keys())}")
    options = dict(
        plans=plans,
        open_steps=sorted(opened),
        open_facts=sorted(facts),
        open_methods=sorted(methods),
        open_implementations=sorted(implementations),
    )
    if from_receipt:
        options["from_receipt"] = from_receipt
    component = component or "urn:noema:extracted:" + context.digest(options)
    exposed = _exposed(steps, methods, implementations, opened)
    slots, produced, checks, pins, effects = _sources(
        dataset, steps, exposed, opened, methods, implementations
    )
    calls = [s for s in steps if s["position"] not in opened | exposed]
    required, outputs, boundary, constants = {}, {}, {}, {}

    def expose(key, position):
        requirement = {**produced[key], "requireActivity": True}
        fixed = slots[str(position)]["fixed"]
        if fixed:
            requirement.update(requiredComponent=fixed["component"], requiredGraph=fixed["graph"])
        required[key] = requirement
        boundary[key] = position

    external = {
        s["data_key"] for pos in exposed for s in steps[pos]["inputs"] if "position" not in s
    }
    for key, (value, concept, description) in supplies.items():
        if key in facts:
            continue
        if key in external or value is None:
            controls.setdefault("availablePort", []).append(description)
            if ref(concept) not in controls.setdefault("available", []):
                controls["available"].append(ref(concept))
            if value is not None:
                controls.setdefault("inputValues", {})[key] = value
        elif value is not None:
            constants[key] = value
    for step in calls:
        declaration = Facts(dataset, step["graph"])
        owner = NamedNode(step["component"])
        if step["transforms"]:
            blocked.add("review boundary transformations")
        locals_by_node = {}
        relationships = []
        for local, wire in _bindings(step).items():
            key = step["input_keys"][local]
            concept, port = _declaration(declaration, owner, "input", local)
            if port:
                locals_by_node[port.node] = key
                relationships.extend(
                    (key, rule, port.rules[rule])
                    for rule in {"sameSourceAs", "differentFromPort"} & port.rules.keys()
                )
            if wire.get("position") in exposed:
                expose(key, wire["position"])
            elif key not in produced and key not in constants:
                contract = _port(key, concept, port)
                if required.setdefault(key, contract) != contract:
                    blocked.add("reconcile different input contracts")
        for key, rule, other in relationships:
            peer = locals_by_node[other]
            if key in required and peer in required:
                required[key][rule] = peer
            elif key in required or peer in required:
                blocked.add("rebind cross-position requirements")
    passthrough = []
    for item in deliveries:
        key = item["data_key"]
        if key not in produced or "mapping" in item:
            blocked.add("review external result or conversion")
        outputs[key] = produced.get(key, {"name": key, "concept": item["actual"]})
        if item.get("position") in exposed:
            expose(key, item["position"])
            passthrough.append(key)
    if not outputs:
        raise ValueError("No selected delivery to expose")
    if any(d["key"] not in outputs for d in derivations):
        blocked.add("retain the intermediate subject of an activity proof")
    if effects - {None, Literal("pure"), Literal("read")}:
        blocked.add("explicitly request real actions")
    spec = dict(
        component=component,
        version=version,
        inputs=list(required.values()),
        outputs=list(outputs.values()),
        dependencies={str(i): g for i, g in enumerate(sorted(pins))},
        scope="Use only within the fixed assumptions, source relations and declared contracts",
        promise="Deliver " + ", ".join(p["concept"] for p in outputs.values()),
        verification="Recheck each binding and member, then verify the composed result independently",
    )
    if None not in effects and not blocked:
        spec["effect"] = "read" if Literal("read") in effects else "pure"
    result = compile_spec(dataset, spec=spec)
    workflow = Workflow(result["document"])
    for direction, contracts in (("inputPort", required), ("outputPort", outputs)):
        for node in workflow.component[direction]:
            for default in ("valueType", "resource", "encoding"):
                if default not in contracts[node["portName"]]:
                    node.pop(default, None)
    workflow.component["derivedPlan"] = [ref(g) for g in plans]
    workflow.component["study"] = literal(
        {
            **options,
            "slots": slots,
            "boundary": boundary,
            "derivations": derivations,
            "controls": controls,
            "constants": constants,
        }
    )
    if not blocked:
        _compile(workflow, calls, constants, checks, passthrough, save_blob)
    return {
        **result,
        **options,
        "fixed": sorted(pins),
        "blocked": sorted(blocked),
        "recheck": ["scope", "claims", "integration", *sorted(checks)],
    }
