"""Freeze a checked call tree and evaluate it in a restartable local workspace."""

from __future__ import annotations

from importlib.resources import files
from time import monotonic

from .callgraph import walk
from .contracts import validate
from .environment import dependency_manifest, runtime_environment
from .composition import compatible, check_resource_bindings
from .store import Problem, encode


def _definition(store, node):
    component = store.get(node["component_ref"])
    if component["id"] != node["id"] or component["version"] != node["version"]:
        raise Problem("invalid_plan", "Pinned definition differs from the frozen call")
    return component


def _available(store, root):
    for path, node in walk(root):
        component = _definition(store, node)
        state = store.status(node["id"], node["version"])
        if state == "withdrawn" or (state is None and component["status"] != "draft"):
            raise Problem("environment", f"{path}: unavailable {node['id']}@{node['version']}")
        if state and store.component_ref(node["id"], node["version"]) != node["component_ref"]:
            raise Problem(
                "invalid_plan",
                f"{path}: the published definition differs from the frozen reference",
            )


def _qualified_call(store, node, inputs, criteria=(), *, pending=()):
    """Check current evidence for the actual inputs, even after a frozen handoff."""
    from .eligibility import eligibility
    from .qualification_planning import assess_call, required_claims

    component = _definition(store, node)
    if not store.status(node["id"], node["version"]):
        if node.get("generated"):
            return
        raise Problem("guarantee_shortfall", f"{node['id']} is a project draft")
    required = required_claims(component, criteria)
    if pending:
        support, _, _ = assess_call(
            store,
            node["component_ref"],
            node["realization_id"],
            required,
            inputs,
            pending=pending,
        )
    else:
        support = eligibility(
            store, node["component_ref"], node["realization_id"], required, inputs
        )
    if support["status"] != "qualified":
        raise Problem(
            "guarantee_shortfall", f"{node['id']}#{node['realization_id']}: {support['status']}"
        )


def _dependencies(store, root, acceptance):
    result = {}
    for path, node in walk(root):
        manifest = dependency_manifest(store, node["component_ref"], node["realization_id"])
        # The frozen call tree already pins the selected realization for each child.
        manifest.pop("children", None)
        if path == "root":
            for criterion in acceptance:
                check = criterion["check_ref"]
                if check not in manifest["checks"]:
                    checked = dependency_manifest(
                        store, node["component_ref"], node["realization_id"], check
                    )
                    manifest["checks"][check] = checked["checks"][check]
        result[path] = store.put(manifest)
    return result


def _goal_current(store, goal_ref):
    if not store.active_goal(goal_ref):
        raise Problem("goal_changed", "Plan belongs to a superseded goal")


def _port_map(component, direction):
    return {port["name"]: port for port in component["interface"][direction]}


def _material(store, ref, target):
    from . import semantics

    descriptor = store.get(ref)
    if not isinstance(descriptor, dict) or descriptor.get("kind") != "material":
        raise Problem("interface_mismatch", f"{target['name']}: expected a typed material")
    current = semantics.current()
    if current is None:
        raise Problem("invalid_plan", "Material validation requires a fixed semantic context")
    extras = sorted(set(current.extras) | set(descriptor.get("vocabulary_refs", [])))
    with semantics.use(store, current.snapshot, extras):
        semantics.pin_ports(
            [descriptor["port"]], descriptor.get("vocabulary_refs", []), material=True
        )
        mismatch = semantics.facet_mismatch(descriptor["port"], target)
        if mismatch:
            raise Problem("interface_mismatch", f"{target['name']}: {mismatch}")
        raw = store.read(descriptor["blob_ref"])
        semantics.decode(raw, descriptor["port"], descriptor.get("vocabulary_refs", []))
    return descriptor


def _check_purpose(document, qualification):
    if (document.get("purpose") == "qualification") != qualification:
        raise Problem(
            "invalid_plan", "Use register(qualify) to execute or resume a qualification case"
        )


def freeze(store, payload, *, qualification=False):
    report = store.get(payload["report_ref"])
    _check_purpose(report, qualification)
    selected = store.get(payload["plan_ref"])
    from . import semantics

    with semantics.use(store, report["scope"]["registry_key"], selected.get("vocabulary_refs", [])):
        return _freeze(store, payload)


