"""Plan routes, journal calls and assess immutable deliveries in the current task revision."""

from fractions import Fraction
from pathlib import Path
from time import monotonic, time_ns

from . import (
    execution,
    project_assessment as assessment,
    project_files,
    project_ledger,
    project_search,
    semantics,
)
from . import project_runtime as runtime
from .store import Problem, digest


def _new(manifest):
    return {
        "status": "running",
        "frontier": [project_search.start(manifest["outputs"])],
        "candidates": [],
        "expanded": 0,
        "unresolved": False,
        "attempts": [],
        "cache": {},
        "assessment_cache": {},
        "effects": {},
        "timing": {"elapsed_ms": 0, "budget_ms": manifest["budget"]["wall_ms"], "overtime_ms": 0},
        "remaining_budget": dict(manifest["budget"]),
        "gaps": [],
        "outputs": {},
        "judgments": [],
        "target": manifest["target"],
        "optimal": None,
        "missing": [],
    }


def read(store, project_ref):
    state = project_ledger.read(store, project_ref)
    shared = _component_budget(store, project_ref)
    if shared is not None:
        state["remaining_budget"].update(shared)
        timing = state["timing"]
        timing["elapsed_ms"] = max(timing["elapsed_ms"], timing["budget_ms"] - shared["wall_ms"])
    basis = assessment.basis(store, uses_library=state["uses_library"])
    if basis != state["basis_ref"]:
        manifest = store.get(state["manifest_ref"])
        pending_gaps = state["gaps"] if state.get("active") else []
        _reassess(store, state, manifest, state["manifest_ref"], basis)
        state["gaps"] = pending_gaps or [
            {"kind": "evidence_changed", "detail": "Reassess the saved deliveries"}
        ]
    return state


def _component_budget(store, owner):
    row = store.db.execute(
        "SELECT balance FROM execution_budgets WHERE owner=?", (owner,)
    ).fetchone()
    return store.get(row[0]) if row else None


def _save(store, state):
    with store.transaction():
        shared = {k: state["remaining_budget"][k] for k in ("expansions", "wall_ms")}
        store.db.execute(
            "INSERT INTO execution_budgets VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET balance=excluded.balance",
            (state["project_ref"], store.put(shared)),
        )
        project_ledger.save(store, state)


def actions(store, state):
    """Project the actual write intents and receipts of local and nested calls."""
    project = state.get("project_ref")
    if project is None:
        return []
    owners = {project}
    for trial in [*state["attempts"], state.get("active", {})]:
        owners.update(trial.get("executions", []))
    result = {}
    for owner in sorted(owners):
        for step, kind, ref in store.db.execute(
            """SELECT step,event,ref FROM execution_events WHERE job=?
               AND event IN ('started','action_result') ORDER BY seq""",
            (owner,),
        ):
            event = store.get(ref)
            if "action_key" not in event:
                continue
            key = event["action_key"]
            item = result.setdefault(
                key, {"action_key": key, "owner": owner, "step": step, "status": "started"}
            )
            if kind == "action_result":
                item.update(status="completed", receipt_ref=ref)
    return list(result.values())


def view(store, state):
    keys = (
        "project_ref",
        "status",
        "target",
        "attempts",
        "remaining_budget",
        "gaps",
        "outputs",
        "judgments",
        "optimal",
        "timing",
    )
    return {
        **{k: state[k] for k in keys if k in state},
        "actions": actions(store, state),
        **({"revision_ref": state["revision_ref"]} if "revision_ref" in state else {}),
        "search": {
            "examined": state["expanded"],
            "pending": len(state["frontier"]),
            "candidates": len(state["candidates"]),
            "incomplete": state["unresolved"] or bool(state["frontier"]),
        },
    }


def _search(manifest, state, charge):
    while state["frontier"]:
        charge("expansions")
        current = state["frontier"].pop()
        state["expanded"] += 1
        if "needs" in current:
            more, leaf, gap = project_search.resolve_route(manifest, current)
            state["frontier"].extend(more)
            if leaf is not None:
                state["frontier"].append(leaf)
            if gap and gap not in state["missing"]:
                state["missing"].append(gap)
        else:
            more, candidate, incomplete = project_search.parameter_choice(
                manifest, current, state["remaining_budget"]["wall_ms"]
            )
            state["frontier"].extend(more)
            state["unresolved"] |= incomplete
            if candidate and not any(
                c["route_ref"] == candidate["route_ref"] for c in state["candidates"]
            ):
                state["candidates"].append(candidate)


