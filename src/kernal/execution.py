"""Freeze a checked call tree and evaluate it in a restartable local workspace."""

from __future__ import annotations

from contextlib import redirect_stdout
import json
from hashlib import sha256
from importlib import metadata
from importlib.resources import files
import platform
import sys
from time import monotonic

from .contracts import validate
from .planner import compatible, plan
from .store import Problem, encode


def init_execution(db):
    db.execute("CREATE TABLE IF NOT EXISTS frozen_plans(ref TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS executions(
        ref TEXT PRIMARY KEY, frozen TEXT NOT NULL, latest TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS execution_events(
        seq INTEGER PRIMARY KEY, job TEXT NOT NULL, step TEXT NOT NULL,
        event TEXT NOT NULL, ref TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS budget_extensions(
        request_key TEXT PRIMARY KEY, execution_ref TEXT NOT NULL, budget_ref TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS event_lookup
        ON execution_events(job,step,event,seq)""")


def _walk(node, path="root"):
    yield path, node
    for child in node["children"]:
        yield from _walk(child, path + "/" + child["call_id"])


def _definition(store, node):
    component = store.get(node["component_ref"])
    if component["id"] != node["id"] or component["version"] != node["version"]:
        raise Problem("invalid_plan", "Pinned definition differs from the frozen call")
    return component


def _available(store, root):
    for path, node in _walk(root):
        component = _definition(store, node)
        state = store.status(node["id"], node["version"])
        if state == "withdrawn" or (state is None and component["status"] != "draft"):
            raise Problem("environment", f"{path}: unavailable {node['id']}@{node['version']}")
        if state and store.component_ref(node["id"], node["version"]) != node["component_ref"]:
            raise Problem(
                "invalid_plan",
                f"{path}: the published definition differs from the frozen reference",
            )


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


def freeze(store, payload):
    report = store.get(payload["report_ref"])
    selected = store.get(payload["plan_ref"])
    from . import semantics

    with semantics.use(
        store, report["scope"]["registry_key"], selected.get("vocabulary_refs", [])
    ):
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
        "handoff_steps": handoffs,
    }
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
    return store.get(row[0])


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


def _read_values(store, refs):
    return {name: store.read(store.get(ref)["blob_ref"]) for name, ref in refs.items()}


def _call_python(store, source_ref, name, inputs, parameters, input_ports=None, vocabulary_refs=None):
    source = store.read(source_ref)
    namespace = {
        "__name__": "kernal_local_component",
        "__file__": str(store.objects / source_ref[7:]),
    }
    decoded = dict(inputs)
    if input_ports is not None:
        from .semantics import decode

        decoded = {
            key: decode(value, input_ports[key], vocabulary_refs)
            for key, value in inputs.items()
        }
    # Component logs must not become JSON messages on the CLI/MCP stdout stream.
    with redirect_stdout(sys.stderr):
        exec(compile(source, namespace["__file__"], "exec"), namespace)
        return namespace[name](decoded, parameters)


def _bound(store, realization, inputs, input_ports=None, vocabulary_refs=None):
    from . import science

    binding = realization["binding"]
    params = realization.get("parameters", {})
    if binding.get("type") == "python":
        result = _call_python(
            store,
            realization["executor_digest"],
            binding.get("function", "run"),
            inputs,
            params,
            input_ports=input_ports,
            vocabulary_refs=vocabulary_refs,
        )
        if not isinstance(result, dict):
            raise ValueError("A Python Component must return a mapping of output names to values")
        return {
            name: (value, "application/octet-stream")
            if isinstance(value, bytes)
            else (encode(value), "application/json")
            for name, value in result.items()
        }
    if "builtin" in binding:
        _installed_executor(store, realization["executor_digest"], binding["builtin"])
        outputs = science.execute(binding["builtin"], inputs, params)
        return {name: (data, "application/json") for name, data in outputs.items()}
    raise Problem("environment", f"Unknown execution binding {binding}")


def _installed_executor(store, ref, operation):
    manifest = store.get(ref)
    if not isinstance(manifest, dict) or not manifest.get("sources"):
        raise Problem("environment", "Missing installed executor manifest")
    if manifest.get("operation") != operation:
        raise Problem("environment", f"Executor manifest does not identify {operation}")
    for name, expected in manifest["sources"].items():
        source = files("kernal").joinpath(name + ".py").read_bytes()
        if "sha256:" + sha256(source).hexdigest() != expected:
            raise Problem("environment", f"Installed executor source has changed: {name}")
    for package, pinned in manifest["environment"].items():
        if metadata.version(package) != pinned:
            raise Problem(
                "environment", f"Installed version of {package} differs from the frozen execution"
            )
    if platform.python_version() != manifest["python"]:
        raise Problem("environment", "Python version differs from the frozen execution")


def _assess(store, predicate, values, ports=None, vocabulary_refs=None):
    from . import science

    key = predicate["check_ref"]
    params = predicate.get("parameters", {})
    if key.startswith("urn:noema:check:sha256:"):
        blob_ref = "sha256:" + key.removeprefix("urn:noema:check:sha256:")
        from .semantics import decode

        decoded = {
            name: decode(raw, ports[name], vocabulary_refs)
            for name, raw in values.items()
        } if ports else values
        answer = _call_python(store, blob_ref, "check", decoded, params)
        if answer is not None and type(answer) is not bool:
            raise ValueError("Local checker must return True, False, or None")
        return answer, "test", blob_ref
    if key == "urn:noema:check:output.present":
        name = params.get("port")
        answer = name in values if name else bool(values)
        return answer, "test", store.blob(files("kernal").joinpath("execution.py").read_bytes())
    answer = science.assess(key, values, params)
    checker_name = key.removeprefix("urn:noema:check:")
    evidence = (
        "simulation"
        if checker_name.startswith("control.")
        else "test"
    )
    return (
        answer,
        evidence,
        store.blob(files("kernal.science").joinpath("operations.py").read_bytes()),
    )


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
    reason = {
        "pass": "The checker accepted the recorded outputs.",
        "fail": "The checker rejected the recorded outputs.",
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
        "axis": "verification",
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
    use = store.get(scope)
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
        "evidence": [{"kind": evidence_kind, "blob_ref": evidence_ref}],
        "judgment": {
            "checker_ref": checker_ref,
            "epoch_ref": use["epoch_ref"],
            "grade": grade,
            "verdict": verdict,
            "reasons": [reason],
        },
    }
    validate("assurance", bundle)
    jref = store.put(bundle)
    return {**item, "judgment_ref": jref}


def _environment():
    return {
        "python": platform.python_version(),
        "packages": {p: metadata.version(p) for p in ("cvc5", "scipy", "sympy", "numpy")},
    }


class Paused(Exception):
    def __init__(self, reason, pending=None):
        self.reason = reason
        self.pending = pending


class CheckFailed(Exception):
    pass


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
            raw_inputs = _read_values(store, inputs)
            scope = store.put(
                {
                    "execution_ref": self.job,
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
                    store, self.job, path, pred, raw_inputs, scope, phase="pre",
                    ports=expected, vocabulary_refs=comp.get("vocabulary_refs", []),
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
            self._budget()
            if item["kind"] == "data":
                outputs = {
                    n: store.material(
                        item["blob_ref"], p, item["media_type"], comp.get("vocabulary_refs", [])
                    )
                    for n, p in output_ports.items()
                }
            elif item["kind"] == "bound":
                generated = _bound(
                    store, item, raw_inputs, expected, comp.get("vocabulary_refs", [])
                )
                if generated.keys() != output_ports.keys():
                    raise ValueError(
                        f"{path}: produced {sorted(generated)}; expected {sorted(output_ports)}"
                    )
                outputs = {
                    n: store.material(
                        store.blob(raw),
                        output_ports[n],
                        media,
                        comp.get("vocabulary_refs", []),
                    )
                    for n, (raw, media) in generated.items()
                }
            if outputs.keys() != output_ports.keys():
                raise Problem("invalid_plan", f"{path}: incomplete parent outputs")
            raw_outputs = _read_values(store, outputs)
            for pred in comp["contract"]["post"]:
                judgments.append(
                    _judge(
                        store, self.job, path, pred, raw_outputs, scope, phase="post",
                        ports=output_ports, vocabulary_refs=comp.get("vocabulary_refs", []),
                    )
                )
            for pred in item.get("constraints", []):
                judgments.append(
                    _judge(
                        store, self.job, path, pred, raw_outputs, scope, phase="system",
                        ports=output_ports, vocabulary_refs=comp.get("vocabulary_refs", []),
                    )
                )
            if path == "root":
                goal = store.get(self.frozen["goal_ref"])
                for criterion in goal["acceptance"]:
                    judgments.append(
                        _judge(
                            store, self.job, path, criterion, raw_outputs, scope, phase="goal",
                            ports=output_ports, vocabulary_refs=comp.get("vocabulary_refs", []),
                        )
                    )
            invalid = [j for j in judgments if j["verdict"] != "pass"]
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
            _save(store, self.job, self.state)
        if status != "succeeded":
            raise CheckFailed(reason)
        return outputs


def run(store, payload, request_key):
    init_execution(store.db)
    if "frozen_plan_ref" in payload:
        frozen = store.get(payload["frozen_plan_ref"])
    else:
        frozen = store.get(_job(store, payload["execution_ref"])["frozen"])
    from . import semantics

    with semantics.use(store, frozen["registry_key"], frozen.get("vocabulary_refs", [])):
        return _run(store, payload, request_key)


def _run(store, payload, request_key):
    if "frozen_plan_ref" in payload:
        frozen_ref = payload["frozen_plan_ref"]
        frozen = store.get(frozen_ref)
        if not store.db.execute("SELECT 1 FROM frozen_plans WHERE ref=?", (frozen_ref,)).fetchone():
            raise Problem("invalid_plan", "Expected the result of freeze")
        job = store.put(
            {"kind": "execution", "frozen_plan_ref": frozen_ref, "request_key": request_key}
        )
        epoch = _environment()
        state = {
            "frozen": frozen_ref,
            "status": "running",
            "deliveries": {},
            "outputs": {},
            "remaining_budget": frozen["budget"].copy(),
            "epoch_ref": store.put(epoch),
        }
        store.db.execute(
            "INSERT OR IGNORE INTO executions VALUES(?,?,?)", (job, frozen_ref, store.put(state))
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
                _save(store, job, state)
    evaluator = Evaluator(store, job, frozen, state)
    root = frozen["root"]
    inputs = dict(root.get("inputs", {}), **state["deliveries"])
    try:
        if store.put(_environment()) != state["epoch_ref"]:
            raise Problem(
                "environment", "Installed scientific environment differs from this execution"
            )
        _available(store, root)
        state["outputs"] = evaluator.node(root, "root", inputs)
        state.update(status="succeeded", reason="")
        state.pop("pending_step", None)
    except Paused as pause:
        state.update(status="waiting", reason=pause.reason)
        if pause.pending:
            state["pending_step"] = pause.pending
    except CheckFailed as failure:
        state.update(status="failed", reason=str(failure))
    except Problem as failure:
        if failure.code not in {"environment", "reference_unavailable"}:
            raise
        state.update(status="waiting", reason=f"{failure.code}: {failure}")
    evaluator.account_time()
    _save(store, job, state)
    return {"execution_ref": job}


def _draft_material(store, draft, target, job, step):
    """Evaluate a supplied producer under its own contracts before consuming its output."""
    outputs = [p for p in draft["interface"]["outputs"] if compatible(p, target)]
    if len(outputs) != 1:
        raise Problem("interface_mismatch", "The supplied component needs one matching output")
    output = outputs[0]
    acceptance = [
        dict(
            pred,
            evidence_kind=(
                "simulation"
                if pred["check_ref"].removeprefix("urn:noema:check:").startswith("control.")
                else "test"
            ),
            min_grade=1,
        )
        for pred in draft["contract"]["post"]
    ]
    goal = {"target": f"Supply {step}", "outputs": [output], "acceptance": acceptance}
    parent_frozen = store.get(_job(store, job)["frozen"])
    catalog = store.catalog(parent_frozen["registry_key"])
    from . import semantics

    active = semantics.current()
    vocabulary_refs = sorted(
        set(parent_frozen.get("vocabulary_refs", []))
        | set(draft.get("vocabulary_refs", []))
        | (set(active.extras) if active else set())
    )
    draft = dict(draft, vocabulary_refs=semantics.pin_ports(
        [*draft["interface"]["inputs"], *draft["interface"]["outputs"]],
        draft.get("vocabulary_refs"),
    ))
    goal["vocabulary_refs"] = sorted(
        set(goal.get("vocabulary_refs", [])) | set(draft["vocabulary_refs"])
    )
    selected = plan(goal, catalog, component=draft)
    if not selected.get("root") or selected["status"] != "planned":
        raise Problem(
            "invalid_plan", "The supplied component must have its required materials bound"
        )
    for definition in selected.get("definitions", []):
        store.put(definition)
    store.put(draft)
    parent = _job(store, job)
    frozen = {
        "kind": "frozen",
        "goal_ref": store.record_goal(goal),
        "registry_key": parent_frozen["registry_key"],
        "semantics_ref": parent_frozen["semantics_ref"],
        "semantic_rules_ref": parent_frozen["semantic_rules_ref"],
        "vocabulary_refs": vocabulary_refs,
        "plan_ref": store.put(selected),
        "root": selected["root"],
        "handoff_steps": [],
        "budget": parent["remaining_budget"].copy(),
    }
    subjob = run(
        store, {"frozen_plan_ref": _record_frozen(store, frozen)}, store.put([job, step, draft])
    )
    trace_ref = subjob["execution_ref"]
    result = _job(store, trace_ref)
    if result["status"] != "succeeded":
        raise ValueError(
            f"Supplied component failed its checks: {result.get('reason', result['status'])}"
        )
    return result["outputs"][output["name"]], trace_ref


def submit(store, payload):
    job = payload["execution_ref"]
    state = _job(store, job)
    frozen = store.get(state["frozen"])
    from . import semantics

    with semantics.use(store, frozen["registry_key"], frozen.get("vocabulary_refs", [])):
        return _submit(store, payload)


def _submit(store, payload):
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
            _save(store, job, state)
    return {
        "execution_ref": job,
        "step_id": step,
        "verdict": supplied["verdict"],
        "judgment_ref": jref,
    }


def inspect(store, projection, payload):
    init_execution(store.db)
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
        fields = ("claim_ref", "judgment_ref", "verdict", "evidence_kind", "grade", "scope_ref")
        summary = [{key: claim[key] for key in fields} for claim in claims]
        open_items = list(dict.fromkeys(c["check_ref"] for c in claims if c["verdict"] != "pass"))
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
            "open_obligations": open_items,
        }
    raise Problem("invalid_request", f"Unknown execution projection: {projection}")