def _freeze(store, payload):
    report = store.get(payload["report_ref"])
    if not store.db.execute(
        "SELECT 1 FROM planning WHERE ref=?", (payload["report_ref"],)
    ).fetchone():
        raise Problem("invalid_plan", "Expected a report produced by check")
    if report.get("plan_ref") != payload["plan_ref"] or report["status"] not in {
        "planned",
        "partial",
    }:
        raise Problem("invalid_plan", "A freeze requires the selected plan from a usable report")
    selected = store.get(payload["plan_ref"])
    root = selected["root"]
    goal_ref = report["goal_ref"]
    if (
        selected.get("goal_ref") != goal_ref
        or selected.get("registry_key") != report["scope"]["registry_key"]
        or selected.get("semantics_ref") != report["scope"].get("semantics_ref")
    ):
        raise Problem(
            "invalid_plan", "Plan and report refer to different goals or library snapshots"
        )
    if selected["purpose"] != report["purpose"]:
        raise Problem("invalid_plan", "Execution purpose differs from the checked report")
    _goal_current(store, goal_ref)
    _available(store, root)
    inputs = _port_map(_definition(store, root), "inputs")
    handoffs = []
    for name, port in inputs.items():
        ref = root.get("inputs", {}).get(name)
        if ref is None:
            handoffs.append(name)
        else:
            _material(store, ref, port)
    semantic_scope = store.get(report["scope"]["semantics_ref"])
    frozen = {
        "kind": "frozen",
        "goal_ref": goal_ref,
        "registry_key": report["scope"]["registry_key"],
        "semantics_ref": report["scope"]["semantics_ref"],
        "vocabulary_refs": semantic_scope["vocabulary_refs"],
        "semantic_rules_ref": semantic_scope["rules_ref"],
        "plan_ref": payload["plan_ref"],
        "root": root,
        "budget": payload["budget"],
        "dependencies": _dependencies(store, root, store.get(goal_ref)["acceptance"]),
        "handoff_steps": handoffs,
    }
    frozen["purpose"] = selected["purpose"]
    frozen["project_material_refs"] = selected["project_material_refs"]
    if selected["purpose"] == "normal":
        _qualified_call(
            store, root, root["inputs"], store.get(goal_ref)["acceptance"], pending=handoffs
        )
    ref = _record_frozen(store, frozen)
    return {
        "frozen_plan_ref": ref,
        "goal_ref": goal_ref,
        "registry_key": frozen["registry_key"],
        "handoff_steps": handoffs,
    }


def _record_frozen(store, frozen):
    ref = store.put(frozen)
    store.db.execute("INSERT OR IGNORE INTO frozen_plans VALUES(?)", (ref,))
    return ref


def _job(store, ref):
    row = store.db.execute("SELECT latest FROM executions WHERE ref=?", (ref,)).fetchone()
    if row is None:
        raise Problem("reference_unavailable", f"Unknown execution {ref}")
    state = store.get(row[0])
    balance = store.db.execute(
        "SELECT balance FROM execution_budgets WHERE owner=?", (state["budget_owner"],)
    ).fetchone()
    state["remaining_budget"] = store.get(balance[0])
    return state


def _save_budget(store, state):
    store.db.execute(
        "UPDATE execution_budgets SET balance=? WHERE owner=?",
        (store.put(state["remaining_budget"]), state["budget_owner"]),
    )


def _save(store, ref, state):
    store.db.execute("UPDATE executions SET latest=? WHERE ref=?", (store.put(state), ref))


def _event(store, job, step, event, record):
    ref = store.put(record)
    store.db.execute(
        "INSERT INTO execution_events(job,step,event,ref) VALUES(?,?,?,?)", (job, step, event, ref)
    )
    return ref


def _last(store, job, step, event):
    row = store.db.execute(
        """SELECT ref FROM execution_events
        WHERE job=? AND step=? AND event=? ORDER BY seq DESC LIMIT 1""",
        (job, step, event),
    ).fetchone()
    return store.get(row[0]) if row else None


def _recheck_finished(store, job, frozen):
    """Revalidate the actual inputs of every reused result, including nested producer jobs."""
    nodes = dict(walk(frozen["root"]))
    for row in store.db.execute(
        "SELECT event,step,ref FROM execution_events WHERE job=? ORDER BY seq", (job,)
    ):
        record = store.get(row["ref"])
        if row["event"] == "delivery":
            producer = record.get("producer_execution_ref")
            if producer and record["verdict"] == "pass":
                producer_plan = store.get(_job(store, producer)["frozen"])
                if producer_plan["purpose"] != "normal":
                    raise Problem(
                        "guarantee_shortfall", "The supplied producer requires qualification"
                    )
                _available(store, producer_plan["root"])
                manifest = _dependencies(
                    store, producer_plan["root"], store.get(producer_plan["goal_ref"])["acceptance"]
                )
                if manifest != producer_plan["dependencies"]:
                    raise Problem("environment", "A supplied producer dependency changed")
                _recheck_finished(store, producer, producer_plan)
        elif row["event"] == "finished" and record["status"] == "succeeded":
            node = nodes[row["step"]]
            claims = store.get(frozen["goal_ref"])["acceptance"] if row["step"] == "root" else ()
            _qualified_call(store, node, record["inputs"], claims)


def _read_values(store, refs):
    return {name: store.read(store.get(ref)["blob_ref"]) for name, ref in refs.items()}


def _decode_values(values, ports, vocabulary_refs):
    from .semantics import decode

    if ports is None:
        return values
    return {name: decode(raw, ports[name], vocabulary_refs) for name, raw in values.items()}


def _bound(store, realization, inputs, input_ports=None, vocabulary_refs=None, *, action_key=None):
    from .python_binding import call

    binding = realization["binding"]
    values = _decode_values(inputs, input_ports, vocabulary_refs)
    result = call(
        store,
        realization["executor_digest"],
        binding.get("function", "run"),
        values,
        realization.get("parameters", {}),
        binding,
        action_key=action_key,
    )
    if not isinstance(result, dict):
        raise ValueError("A Python component must return a mapping of output names to values")
    return {
        name: (value, "application/octet-stream")
        if isinstance(value, bytes)
        else (encode(value), "application/json")
        for name, value in result.items()
    }


