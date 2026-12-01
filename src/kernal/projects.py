"""Goal-driven project runs. SQLite advances a pointer to each immutable search checkpoint."""

from fractions import Fraction
from pathlib import Path
from time import monotonic

from . import execution, project_files, project_search, semantics
from .project_runtime import check_deliveries, evaluate, library_judgment, pack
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
        "remaining_budget": dict(manifest["budget"]),
        "gaps": [],
        "outputs": {},
        "judgments": [],
        "target": manifest["target"],
        "optimal": None,
        "missing": [],
    }


def read(store, project_ref):
    row = store.db.execute("SELECT latest FROM projects WHERE ref=?", (project_ref,)).fetchone()
    if not row:
        raise Problem("reference_unavailable", "Unknown project execution")
    state = store.get(row[0])
    shared = _component_budget(store, project_ref)
    if shared is not None:
        state["remaining_budget"].update(shared)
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
        store.db.execute(
            "UPDATE projects SET latest=?,status=? WHERE ref=?",
            (store.put(state), state["status"], state["project_ref"]),
        )


def view(state):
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
    )
    return {
        **{k: state[k] for k in keys if k in state},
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


def _rank(route):
    return (-len(route["anticipated_claims"]), Fraction(route["cost"]), route["route_ref"])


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
        last += spent / 1000

    def charge(kind):
        account()
        if remaining["wall_ms"] <= 0 or remaining[kind] <= 0:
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
    state["candidates"].sort(key=_rank)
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
        while state.get("active") or state["candidates"]:
            if not state.get("active"):
                if (
                    manifest.get("optimize")
                    and "best_cost" in state
                    and all(
                        Fraction(c["cost"]) >= Fraction(state["best_cost"])
                        for c in state["candidates"]
                    )
                ):
                    state["candidates"] = []
                    break
                charge("trials")
                candidate = state["candidates"].pop(0)
                state["active"] = {
                    "route": candidate,
                    "dependencies": project_files.dependencies(store, manifest, candidate["order"]),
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
                step = manifest["steps"][name]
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
                step = manifest["steps"][name]
                inputs = {k: artifact(route["bindings"][name + "/" + k]) for k in step["inputs"]}
                dependencies = project_files.dependencies(store, manifest, [name])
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
                    if step["effects"] == "pure" and cache_key in state["cache"]:
                        outcome = state["cache"][cache_key]
                    else:

                        def invoke(key):
                            nonlocal last
                            registered = "component_ref" in step
                            if registered:
                                account()
                                _save(store, state)
                            try:
                                values, executions = evaluate(
                                    store,
                                    manifest,
                                    step,
                                    inputs,
                                    params,
                                    state["project_ref"],
                                    action_key,
                                    key,
                                )
                            finally:
                                if registered:
                                    remaining.update(_component_budget(store, state["project_ref"]))
                                    last = monotonic()

                            return {
                                "outputs": {
                                    k: pack(store, v, route["output_ports"][name][k])
                                    for k, v in values.items()
                                },
                                "executions": executions,
                            }

                        if "component_ref" in step:
                            # The component evaluator journals and charges each actual node.
                            outcome = invoke(None)
                            if step["effects"] == "write":
                                active["external"] = True
                            else:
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
                                    raw = store.read(r)
                                    import json

                                    value = json.loads(raw)
                                    evidence["outputs"][k] = pack(
                                        store, value, route["output_ports"][name][k]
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
                            active["external"] = True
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
            judgments = (
                []
                if failure
                else check_deliveries(
                    store,
                    manifest,
                    route,
                    outputs,
                    used_sources,
                    {
                        j["reference_ref"]
                        for a in state["attempts"]
                        for j in a["judgments"]
                        if j.get("held_out")
                    },
                )
            )
            criteria = {c["id"]: c for c in manifest["checks"]}
            selected = dict(route, step_executions=active.get("step_executions", {}))
            judgments = [
                library_judgment(store, manifest, selected, criteria[j["claim"]], j)
                if j.get("claim") in criteria
                else j
                for j in judgments
            ]
            passed = bool(judgments) and all(
                j["verdict"] in ("supported", "conditional") for j in judgments
            )
            record = {
                "route_ref": route["route_ref"],
                "frozen_ref": active["frozen_ref"],
                "order": route["order"],
                "parameters": route["parameters"],
                "bindings": route["bindings"],
                "cost": route["cost"],
                "executions": active["executions"],
                "outputs": {k: v["blob_ref"] for k, v in outputs.items()},
                "judgments": judgments,
                "status": "succeeded" if passed else "partial" if outputs else "failed",
            }
            if failure:
                record["failure"] = failure
            state["attempts"].append(record)
            score = sum(j["verdict"] in ("supported", "conditional") for j in judgments)
            if outputs and (
                ("best_cost" not in state and score >= state.get("score", -1))
                or (passed and Fraction(route["cost"]) < Fraction(state["best_cost"]))
            ):
                state.update(outputs=record["outputs"], judgments=judgments, score=score)
            if passed:
                if "best_cost" not in state or Fraction(route["cost"]) < Fraction(
                    state["best_cost"]
                ):
                    state["best_cost"] = route["cost"]
            external = active.get("external")
            if external:
                state["externally_delivered"] = True
            del state["active"]
            _save(store, state)
            if (passed and not manifest.get("optimize")) or external:
                break
        if "best_cost" in state:
            state["status"] = "succeeded"
            if manifest.get("optimize"):
                state["optimal"] = (
                    not state["unresolved"]
                    and not state["frontier"]
                    and not state["candidates"]
                    and all(
                        Fraction(attempt["cost"]) >= Fraction(state["best_cost"])
                        or any(j["verdict"] == "refuted" for j in attempt["judgments"])
                        for attempt in state["attempts"]
                    )
                )
        elif state["frontier"] or state["unresolved"]:
            state.update(
                status="unknown",
                gaps=[
                    {"kind": "budget_shortfall" if state["frontier"] else "unresolved_parameters"}
                ],
            )
        elif state["outputs"]:
            state.update(
                status="partial",
                gaps=[
                    {"kind": "missing_evidence", "output": j["output"], "detail": j["reason"]}
                    for j in state["judgments"]
                    if j["verdict"] not in ("supported", "conditional")
                ],
            )
        elif state["missing"]:
            state.update(status="waiting", gaps=list(state["missing"]))
        else:
            state.update(
                status="blocked",
                gaps=[
                    {"kind": "no_feasible_route", "detail": "All declared alternatives exhausted"}
                ],
            )
    except Exhausted:
        state.update(
            status="unknown",
            gaps=[{"kind": "budget_shortfall", "detail": "Add budget to resume this checkpoint"}],
        )
    finally:
        account()


def start(store, path, request_key=None):
    if request_key is None:
        manifest = project_files.load(store, path)
        state = _new(manifest)
        _drive(store, state, manifest, preview=True)
        item = view(state)
        if state["candidates"]:
            item["search"]["selected"] = state["candidates"][0]
        return item
    job = digest({"project": str(Path(path).resolve()), "request_key": request_key})
    row = store.db.execute("SELECT latest FROM projects WHERE ref=?", (job,)).fetchone()
    if not row:
        manifest = project_files.load(store, path)
        state = dict(_new(manifest), project_ref=job, manifest_ref=store.put(manifest))
        store.db.execute(
            "INSERT INTO projects VALUES(?,?,?,?)",
            (job, store.put(state), "running", manifest["target"]),
        )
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
        state.setdefault("extensions", []).append(request_key)
        _save(store, state)
    if state.get("externally_delivered"):
        return view(state)
    if state["status"] == "succeeded" and not (state["optimal"] is False and extra):
        return view(state)
    _drive(store, state, store.get(state["manifest_ref"]), observed=observed)
    _save(store, state)
    return view(state)


def supplement(store, payload):
    state = read(store, payload["project_ref"])
    if state.get("active") or state["status"] == "succeeded" or state.get("externally_delivered"):
        raise Problem(
            "invalid_request",
            "A supplement requires a project with an open capability or evidence gap",
        )
    manifest = store.get(state["manifest_ref"])
    base = Path(manifest["directory"])
    if "step" in payload:
        step = project_files.freeze_step(
            store, base, payload["step"], store.catalog(manifest["registry_key"])
        )
        if step["id"] in manifest["steps"] and manifest["steps"][step["id"]] != step:
            raise Problem("key_conflict", "Existing step has a different definition")
        manifest["steps"][step["id"]] = step
        section, declaration = "steps", payload["step"]
    elif "material" in payload:
        name, material = payload["name"], payload["material"]
        frozen = project_files.freeze_material(store, base, material)
        if name in manifest["materials"] and manifest["materials"][name] != frozen:
            raise Problem(
                "goal_changed", "Start a new engineering run to replace a fixed project input"
            )
        manifest["materials"][name] = frozen
        section, declaration = "materials", {name: material}
    else:
        check = project_files.freeze_files(store, base, payload["check"])
        if check["output"] not in {project_files.output_name(out) for out in manifest["outputs"]}:
            raise Problem("invalid_request", "Unknown deliverable")
        manifest["checks"] = [c for c in manifest["checks"] if c["id"] != check["id"]] + [check]
        section, declaration = "checks", payload["check"]
    manifest["source_ref"] = project_files.write_supplement(store, manifest, section, declaration)
    state.update(
        manifest_ref=store.put(manifest),
        frontier=[project_search.start(manifest["outputs"])],
        candidates=[],
        missing=[],
        gaps=[],
        status="running",
        unresolved=False,
    )
    _save(store, state)
    return view(state)
