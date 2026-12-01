"""Run pinned project steps and assess deliveries against separately pinned references."""

from . import execution, semantics
from .composition import expand
from .project_search import port, registered_source
from .python_binding import call
from .store import Problem, digest, encode


def unpack(store, artifact):
    if artifact["encoding"] == "bytes":
        return store.read(artifact["blob_ref"])
    return store.get(artifact["blob_ref"])


def pack(store, value, spec):
    raw = isinstance(value, bytes)
    validation_port = dict(port(spec), name="output")
    semantics.validate_bytes(
        value if raw else encode(value), validation_port, "bytes" if raw else "json"
    )
    return {
        "type": spec,
        "encoding": "bytes" if raw else "json",
        "blob_ref": store.blob(value) if raw else store.put(value),
    }


def registered_call(store, manifest, step, inputs, parameters, budget_owner, call_id, input_ports):
    """Use the component evaluator, including nested contracts, fixed children and per-node trace."""
    component = store.get(step["component_ref"])
    if store.status(component["id"], component["version"]) == "withdrawn":
        raise Problem("environment", f"{component['id']} is withdrawn")
    refs = component["vocabulary_refs"]
    with semantics.use(store, manifest["registry_key"], refs):
        material_refs = {}
        for p in component["interface"]["inputs"]:
            name = p["name"]
            supplied = port(input_ports[name])
            # Project-local representation names can wrap individual rows for mapped calls.
            # Engineering facts come from the supplying artifact, never the requested input.
            spec = dict(registered_source(supplied, p), name=name, direction="out")
            if "tolerated_input" in spec:
                spec["possible_output"] = spec.pop("tolerated_input")
            mismatch = semantics.facet_mismatch(spec, p)
            if mismatch:
                raise Problem("interface_mismatch", f"{step['id']}.{name}: {mismatch}")
            val = inputs[name]
            media = "application/octet-stream" if isinstance(val, bytes) else "application/json"
            material_refs[name] = store.material(
                store.blob(val if isinstance(val, bytes) else encode(val)), spec, media, refs
            )
        catalog = store.catalog(manifest["registry_key"])
        implementation = next(
            r for r in component["realizations"] if r["id"] == step["realization"]
        )
        if parameters:
            raise Problem(
                "invalid_request", "Registered component parameters are pinned by its realization"
            )
        root, _ = expand(component, catalog, "root", implementation["id"])
        root["inputs"] = material_refs
        root["goal_outputs"] = {p["name"]: p["name"] for p in component["interface"]["outputs"]}
        goal = {
            "target": component["title"],
            "outputs": component["interface"]["outputs"],
            "acceptance": [],
            "vocabulary_refs": refs,
        }
        # The evaluator still checks all component contracts. Project claims are checked separately.
        goal_ref = store.record_goal(goal)
        scope = {
            "registry_key": manifest["registry_key"],
            "vocabulary_refs": refs,
            "rules_ref": semantics.rules_ref(store),
        }
        frozen = {
            "kind": "frozen",
            "purpose": "exploratory",
            "goal_ref": goal_ref,
            "registry_key": manifest["registry_key"],
            "semantics_ref": store.put(scope),
            "semantic_rules_ref": scope["rules_ref"],
            "vocabulary_refs": refs,
            "root": root,
            "plan_ref": store.put(root),
            "handoff_steps": [],
            "project_material_refs": list(material_refs.values()),
            "dependencies": execution._dependencies(store, root, []),
            "budget": {k: manifest["budget"][k] for k in ("expansions", "wall_ms")},
        }
        frozen_ref = execution._record_frozen(store, frozen)
        job = execution.run(
            store, {"frozen_plan_ref": frozen_ref}, call_id, budget_owner=budget_owner
        )
        state = execution.inspect(store, "status", job)
        if state.get("stop_reason") == "budget_exhausted":
            raise execution.Paused("budget_exhausted")
        if state["status"] == "waiting":
            raise Problem(
                "environment",
                f"Component execution {job['execution_ref']}: {state.get('stop_reason', '')}",
            )
        if state["status"] != "succeeded":
            raise Problem("guarantee_shortfall", state.get("stop_reason", state["status"]))
        trace = execution.inspect(store, "trace", job)["trace"]
        return {
            k: unpack(
                store,
                {
                    "blob_ref": store.get(r)["blob_ref"],
                    "encoding": semantics.current()
                    .author(refs)
                    .encoding(store.get(r)["port"]["type"]),
                },
            )
            for k, r in trace["outputs"].items()
        }, job["execution_ref"]


def evaluate(store, manifest, step, artifacts, params, budget_owner, key, action_key=None):
    inputs = {name: unpack(store, artifact) for name, artifact in artifacts.items()}
    if "component_ref" in step:
        input_ports = {name: artifact["type"] for name, artifact in artifacts.items()}
        sequences = (
            {k: v for k, v in inputs.items() if isinstance(v, list)} if step.get("map") else {}
        )
        lengths = {len(v) for v in sequences.values()}
        if len(lengths) > 1 or (step.get("map") and not lengths):
            raise Problem("interface_mismatch", "A mapped call needs arrays of equal length")
        count = lengths.pop() if sequences else 1
        outputs = {k: [] for k in step["outputs"]}
        executions = []
        for i in range(count):
            row = {k: (v[i] if k in sequences else v) for k, v in inputs.items()}
            values, job = registered_call(
                store, manifest, step, row, params, budget_owner, digest([key, i]), input_ports
            )
            executions.append(job)
            for k, v in values.items():
                outputs[k].append(v)
        return (outputs if sequences else {k: v[0] for k, v in outputs.items()}), executions
    binding = {"modules": step.get("modules", {})}
    values = call(
        store,
        step["source_ref"],
        step.get("function", "run"),
        inputs,
        params,
        binding,
        action_key=action_key,
    )
    if not isinstance(values, dict) or values.keys() != step["outputs"].keys():
        raise Problem(
            "interface_mismatch", f"{step['id']}: result differs from declared output ports"
        )
    return values, []