def _assess(store, predicate, values, ports=None, vocabulary_refs=None):
    from .python_binding import call, checker_entry

    key = predicate["check_ref"]
    params = predicate.get("parameters", {})
    if key.startswith("urn:noema:check:sha256:"):
        ref = key.removeprefix("urn:noema:check:")
        src, function, evidence, binding = checker_entry(store, ref)
        decoded = _decode_values(values, ports, vocabulary_refs)
        answer = call(store, src, function, decoded, params, binding)
        if answer is not None and type(answer) is not bool:
            raise ValueError("A contract checker must return True, False, or None")
        return answer, evidence, ref
    runtime_ref = store.blob(files("kernal").joinpath("execution.py").read_bytes())
    from .coverage import INTERVAL, SAMPLE, sample_result

    if key in {INTERVAL, SAMPLE}:
        from fractions import Fraction

        value = _decode_values(values, ports, vocabulary_refs)[params["port"]]
        if key == INTERVAL:
            return (
                (
                    type(value) is int
                    and Fraction(params["min"]) <= value <= Fraction(params["max"])
                ),
                "test",
                runtime_ref,
            )
        return (True if sample_result(value, params)["supported"] else None), "test", runtime_ref
    if key == "urn:noema:check:output.present":
        name = params.get("port")
        return (name in values if name else bool(values)), "test", runtime_ref
    if key == "urn:noema:check:material.present":
        return bool(values) and all(values.values()), "test", runtime_ref
    return None, "test", runtime_ref


def _judge(store, job, path, predicate, values, scope, *, phase, ports=None, vocabulary_refs=None):
    check_ref = predicate["check_ref"]
    answer, evidence_kind, checker_ref = _assess(
        store, predicate, values, ports=ports, vocabulary_refs=vocabulary_refs
    )
    grade = 2 if answer is not None else 0
    mismatch = (
        grade < predicate.get("min_grade", 0)
        or predicate.get("evidence_kind", evidence_kind) != evidence_kind
    )
    verdict = "unknown" if answer is None or mismatch else ("pass" if answer else "fail")
    from .coverage import SAMPLE, sample_result
    from .eligibility import eligibility
    from .evidence import conditions_for, measured_verdict

    use = store.get(scope)
    basis = []
    conditions = []
    native_axis = "uncertainty" if check_ref == SAMPLE else "verification"
    axis = native_axis
    if check_ref == SAMPLE and verdict == "pass":
        params = predicate["parameters"]
        rows = _decode_values(values, ports, vocabulary_refs)[params["port"]]
        conditions = sample_result(rows, params)["premises"]
    requested_axis = predicate.get("axis", native_axis)
    if use["purpose"] == "normal" and phase != "pre":
        evidence = eligibility(store, use["component_ref"], use["realization"],
                               [dict(predicate, axis=requested_axis, accept_conditional=True)], use["inputs"])
        if evidence["status"] == "qualified":
            basis = evidence["evidence_refs"]
            axis = requested_axis
            conditions = sorted(set(conditions) | set(conditions_for(store, basis)))
            if axis == "validation":
                from .measurement import compare_reference
                decoded = _decode_values(values, ports, vocabulary_refs)
                inputs = [store.get(ref) for ref in use["inputs"].values()]
                opinion = {"pass": "supported", "fail": "refuted", "unknown": "unknown"}[verdict]
                for ref in basis:
                    observation = store.get(ref)
                    oracle = store.get(store.get(observation["oracle_ref"])["blob_ref"])
                    measured = compare_reference(store, oracle, list(ports.values()), inputs, decoded)
                    opinion = measured_verdict(opinion, measured)
                verdict = {"supported": "pass", "refuted": "fail", "unknown": "unknown"}[opinion]
        elif requested_axis != native_axis:
            verdict = "unknown"
    elif requested_axis != native_axis and use["purpose"] != "qualification":
        verdict = "unknown"
    if conditions and verdict == "pass":
        verdict = "conditional"
    reason = {
        "pass": "The checker accepted the recorded outputs.",
        "fail": "The checker rejected the recorded outputs.",
        "conditional": "The recorded observations support the claim under its listed premises.",
        "unknown": "The requested predicate or evidence is not established.",
    }[verdict]
    claim_ref = store.put(
        {
            "execution_ref": job,
            "step": path,
            "phase": phase,
            "predicate": predicate,
            "scope_ref": scope,
        }
    )
    item = {
        "claim_ref": claim_ref,
        "scope_ref": scope,
        "check_ref": check_ref,
        "evidence_kind": evidence_kind,
        "axis": axis,
        "conditions": conditions,
        "evidence_refs": basis,
        "grade": grade,
        "verdict": verdict,
        "reasons": [reason],
    }
    evidence_ref = store.put(
        {
            "phase": phase,
            "scope_ref": scope,
            "claim_ref": claim_ref,
            "artifacts": {name: store.blob(v) for name, v in values.items()},
        }
    )
    bundle = {
        "claim": {
            "statement": check_ref,
            "scope": {
                "subject": claim_ref,
                "conditions": [use["goal_ref"], use["component_ref"], scope],
            },
        },
        "claim_kind": "contract",
        "axis": item["axis"],
        "evidence": [{"kind": evidence_kind, "blob_ref": ref} for ref in [evidence_ref, *basis]],
        "judgment": {
            "checker_ref": checker_ref,
            "epoch_ref": use["epoch_ref"],
            "grade": grade,
            "verdict": verdict,
            "reasons": [reason],
            "conditions": conditions,
        },
    }
    validate("assurance", bundle)
    jref = store.put(bundle)
    return {**item, "judgment_ref": jref}


