"""Run pinned project steps and assess deliveries against separately pinned references."""

from . import execution, semantics
from .composition import expand
from .callgraph import walk
from . import evidence
from .project_search import port, registered_source
from .python_binding import call
from .store import Problem, digest, encode


def unpack(store, artifact):
    if artifact["encoding"] == "bytes":
        return store.read(artifact["blob_ref"])
    return store.get(artifact["blob_ref"])


def pack(store, value, spec):
    encoding = port(spec).get("encoding", "json")
    if isinstance(value, bytes) != (encoding == "bytes"):
        raise Problem("interface_mismatch", f"Output requires {encoding} encoding")
    raw = value if encoding == "bytes" else encode(value)
    semantics.validate_bytes(raw, dict(port(spec), name="output"), encoding)
    return {"type": spec, "encoding": encoding, "blob_ref": store.blob(raw)}


def observed_artifact(store, blob_ref, spec):
    encoding = port(spec).get("encoding", "json")
    semantics.validate_bytes(store.read(blob_ref), dict(port(spec), name="observation"), encoding)
    return {"type": spec, "encoding": encoding, "blob_ref": blob_ref}


def registered_call(
    store, manifest, step, inputs, parameters, budget_owner, call_id, artifacts, observed
):
    """Use the component evaluator, including nested contracts, fixed children and per-node trace."""
    component = store.get(step["component_ref"])
    if store.status(component["id"], component["version"]) == "withdrawn":
        raise Problem("environment", f"{component['id']} is withdrawn")
    refs = component["vocabulary_refs"]
    with semantics.use(store, manifest["registry_key"], refs):
        material_refs = {}
        for p in component["interface"]["inputs"]:
            name = p["name"]
            supplied = port(artifacts[name]["type"])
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
            origin = {
                k: artifacts[name][k]
                for k in ("acquisition_id", "partition")
                if k in artifacts[name]
            }
            material_refs[name] = store.material(
                store.blob(val if isinstance(val, bytes) else encode(val)),
                spec,
                media,
                refs,
                origin=origin,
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
        request = {"frozen_plan_ref": frozen_ref}
        if observed:
            job_ref = digest(
                {"kind": "execution", "frozen_plan_ref": frozen_ref, "request_key": call_id}
            )
            state = execution._job(store, job_ref)
            path = state.get("pending_step")
            if state.get("reason") != "outcome_unknown:" + observed["action_key"] or not path:
                raise Problem("invalid_request", "Observation must match this component action")
            node = dict(walk(root))[path]
            child = store.get(node["component_ref"])
            descriptors = {}
            for output in child["interface"]["outputs"]:
                name = output["name"]
                if name not in observed["outputs"]:
                    raise Problem(
                        "interface_mismatch", "The observation is missing a component output"
                    )
                blob_ref = observed["outputs"][name]
                encoding = (
                    semantics.current().author(child["vocabulary_refs"]).encoding(output["type"])
                )
                media = "application/json" if encoding == "json" else "application/octet-stream"
                descriptors[name] = store.material(
                    blob_ref, output, media, child["vocabulary_refs"]
                )
            if descriptors.keys() != observed["outputs"].keys():
                raise Problem("interface_mismatch", "Unexpected observed component outputs")
            request["observed_action"] = dict(observed, outputs=descriptors)
        job = execution.run(store, request, call_id, budget_owner=budget_owner)
        state = execution.inspect(store, "status", job)
        reason = state.get("stop_reason", "")
        if reason == "budget_exhausted":
            raise execution.Paused("budget_exhausted")
        if state["status"] != "succeeded":
            code = "environment" if state["status"] == "waiting" else "guarantee_shortfall"
            if reason.startswith("outcome_unknown:"):
                code = "outcome_unknown"
            error = Problem(code, reason or state["status"])
            error.execution_ref = job["execution_ref"]
            if code == "outcome_unknown":
                error.action_key = reason.removeprefix("outcome_unknown:")
            raise error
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


def evaluate(
    store, manifest, step, artifacts, params, budget_owner, key, action_key=None, *, observed=None
):
    inputs = {name: unpack(store, artifact) for name, artifact in artifacts.items()}
    if "component_ref" in step:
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
                store,
                manifest,
                step,
                row,
                params,
                budget_owner,
                digest([key, i]),
                artifacts,
                observed,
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


def _inputs_for(manifest, route, output):
    """Trace the selected output back to the materials actually supplied to it."""
    bindings = route["bindings"]
    index = next(
        i
        for i, p in enumerate(manifest["outputs"])
        if port(p).get("name", port(p)["type"]) == output
    )
    root = bindings.get(f"$goal/{index}")
    materials = manifest["materials"]
    found = {}
    pending = [root] if root else []
    visited = set()
    while pending:
        node, name = pending.pop()
        if node == "material":
            if name not in found:
                found[name] = materials[name]
                pending.extend(
                    ("material", parent) for parent in materials[name].get("derived_from", [])
                )
        elif node not in visited:
            visited.add(node)
            pending.extend(v for dst, v in bindings.items() if dst.rsplit("/", 1)[0] == node)
    return found


def _independence(store, check, reference, inputs, development_refs):
    identity = evidence.content_key(store, reference)
    if any(identity == evidence.content_key(store, ref) for ref in development_refs):
        return "The final reference was used by a development check", []
    holdout = check["holdout_origins"][reference]
    conditions = evidence.missing_acquisitions(inputs.values())
    for artifact in inputs.values():
        if evidence.content_key(store, artifact["blob_ref"]) == identity:
            return "The final reference also supplied the calculation", []
        origin = artifact.get("acquisition_id")
        if origin == holdout["acquisition_id"]:
            if check.get("independence") != "declared_partition":
                return "The input and final reference share an acquisition", []
            if not (
                artifact.get("partition")
                and holdout.get("partition")
                and artifact["partition"] != holdout["partition"]
            ):
                return "The declared input and final partitions must be distinct", []
            conditions.append(
                "The predeclared partitions are disjoint and the sampling design applies"
            )
    return None, conditions


def _check_answer(result):
    if type(result) is bool:
        return (
            ("supported", "Independent check passed")
            if result
            else ("refuted", "Independent check failed")
        )
    if isinstance(result, dict):
        verdict = result.get("verdict")
        reason = result.get("reason")
        if verdict in {"supported", "refuted", "conditional", "unknown"} and isinstance(
            reason, str
        ):
            return verdict, reason
    return "unknown", "Checker returned no usable judgment"


def check_deliveries(
    store, manifest, route, outputs, used_sources, consumed_holdouts, *, phase="all", checks=None
):
    checks = manifest["checks"] if checks is None else checks
    development_refs = [
        c["reference_ref"] for c in manifest["checks"] if c.get("reference_ref") and not c.get("holdout_refs")
    ]
    judgments = []
    for check in checks:
        spec = check["output"]
        holdouts = check.get("holdout_refs", [])
        if (phase == "development" and holdouts) or (phase == "final" and not holdouts):
            continue
        inputs = _inputs_for(manifest, route, spec)
        conditions = list(check.get("conditions", []))
        reference = check.get("reference_ref")
        if holdouts:
            reference = next(
                (
                    r
                    for r in holdouts
                    if consumed_holdouts.isdisjoint(evidence.holdout_identities(store, check, r))
                ),
                None,
            )
        reason = "An independent checker and reference are required"
        verdict = "unknown"
        conflict = None
        lineage_conditions = []
        if holdouts and reference:
            conflict, lineage_conditions = _independence(
                store, check, reference, inputs, development_refs
            )
        sources = {check.get("source_ref"), *check.get("modules", {}).values()}
        if conflict:
            reason = conflict
        elif check.get("source_ref") and reference and not sources.intersection(used_sources):
            try:
                value = unpack(store, outputs[spec])
                reference_data = store.get(reference)
                params = {
                    "reference": reference_data,
                    "parameters": route["parameters"],
                    "bindings": route["bindings"],
                    "dependencies": check.get("dependencies", {}),
                }
                result = call(
                    store,
                    check["source_ref"],
                    check.get("function", "check"),
                    {
                        "output": value,
                        "materials": {
                            k: unpack(store, v) for k, v in manifest["materials"].items()
                        },
                    },
                    params,
                    {"modules": check.get("modules", {})},
                )
                verdict, reason = _check_answer(result)
                if isinstance(result, dict) and "conditions" in result:
                    premises = result["conditions"]
                    if not isinstance(premises, list) or not all(
                        isinstance(p, str) and p.strip() for p in premises
                    ):
                        raise ValueError("Checker conditions must be a list of named premises")
                    conditions.extend(premises)
                if check.get("axis") == "validation":
                    from .measurement import compare_reference

                    target = next(
                        port(p)
                        for p in manifest["outputs"]
                        if port(p).get("name", port(p)["type"]) == spec
                    )
                    measured = compare_reference(
                        store,
                        reference_data,
                        [dict(target, name=spec)],
                        inputs.values(),
                        {spec: value},
                    )
                    conditions.extend(evidence.missing_acquisitions(inputs.values()))
                    verdict = evidence.measured_verdict(verdict, measured)
                    if measured is False:
                        reason = "The measured interval falls outside the declared tolerance"
                    elif measured is None and verdict == "unknown":
                        reason = "The measurement interval overlaps the acceptance boundary"
                conditions.extend(lineage_conditions)
                if verdict == "supported" and conditions:
                    verdict = "conditional"
                if verdict == "conditional" and not conditions:
                    verdict, reason = (
                        "unknown",
                        "The checker did not identify the required premises",
                    )
            except Exception as error:
                verdict, reason = "unknown", f"{type(error).__name__}: {error}"
        record = {
            "claim": check["id"],
            "output": spec,
            "axis": check.get("axis", "verification"),
            "verdict": verdict,
            "reason": reason,
            "conditions": sorted(set(conditions)),
            "method_ref": check.get("source_ref"),
            "reference_ref": reference,
            "held_out": bool(holdouts and reference and not conflict),
            "material_refs": {k: v["blob_ref"] for k, v in inputs.items()},
            "output_ref": outputs[spec]["blob_ref"],
            "route_ref": route["route_ref"],
            "criterion_ref": store.put(check),
        }
        if holdouts and reference:
            record["holdout_key"] = evidence.holdout_key(store, check, reference)
        judgments.append(dict(record, judgment_ref=store.put(record)))
    if phase != "final":
        for declaration in manifest["outputs"]:
            spec = port(declaration)
            name = spec.get("name", spec["type"])
            if not any(c["output"] == name for c in manifest["checks"]):
                judgments.append(
                    {
                        "output": name,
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
    node, output_name = route["bindings"][f"$goal/{index}"]
    from .project_search import definition

    step = {} if node == "material" else definition(manifest, route, node)
    calls = route.get("step_executions", {}).get(node, [])
    if not step.get("component_ref") or not calls:
        return prior
    references = set()
    claim = dict(
        check["predicate"], axis=check.get("axis", "verification"), accept_conditional=True
    )
    coordinate = claim.get("parameters", {}).get("port")
    if coordinate and coordinate != output_name:
        return prior
    for job in calls:
        trace = execution.inspect(store, "trace", {"execution_ref": job})["trace"]
        support = eligibility(
            store, step["component_ref"], step["realization"], [claim], trace["inputs"]
        )
        if support["status"] == "challenged":
            from .qualification_scope import contains
            record = {k: v for k, v in prior.items() if k != "judgment_ref"}
            actual = {"inputs": trace["inputs"]}
            direct = any(contains(store, store.get(ref)["scope"], actual)
                         for ref in support["counterexamples"])
            record.update(
                verdict="refuted" if direct else "unknown",
                reason=("A counterexample covers these inputs" if direct
                        else "A counterexample challenges the scope of the qualification"),
                evidence_refs=support["counterexamples"],
                predicate=claim,
            )
            return dict(record, judgment_ref=store.put(record))
        if support["status"] != "qualified":
            return prior
        references.update(support["evidence_refs"])
    record = {k: v for k, v in prior.items() if k != "judgment_ref"}
    conditions = sorted(
        set(prior.get("conditions", [])) | set(evidence.conditions_for(store, references))
    )
    record.update(
        verdict="conditional" if conditions else "supported",
        conditions=conditions,
        reason="Existing independent judgments cover these inputs and this claim",
        evidence_refs=sorted(references),
        method_ref=claim["check_ref"],
        predicate=claim,
    )
    return dict(record, judgment_ref=store.put(record))