def check_deliveries(store, manifest, route, outputs, used_sources, consumed_holdouts):
    materials = {k: unpack(store, v) for k, v in manifest["materials"].items()}
    judgments = []
    for check in manifest["checks"]:
        spec = check["output"]
        reference_ref = check.get("reference_ref")
        holdouts = check.get("holdout_refs", [])
        if holdouts:
            reference_ref = next((ref for ref in holdouts if ref not in consumed_holdouts), None)
        verdict, reason = "unknown", "An independent checker and reference are required"
        sources = {check.get("source_ref"), *check.get("modules", {}).values()}
        if check.get("source_ref") and reference_ref and not sources.intersection(used_sources):
            params = {
                "reference": store.get(reference_ref),
                "parameters": route["parameters"],
                "bindings": route["bindings"],
                "dependencies": check.get("dependencies", {}),
            }
            try:
                result = call(
                    store,
                    check["source_ref"],
                    check.get("function", "check"),
                    {"output": unpack(store, outputs[spec]), "materials": materials},
                    params,
                    {"modules": check.get("modules", {})},
                )
                if isinstance(result, dict):
                    verdict, reason = result["verdict"], result["reason"]
                elif type(result) is bool:
                    verdict, reason = (
                        ("supported", "Independent check passed")
                        if result
                        else ("refuted", "Independent check failed")
                    )
                if verdict not in (
                    "supported",
                    "conditional",
                    "refuted",
                    "unknown",
                ) or not isinstance(reason, str):
                    verdict, reason = "unknown", "Checker returned no usable judgment"
                if check.get("axis") == "validation":
                    from .measurement import compare_reference

                    target = next(
                        port(item)
                        for item in manifest["outputs"]
                        if port(item).get("name", port(item)["type"]) == spec
                    )
                    value = unpack(store, outputs[spec])
                    measured = compare_reference(
                        store,
                        params["reference"],
                        [dict(target, name=spec)],
                        [artifact["blob_ref"] for artifact in manifest["materials"].values()],
                        {spec: value},
                    )
                    if measured is None or verdict != "supported":
                        verdict, reason = (
                            "unknown",
                            "The measurement and its uncertainty do not establish this claim",
                        )
                    elif measured is False:
                        verdict, reason = (
                            "refuted",
                            "The measured interval falls outside the declared tolerance",
                        )
            except Exception as err:
                verdict, reason = "unknown", f"{type(err).__name__}: {err}"
        record = {
            "claim": check["id"],
            "output": spec,
            "axis": check.get("axis", "verification"),
            "verdict": verdict,
            "reason": reason,
            "conditions": check.get("conditions", []),
            "method_ref": check.get("source_ref"),
            "reference_ref": reference_ref,
            "held_out": bool(holdouts),
            "material_refs": {k: v["blob_ref"] for k, v in manifest["materials"].items()},
            "output_ref": outputs[spec]["blob_ref"],
            "route_ref": route["route_ref"],
        }
        judgments.append(dict(record, judgment_ref=store.put(record)))
    for spec in manifest["outputs"]:
        typ = port(spec).get("name", port(spec)["type"])
        if not any(c["output"] == typ for c in manifest["checks"]):
            judgments.append(
                {
                    "output": typ,
                    "verdict": "unknown",
                    "reason": "Supply independent acceptance criteria",
                }
            )
    return judgments


def library_judgment(store, manifest, route, check, prior):
    """Reuse a qualified independent judgment only for the selected call's actual inputs."""
    from .eligibility import eligibility

    if "predicate" not in check or prior["verdict"] != "unknown" or check.get("source_ref"):
        return prior
    index = next(
        i
        for i, spec in enumerate(manifest["outputs"])
        if port(spec).get("name", port(spec)["type"]) == check["output"]
    )
    node, _ = route["bindings"][f"$goal/{index}"]
    step = manifest["steps"].get(node, {})
    calls = route.get("step_executions", {}).get(node, [])
    if not step.get("component_ref") or not calls:
        return prior
    evidence = set()
    claim = dict(check["predicate"], axis=check.get("axis", "verification"))
    for job in calls:
        trace = execution.inspect(store, "trace", {"execution_ref": job})["trace"]
        support = eligibility(
            store, step["component_ref"], step["realization"], [claim], trace["inputs"]
        )
        if support["status"] != "qualified":
            return prior
        evidence.update(support["evidence_refs"])
    record = {k: v for k, v in prior.items() if k != "judgment_ref"}
    record.update(
        verdict="supported",
        reason="Existing independent judgments cover these inputs and this claim",
        evidence_refs=sorted(evidence),
        method_ref=claim["check_ref"],
        predicate=claim,
    )
    return dict(record, judgment_ref=store.put(record))