def _meets_goal(store, judgment, purpose):
    if judgment["verdict"] != "conditional":
        return judgment["verdict"] == "pass"
    claim = store.get(judgment["claim_ref"])
    return (purpose == "qualification" or claim["phase"] != "goal"
            or claim["predicate"].get("accept_conditional", False))


class Paused(Exception):
    def __init__(self, reason, pending=None):
        self.reason = reason
        self.pending = pending


class CheckFailed(Exception):
    pass


def run_action(store, job, step, action_key, *, replayable, run, charge, observed=None):
    """Commit external-action intent and reuse its output receipt across process restarts.

    run(key) returns JSON references to the produced artifacts. The caller's charge()
    participates in the started transaction and accounts for one actual invocation.
    """
    result = _last(store, job, step, "action_result")
    if result:
        if result["action_key"] != action_key:
            raise Problem("invalid_plan", f"{step}: action identity changed")
        return result["outputs"]
    started = _last(store, job, step, "started")
    if started and started["action_key"] != action_key:
        raise Problem("invalid_plan", f"{step}: started action identity changed")
    if started and observed is None and not replayable:
        raise Paused("outcome_unknown:" + action_key, step)
    if observed is None:
        with store.transaction():
            charge()
            _event(store, job, step, "started", {"action_key": action_key})
        try:
            result = run(action_key if replayable else None)
        except Exception as error:
            # The write may have completed before its implementation reported an error.
            raise Paused("outcome_unknown:" + action_key, step) from error
    else:
        if not started:
            raise Problem("invalid_request", "The observed action has no started attempt")
        result = observed
    with store.transaction():
        _event(store, job, step, "action_result", {"action_key": action_key, "outputs": result})
    return result