def _writes(manifest, route):
    return any(
        project_search.definition(manifest, route, call)["effects"] == "write"
        for call in route["order"]
    )


def _rank(manifest, route):
    return (
        _writes(manifest, route),
        -len(route["anticipated_claims"]),
        Fraction(route["cost"]),
        -project_search.named_outputs(manifest, route["bindings"]),
        route["route_ref"],
    )


class Exhausted(Exception):
    pass


def _drive(store, state, manifest, *, preview=False, observed=None):
    remaining = state["remaining_budget"]
    last = monotonic()

    def account():
        nonlocal last
        now = monotonic()
        spent = int((now - last) * 1000)
        remaining["wall_ms"] = max(0, remaining["wall_ms"] - spent)
        timing = state["timing"]
        timing["elapsed_ms"] += spent
        timing["overtime_ms"] = max(0, timing["elapsed_ms"] - timing["budget_ms"])
        last += spent / 1000

    def check_time():
        account()
        if remaining["wall_ms"] <= 0:
            raise Exhausted

    def charge(kind):
        check_time()
        if remaining[kind] <= 0:
            raise Exhausted
        remaining[kind] -= 1

    state["status"] = "running"
    state["gaps"] = []
    try:
        with semantics.use(store, manifest["registry_key"]):
            _search(manifest, state, charge)
    except Exhausted:
        if not state["candidates"] and not state.get("active"):
            state.update(
                status="unknown",
                gaps=[{"kind": "budget_shortfall", "detail": "Search checkpoint retained"}],
            )
            return
    state["candidates"].sort(key=lambda route: _rank(manifest, route))
    if preview:
        state["status"] = (
            "planned" if state["candidates"] else ("waiting" if state["missing"] else "blocked")
        )
        state["gaps"] = [] if state["candidates"] else state["missing"]
        if not state["candidates"] and state["unresolved"]:
            state.update(status="unknown", gaps=[{"kind": "unresolved_parameters"}])
        account()
        return
    try:
        while state.get("reassess"):
            check_time()
            source = state["attempts"][state["reassess"][-1]]
            state["attempts"].append(
                assessment.assess(store, state, manifest, dict(source), check_time)
            )
            state["reassess"].pop()
            _save(store, state)
        if state.pop("exclude_reassessed", False):
            tried = {
                digest([r["calls"], r["bindings"], r["parameters"]])
                for _, r in assessment.current(state)
            }
            state["candidates"] = [
                c
                for c in state["candidates"]
                if digest([c["calls"], c["bindings"], c["parameters"]]) not in tried
            ]
        while state.get("active") or state["candidates"]:
            if not state.get("active"):
                if state.get("selection"):
                    break
                winner = assessment.best(assessment.current(state), manifest)
                if winner and winner[1]["status"] in {"selected", "succeeded"}:
                    if not manifest.get("optimize"):
                        break
                    state["candidates"] = [
                        c
                        for c in state["candidates"]
                        if Fraction(c["cost"]) < Fraction(winner[1]["cost"])
                    ]
                    if not state["candidates"]:
                        break
                if _writes(manifest, state["candidates"][0]):
                    if state["frontier"]:
                        raise Exhausted
                    if len(state["effects"]) >= manifest.get("effect_trials", 1):
                        break
                charge("trials")
                candidate = state["candidates"].pop(0)
                state["active"] = {
                    "route": candidate,
                    "dependencies": project_files.dependencies(
                        store, manifest, candidate["order"], candidate["calls"]
                    ),
                    "finished": {},
                    "executions": [],
                    "position": 0,
                }
                state["active"]["frozen_ref"] = store.put(
                    {
                        "route": candidate,
                        "dependencies": state["active"]["dependencies"],
                        "manifest_ref": state["manifest_ref"],
                        "budget_owner": state["project_ref"],
                    }
                )
                # Nested component calls debit this execution's single budget owner.
                _save(store, state)
            active = state["active"]
            route = active["route"]
            nodes = active["finished"]
            used_sources = set()
            for name in route["order"]:
                step = project_search.definition(manifest, route, name)
                if step.get("source_ref"):
                    used_sources.add(step["source_ref"])
                used_sources.update(step.get("modules", {}).values())
                if "component_ref" in step:
                    from .qualification import _source_closure

                    component = store.get(step["component_ref"])
                    impl = next(
                        r for r in component["realizations"] if r["id"] == step["realization"]
                    )
                    used_sources.update(_source_closure(store, component, impl))

            def artifact(binding):
                name, output = binding
                return manifest["materials"][output] if name == "material" else nodes[name][output]

            failure = None
            for pos in range(active["position"], len(route["order"])):
                name = route["order"][pos]
                step = project_search.definition(manifest, route, name)
                inputs = {k: artifact(route["bindings"][name + "/" + k]) for k in step["inputs"]}
                dependencies = project_files.dependencies(store, manifest, [name], route["calls"])
                if dependencies[name] != active["dependencies"][name]:
                    state.update(
                        status="waiting",
                        gaps=[
                            {
                                "kind": "environment",
                                "step": name,
                                "expected": active["dependencies"][name],
                                "actual": dependencies[name],
                            }
                        ],
                    )
                    return
                params = route["parameters"][name]
                cache_key = digest([step, dependencies[name], inputs, params])
                action_key = digest([state["project_ref"], active["frozen_ref"], name])
                try:
                    if step["effects"] == "write" and route["route_ref"] not in state["effects"]:
                        state["effects"][route["route_ref"]] = active["frozen_ref"]
                        _save(store, state)
                    if step["effects"] == "pure" and cache_key in state["cache"]:
                        outcome = state["cache"][cache_key]
                    else:

                        def invoke(key):
                            registered = "component_ref" in step
                            if registered:
                                account()
                                _save(store, state)
                            try:
                                values, executions = runtime.evaluate(
                                    store,
                                    manifest,
                                    step,
                                    inputs,
                                    params,
                                    state["project_ref"],
                                    action_key,
                                    key,
                                    observed=observed if registered else None,
                                )
                            finally:
                                if registered:
                                    account()
                                    shared = _component_budget(store, state["project_ref"])
                                    remaining["expansions"] = shared["expansions"]
                                    remaining["wall_ms"] = min(
                                        shared["wall_ms"], remaining["wall_ms"]
                                    )

                            return {
                                "outputs": {
                                    k: runtime.pack(store, v, route["output_ports"][name][k])
                                    for k, v in values.items()
                                },
                                "executions": executions,
                            }

                        if "component_ref" in step:
                            # The component evaluator journals and charges each actual node.
                            outcome = invoke(None)
                            if step["effects"] == "pure":
                                state["cache"][cache_key] = outcome
                        elif step["effects"] == "write":
                            # A selected delivery may write. A refuted delivery is never replayed on a new route.
                            def charge_action():
                                charge("expansions")
                                _save(store, state)

                            evidence = None
                            if observed and observed["action_key"] == action_key:
                                if observed["outputs"].keys() != step["outputs"].keys():
                                    raise Problem(
                                        "interface_mismatch",
                                        "Observation must cover all action outputs",
                                    )
                                evidence = {"outputs": {}, "executions": []}
                                for k, r in observed["outputs"].items():
                                    evidence["outputs"][k] = runtime.observed_artifact(
                                        store, r, route["output_ports"][name][k]
                                    )
                            outcome = execution.run_action(
                                store,
                                state["project_ref"],
                                name + "/" + action_key,
                                action_key,
                                replayable=step.get("replay") == "idempotent",
                                run=invoke,
                                charge=charge_action,
                                observed=evidence,
                            )
                        else:
                            charge("expansions")
                            outcome = invoke(None)
                            state["cache"][cache_key] = outcome
                    nodes[name] = outcome["outputs"]
                    active["executions"].extend(outcome["executions"])
                    active.setdefault("step_executions", {})[name] = outcome["executions"]
                    active["position"] = pos + 1
                    account()
                    _save(store, state)
                except execution.Paused as error:
                    if error.reason == "budget_exhausted":
                        raise Exhausted from error
                    state.update(
                        status="waiting",
                        gaps=[
                            {
                                "kind": "outcome_unknown",
                                "step": name,
                                "action_key": action_key,
                                "detail": error.reason,
                            }
                        ],
                    )
                    return
                except Problem as error:
                    if getattr(error, "execution_ref", None):
                        if error.execution_ref not in active["executions"]:
                            active["executions"].append(error.execution_ref)
                    if getattr(error, "action_key", None):
                        state.update(
                            status="waiting",
                            gaps=[
                                {
                                    "kind": "outcome_unknown",
                                    "step": name,
                                    "action_key": error.action_key,
                                    "execution_ref": error.execution_ref,
                                    "detail": str(error),
                                }
                            ],
                        )
                        return
                    if observed:
                        raise
                    if error.code in {"environment", "reference_unavailable"}:
                        state.update(
                            status="waiting",
                            gaps=[{"kind": error.code, "step": name, "detail": str(error)}],
                        )
                        return
                    failure = {"kind": error.code, "step": name, "detail": str(error)}
                    break
                except (OSError, ImportError) as error:
                    state.update(
                        status="waiting",
                        gaps=[{"kind": "environment", "step": name, "detail": str(error)}],
                    )
                    return
                except Exception as error:
                    if isinstance(error, Exhausted):
                        raise
                    failure = {
                        "kind": "step_failed",
                        "step": name,
                        "detail": f"{type(error).__name__}: {error}",
                    }
                    break
            outputs = (
                {}
                if failure
                else {
                    project_files.output_name(p): artifact(route["bindings"][f"$goal/{i}"])
                    for i, p in enumerate(manifest["outputs"])
                }
            )
            record = {
                "revision_ref": state["revision_ref"],
                "route_ref": route["route_ref"],
                "frozen_ref": active["frozen_ref"],
                "order": route["order"],
                "calls": route["calls"],
                "parameters": route["parameters"],
                "bindings": route["bindings"],
                "cost": route["cost"],
                "executions": active["executions"],
                "outputs": {k: v["blob_ref"] for k, v in outputs.items()},
                "judgments": [],
                "status": "failed",
            }
            if failure:
                record["failure"] = failure
            else:
                record["delivery_ref"] = store.put(
                    {
                        "outputs": outputs,
                        "dependencies": active["dependencies"],
                        "route": dict(route, step_executions=active.get("step_executions", {})),
                        "sources": sorted(used_sources),
                    }
                )
                state["outputs"] = record["outputs"]
                record = assessment.assess(store, state, manifest, record, check_time)
            state["attempts"].append(record)
            del state["active"]
            _save(store, state)
        assessment.finish(store, state, manifest, _save, check_time)
    except Exhausted:
        state.update(
            status="unknown",
            gaps=[{"kind": "budget_shortfall", "detail": "Add budget to resume this checkpoint"}],
        )
    finally:
        account()
        if "deadline_ms" in manifest:
            timing = state["timing"]
            timing["deadline_ms"] = manifest["deadline_ms"]
            timing["delivery_elapsed_ms"] = max(0, (time_ns() - state["started_ns"]) // 1_000_000)
            timing["deadline_met"] = timing["delivery_elapsed_ms"] <= manifest["deadline_ms"]
            if not timing["deadline_met"] and state["outputs"]:
                if state["status"] == "succeeded":
                    state.update(status="partial", optimal=False)
                state["gaps"].append(
                    {
                        "kind": "deadline_missed",
                        "deadline_ms": manifest["deadline_ms"],
                        "elapsed_ms": timing["delivery_elapsed_ms"],
                    }
                )


def start(store, path, request_key=None):
    if request_key is None:
        manifest = project_files.load(store, path)
        state = _new(manifest)
        state["started_ns"] = time_ns()
        _drive(store, state, manifest, preview=True)
        item = view(store, state)
        if state["candidates"]:
            item["search"]["selected"] = state["candidates"][0]
        return item
    job = digest({"project": str(Path(path).resolve()), "request_key": request_key})
    row = store.db.execute("SELECT ref FROM projects WHERE ref=?", (job,)).fetchone()
    if not row:
        manifest = project_files.load(store, path)
        state = dict(
            _new(manifest), project_ref=job, manifest_ref=store.put(manifest), started_ns=time_ns()
        )
        state["uses_library"] = any(c.get("predicate") for c in manifest["checks"])
        state["basis_ref"] = assessment.basis(store, uses_library=state["uses_library"])
        state["revision_ref"] = store.put(
            {"manifest_ref": state["manifest_ref"], "basis_ref": state["basis_ref"]}
        )
        _save(store, state)
    return resume(store, job)


def resume(store, job, extra=None, request_key=None, observed=None):
    state = read(store, job)
    if observed and not any(
        gap.get("action_key") == observed["action_key"] for gap in state["gaps"]
    ):
        raise Problem(
            "invalid_request", "Observation must identify this project's unresolved action"
        )
    if extra and request_key not in state.get("extensions", []):
        for k, v in extra.items():
            state["remaining_budget"][k] += v
        state["timing"]["budget_ms"] += extra.get("wall_ms", 0)
        state.setdefault("extensions", []).append(request_key)
        _save(store, state)
    if state["status"] in {"succeeded", "partial", "blocked"} and not (
        state["optimal"] is False and extra and not state.get("selection")
    ):
        return view(store, state)
    manifest = store.get(state["manifest_ref"])
    with semantics.use(store, manifest["registry_key"]):
        _drive(store, state, manifest, observed=observed)
    _save(store, state)
    return view(store, state)


def supplement(store, payload):
    state = read(store, payload["project_ref"])
    if state.get("active"):
        raise Problem("invalid_request", "Resolve the active call before revising its task")
    manifest = store.get(state["manifest_ref"])
    with semantics.use(store, manifest["registry_key"]):
        return _revise(store, state, manifest, payload)


def _revise(store, state, manifest, payload):
    base = Path(manifest["directory"])
    if "step" in payload:
        step = project_files.freeze_step(
            store, base, payload["step"], store.catalog(manifest["registry_key"]), manifest["ports"]
        )
        if step["id"] in manifest["steps"] and manifest["steps"][step["id"]] != step:
            raise Problem("key_conflict", "Existing step has a different definition")
        manifest["steps"][step["id"]] = step
        section, declaration = "steps", payload["step"]
    elif "material" in payload:
        name, material = payload["name"], payload["material"]
        frozen = project_files.freeze_material(store, base, material, manifest["ports"])
        if name in manifest["materials"] and manifest["materials"][name] != frozen:
            raise Problem(
                "goal_changed", "Start a new engineering run to replace a fixed project input"
            )
        manifest["materials"][name] = frozen
        project_files.validate_lineage(manifest["materials"])
        section, declaration = "materials", {name: material}
    else:
        check = project_files.freeze_files(store, base, payload["check"])
        if check["output"] not in {project_files.output_name(out) for out in manifest["outputs"]}:
            raise Problem("invalid_request", "Unknown deliverable")
        manifest["checks"] = [c for c in manifest["checks"] if c["id"] != check["id"]] + [check]
        section, declaration = "checks", payload["check"]
    manifest["source_ref"] = project_files.write_supplement(store, manifest, section, declaration)
    revision = store.put(manifest)
    if revision == state["manifest_ref"]:
        return view(store, state)
    state["uses_library"] = any(c.get("predicate") for c in manifest["checks"])
    _reassess(
        store,
        state,
        manifest,
        revision,
        assessment.basis(store, uses_library=state["uses_library"]),
    )
    _save(store, state)
    return view(store, state)


def _reassess(store, state, manifest, revision, basis):
    """Open a new assessment revision while preserving every executed call and receipt."""
    state.pop("selection", None)
    reassess = {}
    for i, attempt in enumerate(state["attempts"]):
        if attempt.get("delivery_ref"):
            reassess[attempt["delivery_ref"]] = i
    state.update(
        manifest_ref=revision,
        revision_ref=store.put({"manifest_ref": revision, "basis_ref": basis}),
        basis_ref=basis,
        reassess=list(reversed(reassess.values())),
        exclude_reassessed=bool(reassess),
        outputs={},
        judgments=[],
        optimal=None,
        frontier=[project_search.start(manifest["outputs"])],
        candidates=[],
        missing=[],
        gaps=[],
        status="ready",
        unresolved=False,
    )