class Evaluator:
    def __init__(self, store, job, frozen, state):
        self.store = store
        self.job = job
        self.frozen = frozen
        self.state = state
        self.started = monotonic()
        self.wall_budget = state["remaining_budget"]["wall_ms"]

    def account_time(self):
        elapsed_ms = round((monotonic() - self.started) * 1000)
        self.state["remaining_budget"]["wall_ms"] = max(0, self.wall_budget - elapsed_ms)

    def _budget(self):
        self.account_time()
        remaining = self.state["remaining_budget"]
        if remaining["expansions"] <= 0 or remaining["wall_ms"] == 0:
            raise Paused("budget_exhausted")
        remaining["expansions"] -= 1

    def charge_action(self):
        self._budget()
        _save_budget(self.store, self.state)
        _save(self.store, self.job, self.state)

    def node(self, node, path, inputs):
        store = self.store
        prior = _last(store, self.job, path, "finished")
        if prior:
            if prior["component_ref"] != node["component_ref"] or prior["inputs"] != inputs:
                raise Problem(
                    "invalid_plan", f"{path}: committed call has different inputs or definition"
                )
            if prior["status"] != "succeeded":
                raise CheckFailed(prior["reason"])
            return prior["outputs"]

        comp = _definition(store, node)
        item = next(r for r in comp["realizations"] if r["id"] == node["realization_id"])
        expected = _port_map(comp, "inputs")
        from . import semantics

        bindings = {}
        output_ports = _port_map(comp, "outputs")
        started = monotonic()
        outputs = {}
        judgments = []
        try:
            missing = expected.keys() - inputs.keys()

            def wait_for_input():
                for name in self.frozen["handoff_steps"]:
                    if name not in self.state["deliveries"]:
                        raise Paused("missing_material", name)
                raise Problem("invalid_plan", f"{path}: unbound inputs {sorted(missing)}")

            check_resource_bindings(expected.values(), inputs)
            subject_pairs = []
            for name, ref in inputs.items():
                descriptor = _material(store, ref, expected[name])
                subject_pairs.append((descriptor["port"], expected[name]))
            semantics.bind_subjects(subject_pairs, bindings)
            output_ports = {
                name: semantics.bound_port(port, bindings)
                for name, port in _port_map(comp, "outputs").items()
            }
            if missing and (item["kind"] != "composite" or comp["contract"]["pre"]):
                wait_for_input()
            if self.frozen["purpose"] == "normal":
                claims = store.get(self.frozen["goal_ref"])["acceptance"] if path == "root" else ()
                _qualified_call(store, node, inputs, claims, pending=missing)
            raw_inputs = _read_values(store, inputs)
            scope = store.put(
                {
                    "execution_ref": self.job,
                    "purpose": self.frozen["purpose"],
                    "component_ref": node["component_ref"],
                    "path": path,
                    "goal_ref": self.frozen["goal_ref"],
                    "inputs": inputs,
                    "registry_key": self.frozen["registry_key"],
                    "realization": item["id"],
                    "epoch_ref": self.state["epoch_ref"],
                }
            )
            for pred in comp["contract"]["pre"]:
                judged = _judge(
                    store,
                    self.job,
                    path,
                    pred,
                    raw_inputs,
                    scope,
                    phase="pre",
                    ports=expected,
                    vocabulary_refs=comp.get("vocabulary_refs", []),
                )
                judgments.append(judged)
                if judged["verdict"] != "pass":
                    raise CheckFailed(pred["check_ref"] + ": " + judged["verdict"])

            if item["kind"] == "composite":
                values = {"$in." + name: ref for name, ref in inputs.items()}
                for child in node["children"]:
                    prefix = child["call_id"] + "."
                    supplied = {
                        e["to"][len(prefix) :]: values[e["from"]]
                        for e in node["edges"]
                        if e["to"].startswith(prefix) and e["from"] in values
                    }
                    child_outputs = self.node(child, path + "/" + child["call_id"], supplied)
                    values.update({prefix + k: v for k, v in child_outputs.items()})
                if missing:
                    wait_for_input()
                outputs = {
                    e["to"][5:]: values[e["from"]]
                    for e in node["edges"]
                    if e["to"].startswith("$out.") and e["from"] in values
                }
            effects = set(comp["effects"])
            external = item["kind"] == "bound" and (
                bool(effects & {"write", "net", "device", "irreversible"})
                or ("exec" in effects and item["binding"].get("replay") != "idempotent")
            )
            if not external:
                self._budget()
            if item["kind"] == "data":
                outputs = {
                    n: store.material(
                        item["blob_ref"], p, item["media_type"], comp.get("vocabulary_refs", [])
                    )
                    for n, p in output_ports.items()
                }
            elif item["kind"] == "bound":

                def execute_bound(action_key):
                    generated = _bound(
                        store,
                        item,
                        raw_inputs,
                        expected,
                        comp.get("vocabulary_refs", []),
                        action_key=action_key,
                    )
                    if generated.keys() != output_ports.keys():
                        raise ValueError(
                            f"{path}: produced {sorted(generated)}; expected {sorted(output_ports)}"
                        )
                    return {
                        name: store.material(
                            store.blob(raw),
                            output_ports[name],
                            media,
                            comp.get("vocabulary_refs", []),
                        )
                        for name, (raw, media) in generated.items()
                    }

                if external:
                    key = store.put([self.job, path, node["component_ref"], item["id"], inputs])
                    observed = self.state.get("observed_actions", {}).get(key)
                    if observed is not None:
                        for name, ref in observed.items():
                            _material(store, ref, output_ports[name])
                    outputs = run_action(
                        store,
                        self.job,
                        path,
                        key,
                        replayable=item["binding"].get("replay") == "idempotent",
                        charge=self.charge_action,
                        run=execute_bound,
                        observed=observed,
                    )
                else:
                    key = None
                    if item["binding"].get("replay") == "idempotent":
                        key = store.put([self.job, path, node["component_ref"], item["id"], inputs])
                    outputs = execute_bound(key)
            if outputs.keys() != output_ports.keys():
                raise Problem("invalid_plan", f"{path}: incomplete parent outputs")
            raw_outputs = _read_values(store, outputs)
            for pred in comp["contract"]["post"]:
                judgments.append(
                    _judge(
                        store,
                        self.job,
                        path,
                        pred,
                        raw_outputs,
                        scope,
                        phase="post",
                        ports=output_ports,
                        vocabulary_refs=comp.get("vocabulary_refs", []),
                    )
                )
            for pred in item.get("constraints", []):
                judgments.append(
                    _judge(
                        store,
                        self.job,
                        path,
                        pred,
                        raw_outputs,
                        scope,
                        phase="system",
                        ports=output_ports,
                        vocabulary_refs=comp.get("vocabulary_refs", []),
                    )
                )
            if path == "root":
                goal = store.get(self.frozen["goal_ref"])
                assignment = node["goal_outputs"]
                goal_values = {name: raw_outputs[source] for name, source in assignment.items()}
                goal_ports = {name: output_ports[source] for name, source in assignment.items()}
                for criterion in goal["acceptance"]:
                    judgments.append(
                        _judge(
                            store,
                            self.job,
                            path,
                            criterion,
                            goal_values,
                            scope,
                            phase="goal",
                            ports=goal_ports,
                            vocabulary_refs=comp.get("vocabulary_refs", []),
                        )
                    )
            invalid = [j for j in judgments if not _meets_goal(store, j, self.frozen["purpose"])]
            status = "failed" if invalid else "succeeded"
            reason = ", ".join(f"{j['check_ref']}: {j['verdict']}" for j in invalid)
        except (Problem, Paused):
            raise
        except (ImportError, OSError) as err:
            raise Problem("environment", f"{path}: {err}") from err
        except Exception as err:
            # Preserve a user function's Python exception in the call trace.
            status, reason = "failed", f"{type(err).__name__}: {err}"
        record = {
            "step_id": path,
            "component_id": node["id"],
            "version": node["version"],
            "component_ref": node["component_ref"],
            "realization_id": item["id"],
            "kind": item["kind"],
            "purpose": self.frozen["purpose"],
            "inputs": inputs,
            "parameters": item.get("parameters", {}),
            "outputs": outputs,
            "judgments": judgments,
            "elapsed_ms": round((monotonic() - started) * 1000),
            "status": status,
            "reason": reason,
        }
        self.account_time()
        with store.transaction():
            _event(store, self.job, path, "finished", record)
            if invalid_judgments := [j for j in judgments if j["verdict"] == "fail"]:
                from .eligibility import record_counterexamples

                record_counterexamples(
                    store, node, inputs, invalid_judgments, self.frozen["purpose"]
                )
            _save_budget(store, self.state)
            _save(store, self.job, self.state)
        if status != "succeeded":
            raise CheckFailed(reason)
        return outputs


def run(store, payload, request_key, *, qualification=False, budget_owner=None):
    if "frozen_plan_ref" in payload:
        frozen = store.get(payload["frozen_plan_ref"])
    else:
        frozen = store.get(_job(store, payload["execution_ref"])["frozen"])
    _check_purpose(frozen, qualification)
    from . import semantics

    with semantics.use(store, frozen["registry_key"], frozen.get("vocabulary_refs", [])):
        return _run(store, payload, request_key, budget_owner=budget_owner)


def _run(store, payload, request_key, *, budget_owner=None):
    if "frozen_plan_ref" in payload:
        frozen_ref = payload["frozen_plan_ref"]
        frozen = store.get(frozen_ref)
        if not store.db.execute("SELECT 1 FROM frozen_plans WHERE ref=?", (frozen_ref,)).fetchone():
            raise Problem("invalid_plan", "Expected the result of freeze")
        job = store.put(
            {"kind": "execution", "frozen_plan_ref": frozen_ref, "request_key": request_key}
        )
        epoch = runtime_environment()
        state = {
            "frozen": frozen_ref,
            "status": "running",
            "deliveries": {},
            "outputs": {},
            "budget_owner": budget_owner or job,
            "remaining_budget": frozen["budget"].copy(),
            "epoch_ref": store.put(epoch),
        }
        with store.transaction():
            if budget_owner is None:
                store.db.execute(
                    "INSERT OR IGNORE INTO execution_budgets VALUES(?,?)",
                    (job, store.put(frozen["budget"])),
                )
            store.db.execute(
                "INSERT OR IGNORE INTO executions VALUES(?,?,?)",
                (job, frozen_ref, store.put(state)),
            )
    else:
        job = payload["execution_ref"]
    state = _job(store, job)
    if state["status"] in {"succeeded", "failed", "aborted"}:
        return {"execution_ref": job}
    frozen = store.get(state["frozen"])
    from .semantics import rules_ref

    if rules_ref(store) != frozen.get("semantic_rules_ref"):
        raise Problem(
            "environment",
            "Semantic rule implementation differs from the frozen plan. Start a new plan.",
        )
    if not store.active_goal(frozen["goal_ref"]):
        state.update(status="aborted", reason="goal_changed")
        _save(store, job, state)
        raise Problem("goal_changed", "This execution belongs to a superseded goal")
    if "additional_budget" in payload:
        extra = payload["additional_budget"]
        budget_ref = store.put(extra)
        with store.transaction():
            receipt = store.db.execute(
                "SELECT execution_ref,budget_ref FROM budget_extensions WHERE request_key=?",
                (request_key,),
            ).fetchone()
            if receipt and tuple(receipt) != (job, budget_ref):
                raise Problem("key_conflict", "Different execution budget for the same request")
            if not receipt:
                for dimension, amount in extra.items():
                    state["remaining_budget"][dimension] += amount
                store.db.execute(
                    "INSERT INTO budget_extensions VALUES(?,?,?)", (request_key, job, budget_ref)
                )
                _save_budget(store, state)
                _save(store, job, state)
    evaluator = Evaluator(store, job, frozen, state)
    root = frozen["root"]
    inputs = dict(root.get("inputs", {}), **state["deliveries"])
    try:
        if store.put(runtime_environment()) != state["epoch_ref"]:
            raise Problem(
                "environment", "Installed scientific environment differs from this execution"
            )
        _available(store, root)
        current = _dependencies(store, root, store.get(frozen["goal_ref"])["acceptance"])
        if current != frozen["dependencies"]:
            raise Problem("environment", "A selected implementation or checker dependency changed")
        if frozen["purpose"] == "normal":
            _recheck_finished(store, job, frozen)
        if "observed_action" in payload:
            observed = payload["observed_action"]
            key = observed["action_key"]
            matching = [
                path
                for path, _ in walk(root)
                if (_last(store, job, path, "started") or {}).get("action_key") == key
                and _last(store, job, path, "action_result") is None
            ]
            if len(matching) != 1:
                raise Problem(
                    "invalid_request", "Expected an unresolved action from this execution"
                )
            path = matching[0]
            node = dict(walk(root))[path]
            expected = _port_map(_definition(store, node), "outputs")
            supplied = observed["outputs"]
            if supplied.keys() != expected.keys():
                raise Problem("invalid_request", "Observed outputs differ from the started action")
            for name, ref in supplied.items():
                _material(store, ref, expected[name])
            state.setdefault("observed_actions", {})[key] = supplied
        produced = evaluator.node(root, "root", inputs)
        state["outputs"] = {name: produced[source] for name, source in root["goal_outputs"].items()}
        state.update(status="succeeded", reason="")
        state.pop("pending_step", None)
    except Paused as pause:
        state.update(status="waiting", reason=pause.reason)
        if pause.pending:
            state["pending_step"] = pause.pending
        else:
            state.pop("pending_step", None)
    except CheckFailed as failure:
        state.update(status="failed", reason=str(failure))
    except Problem as failure:
        if failure.code not in {"environment", "reference_unavailable", "guarantee_shortfall"}:
            raise
        state.update(status="waiting", reason=f"{failure.code}: {failure}")
    evaluator.account_time()
    with store.transaction():
        _save_budget(store, state)
        _save(store, job, state)
    return {"execution_ref": job}


def _draft_material(store, draft, target, job, step):
    """Evaluate a supplied producer under its own contracts before consuming its output."""
    outputs = [p for p in draft["interface"]["outputs"] if compatible(p, target)]
    if len(outputs) != 1:
        raise Problem("interface_mismatch", "The supplied component needs one matching output")
    output = outputs[0]
    from .python_binding import checker_entry

    acceptance = []
    for pred in draft["contract"]["post"]:
        key = pred["check_ref"]
        evidence = (
            checker_entry(store, key.removeprefix("urn:noema:check:"))[2]
            if (key.startswith("urn:noema:check:sha256:"))
            else "test"
        )
        acceptance.append(dict(pred, evidence_kind=evidence, min_grade=1))
    goal = {"target": f"Supply {step}", "outputs": [output], "acceptance": acceptance}
    from .reports import planning_report

    parent = _job(store, job)
    parent_frozen = store.get(parent["frozen"])
    goal["vocabulary_refs"] = draft["vocabulary_refs"]
    draft_ref = store.put(draft)
    producer = store.db.execute(
        "SELECT frozen FROM delivery_producers WHERE parent=? AND step=? AND draft=?",
        (job, step, draft_ref),
    ).fetchone()
    if producer:
        producer_frozen = producer[0]
    else:
        with store.transaction():
            report = planning_report(
                store,
                {
                    "goal": goal,
                    "component": draft,
                    "exploratory": parent_frozen["purpose"] == "exploratory",
                },
                {},
            )
            if report["status"] not in {"planned", "partial"} or "plan_ref" not in report:
                raise Problem(
                    "invalid_plan", "The supplied component has no eligible plan for the handoff"
                )
            frozen = freeze(
                store,
                {
                    "report_ref": report["report_ref"],
                    "plan_ref": report["plan_ref"],
                    "budget": parent_frozen["budget"],
                },
            )
            if frozen["handoff_steps"]:
                raise Problem("invalid_plan", "The supplied component has unbound inputs")
            producer_frozen = frozen["frozen_plan_ref"]
            store.db.execute(
                "INSERT INTO delivery_producers VALUES(?,?,?,?)",
                (job, step, draft_ref, producer_frozen),
            )
    subjob = run(
        store,
        {"frozen_plan_ref": producer_frozen},
        store.put([job, step, draft]),
        budget_owner=parent["budget_owner"],
    )
    trace_ref = subjob["execution_ref"]
    result = _job(store, trace_ref)
    if result["status"] != "succeeded":
        raise ValueError(f"Producer {trace_ref}: {result.get('reason', result['status'])}")
    return result["outputs"][output["name"]], trace_ref


def submit(store, payload, *, request_key=None):
    if request_key:
        row = store.db.execute(
            "SELECT result FROM delivery_receipts WHERE request_key=?", (request_key,)
        ).fetchone()
        if row:
            return store.get(row[0])
    job = payload["execution_ref"]
    state = _job(store, job)
    frozen = store.get(state["frozen"])
    _check_purpose(frozen, False)
    from . import semantics

    with semantics.use(store, frozen["registry_key"], frozen.get("vocabulary_refs", [])):
        return _submit(store, payload, request_key)


def _submit(store, payload, request_key):
    job = payload["execution_ref"]
    state = _job(store, job)
    frozen = store.get(state["frozen"])
    _goal_current(store, frozen["goal_ref"])
    step = payload["step_id"]
    if step not in frozen["handoff_steps"]:
        raise Problem("invalid_request", f"No such handoff input: {step}")
    if state["status"] != "waiting" or step in state["deliveries"]:
        raise Problem("invalid_request", "This execution is not waiting for that delivery")
    port = _port_map(_definition(store, frozen["root"]), "inputs")[step]
    supplied = {"step_id": step, "execution_ref": job, "port": port}
    try:
        if "component" in payload:
            from copy import deepcopy
            from . import semantics

            draft = deepcopy(payload["component"])
            refs = semantics.pin_ports(
                [*draft["interface"]["inputs"], *draft["interface"]["outputs"]],
                draft.get("vocabulary_refs"),
            )
            draft["vocabulary_refs"] = refs
            with semantics.use(
                store,
                frozen["registry_key"],
                sorted(set(frozen.get("vocabulary_refs", [])) | set(refs)),
            ):
                ref, subjob = _draft_material(store, draft, port, job, step)
            supplied["producer_execution_ref"] = subjob
        else:
            ref = payload["artifact_ref"]
        supplied["artifact_ref"] = ref
        _material(store, ref, port)
        state = _job(store, job)
        bindings = {**frozen["root"].get("inputs", {}), **state["deliveries"], step: ref}
        check_resource_bindings(_definition(store, frozen["root"])["interface"]["inputs"], bindings)
        state["deliveries"][step] = ref
        supplied["verdict"] = "pass"
    except (ValueError, KeyError) as error:
        supplied["verdict"] = "fail"
        supplied["reason"] = str(error)
    with store.transaction():
        jref = _event(store, job, step, "delivery", supplied)
        if supplied["verdict"] == "pass":
            pending = [name for name in frozen["handoff_steps"] if name not in state["deliveries"]]
            state["status"] = "waiting" if pending else "running"
            if pending:
                state["pending_step"] = pending[0]
            else:
                state.pop("pending_step", None)
                state.pop("reason", None)
            _save(store, job, state)
        result = {
            "execution_ref": job,
            "step_id": step,
            "verdict": supplied["verdict"],
            "judgment_ref": jref,
        }
        if request_key:
            store.db.execute(
                "INSERT INTO delivery_receipts VALUES(?,?)", (request_key, store.put(result))
            )
    return result


def inspect(store, projection, payload):
    job = payload["execution_ref"]
    wanted = payload.get("claim_ref")
    if wanted is not None:
        claim = store.get(wanted)
        if not isinstance(claim, dict) or "execution_ref" not in claim:
            raise Problem("reference_unavailable", "Expected a claim reference")
        job = claim["execution_ref"]
    state = _job(store, job)
    frozen = store.get(state["frozen"])
    rows = store.db.execute(
        "SELECT step,ref FROM execution_events WHERE job=? AND event='finished' ORDER BY seq",
        (job,),
    )
    records = {r["step"]: store.get(r["ref"]) for r in rows}
    if projection == "status":
        result = {
            "execution_ref": job,
            "status": state["status"],
            "remaining_budget": state["remaining_budget"],
            "purpose": frozen["purpose"],
            "completed_steps": [k for k, v in records.items() if v["status"] == "succeeded"],
            "artifact_refs": list(state["outputs"].values()),
        }
        if state.get("reason"):
            result["stop_reason"] = state["reason"]
        if "pending_step" in state:
            result["pending_step"] = state["pending_step"]
        return result
    if projection == "trace":

        def tree(path, node):
            entry = records.get(
                path,
                {
                    "step_id": path,
                    "component_id": node["id"],
                    "version": node["version"],
                    "component_ref": node["component_ref"],
                    "realization_id": node["realization_id"],
                    "kind": node["kind"],
                    "status": "pending",
                    "inputs": {},
                    "outputs": {},
                    "judgments": [],
                },
            ).copy()
            entry["children"] = [
                tree(path + "/" + child["call_id"], child) for child in node["children"]
            ]
            return entry

        root = tree("root", frozen["root"])
        root["execution_status"] = state["status"]
        root["purpose"] = frozen["purpose"]
        root["stop_reason"] = state.get("reason", "")
        root["goal_ref"] = frozen["goal_ref"]
        root["epoch_ref"] = state["epoch_ref"]
        root["deliveries"] = [
            store.get(row[0])
            for row in store.db.execute(
                "SELECT ref FROM execution_events WHERE job=? AND event='delivery' ORDER BY seq",
                (job,),
            )
        ]
        return {"execution_ref": job, "registry_key": frozen["registry_key"], "trace": root}
    if projection == "verdict":
        claims = [
            claim
            for v in records.values()
            for claim in v["judgments"]
            if wanted is None or claim["claim_ref"] == wanted
        ]
        if wanted and not claims:
            raise Problem("reference_unavailable", "No judgment for this claim")
        fields = ("claim_ref", "judgment_ref", "verdict", "axis", "evidence_kind", "conditions", "evidence_refs", "grade", "scope_ref")
        summary = [{key: claim[key] for key in fields} for claim in claims]
        open_items = list(dict.fromkeys(c["check_ref"] for c in claims if not _meets_goal(store, c, frozen["purpose"])))
        if not wanted and state["status"] != "succeeded":
            goal = store.get(frozen["goal_ref"])
            open_items = list(
                dict.fromkeys(open_items + [p["check_ref"] for p in goal["acceptance"]])
            )
        return {
            "assessment_ref": store.put(
                {"execution_ref": job, "claims": claims, "status": state["status"]}
            ),
            "claims": summary,
            "purpose": frozen["purpose"],
            "open_obligations": open_items,
        }
    raise Problem("invalid_request", f"Unknown execution projection: {projection}")
