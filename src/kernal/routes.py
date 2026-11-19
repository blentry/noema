"""Core-owned views, fair work selection, and bounded automatic advancement."""

import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path

from .autonomous_input import FAMILY, interpretations_for
from .goal_graph import latest_record, root_problem, root_summary
from .knowledge_query import author_snapshot, historical_functions
from .plan_inputs import input_refs, scoped_inputs
from .planning import fair_operation_order, missing_inputs, operation_record, relevant_operations
from .semantic_session import digest
from .state import Ref, ResearchError

DEFAULT_BUDGET = {
    "total_timeout_ms": 300000,
    "max_method_calls": 128,
    "method_timeout_ms": 20000,
}


def context(core, state, members, request):
    root = root_problem(core, state, members)
    if root is None:
        return request
    spec = request.contents["spec"]
    previous = latest_record(core, state, request.problem_ref)
    routes, recipes, candidates, products = [], [], [], []
    for ref, kind in members.values():
        if kind != "problem":
            continue
        value = core._content(ref)
        if (
            value.get("role") != "ResearchRoute"
            or value.get("root_problem_ref") != root.json()
        ):
            continue
        current = latest_record(core, state, ref)
        routes.append({
            "ref": ref.json(), "content": value, "record": current,
            "kind": value.get("route_kind"),
            "interpretation_id": value.get("interpretation_id", "default"),
        })
    owners_by_ref = {Ref(**route["ref"]): route for route in routes}
    for ref, kind in members.values():
        if kind != "process_link":
            continue
        detail = core.inspect({"ref": ref.json()})
        relation = detail["content"]
        if relation["relation_type"] != "method_contribution" or not detail[
            "origin"
        ].startswith("method:"):
            continue
        participants = relation["participants"]
        owners = [p["ref"] for p in participants if p["role"] == "problem"]
        if len(owners) != 1 or Ref(**owners[0]) not in owners_by_ref:
            continue
        owner = owners_by_ref[Ref(**owners[0])]
        judgment_refs = [p["ref"] for p in participants if p["role"] == "judgment"]
        for p in participants:
            if p["role"] != "result":
                continue
            value = core._content(Ref(**p["ref"]))
            if (not isinstance(value, dict) or value.get("route_problem_ref") != owners[0]
                    or value.get("root_problem_ref") != root.json()
                    or value.get("interpretation_id", "default") != owner["interpretation_id"]):
                continue
            if value.get("role") == "PlanningResult":
                products.append({"ref": p["ref"], "content": value, "evidence_refs": detail["evidence_refs"]})
            if (
                value.get("role") == "ResearchCandidate"
                and value.get("root_problem_ref") == root.json()
            ):
                judgments = [core.inspect({"ref": j}) for j in judgment_refs]
                if any(
                    j.get("target_ref") == p["ref"] and j["evidence_refs"]
                    for j in judgments
                ):
                    candidates.append(
                        {
                            "ref": p["ref"],
                            "content": value,
                            "judgment_refs": judgment_refs,
                            "evidence_refs": detail["evidence_refs"],
                        }
                    )
    study = core.db.execute(
        "SELECT study_id FROM studies WHERE state_id=?", (state.id,)
    ).fetchone()[0]
    providers = historical_functions(core, Ref(study, 1))
    for row in core.db.execute(
        """SELECT DISTINCT v.id,v.revision,v.content_json FROM object_versions v
        JOIN objects o ON o.id=v.id JOIN state_members m ON m.object_id=v.id AND m.object_revision=v.revision
        JOIN studies s ON s.state_id=m.state_id AND s.current_revision=m.state_revision
        WHERE o.kind='knowledge' AND v.origin LIKE 'method:%' AND s.study_id!=?
        ORDER BY v.id,v.revision""",
        (study,),
    ):
        value = json.loads(row["content_json"])
        if value.get("role") == "DerivationRecipe" and value.get("schema") == 1:
            recipes.append(
                {
                    "ref": {"id": row["id"], "revision": row["revision"]},
                    "content": value,
                }
            )
    author, diagnostics = None, []
    try:
        author = author_snapshot(core.knowledge_dir, spec["files"])
    except (ResearchError, OSError, ValueError) as exc:
        diagnostics.append({"category": "author_archive", "message": str(exc)})
    sources = sorted(Path(__file__).parent.glob("*.py")) + sorted(
        Path(__file__).parent.glob("worker/src/main/scala/noema/*.scala")
    )
    method_source = hashlib.sha256(
        b"".join(path.read_bytes() for path in sources)
    ).hexdigest()
    corpus_key = digest(
        {
            "providers": providers,
            "author": author,
            "recipes": recipes,
            "diagnostics": diagnostics,
            "method_source": method_source,
        }
    )
    conditional = [
        c["ref"] for c in candidates if c["content"]["assessment"] == "conditional"
    ]
    saved_targets = previous["content"].get("targets", {}) if previous else {}
    if not saved_targets and previous and previous["content"].get("target"):
        saved_targets = {"default": previous["content"]["target"]}
    plans = []
    for ref, kind in members.values():
        if kind != "knowledge":
            continue
        value = core._content(ref)
        if value.get("role") == "PlanGeneration" and value.get("root_problem_ref") == root.json():
            plans.append({"ref": ref.json(), **value})
    plans.sort(key=lambda item: item["generation"])
    latest_plan = plans[-1] if plans else None
    replan_required = bool(
        latest_plan
        and (
            not isinstance(latest_plan.get("published_state_ref"), dict)
            or state.revision > latest_plan["published_state_ref"].get("revision", 0)
        )
    )
    return replace(
        request,
        root_problem_ref=root,
        contents={
            **request.contents,
            "research": {
                "root": root.json(),
                "previous": previous,
                "routes": routes,
                "candidates": candidates,
                "products": products,
                "providers": providers,
                "recipes": recipes,
                "author": author,
                "diagnostics": diagnostics,
                "corpus_key": corpus_key,
                "plans": plans,
                "replan_required": replan_required,
                "targets": saved_targets,
            },
        },
        search_context={
            "previous": previous["ref"] if previous else None,
            "corpus_key": corpus_key,
            "conditional_candidates": conditional,
        },
    )


def retry_allowed(progress, corpus_key, timeout_ms):
    return (
        progress.get("corpus_key") != corpus_key
        or not progress.get("done")
        or (progress.get("retryable") and timeout_ms > progress.get("budget", 0))
    )


def select(core, state, members, methods, budget):
    from .orchestration import _attempt_key, _method_request

    root = root_problem(core, state, members)
    if root is None or core._progress(state)[root][0] == "answered":
        return None
    root_request = context(
        core,
        state,
        members,
        _method_request(core, root, budget["method_timeout_ms"], state),
    )
    data = root_request.contents["research"]
    raw_input = root_request.contents["spec"]["input"]
    interpretations = interpretations_for(raw_input)
    selected_interpretation = raw_input.get("selected_interpretation")
    previous_content = (data.get("previous") or {}).get("content", {})
    ready_interpretations = {
        item["id"] for item in previous_content.get("interpretations", [])
        if item.get("status") in {"ready", "candidate_supported_root_open"}
    }
    active_interpretations = [
        item["id"] for item in interpretations
        if selected_interpretation is None or item["id"] == selected_interpretation
    ]
    if data.get("previous") and "interpretations" in previous_content:
        active_interpretations = [
            item for item in active_interpretations if item in ready_interpretations
        ]
    planning_operations = []
    open_obligations = {}
    for interpretation_id in active_interpretations:
        target = data.get("targets", {}).get(interpretation_id, {})
        obligation_state = target.get("obligations", {})
        open_obligations[interpretation_id] = {
            "candidate_generation",
            *(kind for kind, assessment in obligation_state.items()
              if assessment != "established"),
        }
    for method in methods:
        capability = method.describe()
        if capability.family != FAMILY:
            continue
        for interpretation_id in active_interpretations:
            for operation in capability.planning_operations:
                planning_request = replace(
                    root_request,
                    contents={
                        **root_request.contents,
                        "spec": {
                            **root_request.contents["spec"],
                            "route_kind": operation.operation_id,
                            "route_method_id": capability.method_id,
                            "route_method_version": capability.version,
                            "interpretation_id": interpretation_id,
                        },
                    },
                )
                planning_ready = getattr(method, "planning_ready", None)
                if planning_ready is not None and not planning_ready(
                    planning_request, operation
                ):
                    continue
                planning_operations.append({
                    "method_id": capability.method_id,
                    "version": capability.version,
                    "operation": operation,
                    "interpretation_id": interpretation_id,
                })
    def describe_operation(item):
        return operation_record(item["method_id"], item["operation"], item["version"], item["interpretation_id"])

    records = [describe_operation(item) for item in planning_operations]
    selected_ids = set()
    for branch in active_interpretations:
        scoped = [item for item in records if item["interpretation_id"] == branch]
        selected_ids.update(item["task_id"] for item in relevant_operations(
            scoped, open_obligations[branch],
            {"target", "saved_recipe", "parameter_bindings", "provider_contract"},
        ))
    planning_operations = [item for item in planning_operations if describe_operation(item)["task_id"] in selected_ids]
    registry_key = digest([
        describe_operation(item) for item in planning_operations
    ])
    previous = data["previous"]
    root_request = replace(
        root_request,
        search_context={**root_request.search_context, "planning_registry": registry_key},
    )
    existing_task_ids = set()
    for route in data["routes"]:
        content = route["content"]
        task_id = content.get("plan_task_id")
        if task_id is None:
            task_id = (
                content.get("method_id", "autonomous-research")
                + "@" + content.get("method_version", "1")
                + ":" + content.get("route_kind", "")
            )
            if content.get("interpretation_id", "default") != "default":
                task_id += "#" + content["interpretation_id"]
        existing_task_ids.add(task_id)
    missing_operations = [
        item for item in planning_operations
        if describe_operation(item)["task_id"] not in existing_task_ids
    ]
    if not previous or "target" not in previous["content"]:
        missing_operations = []
    data["planning_operations"] = planning_operations
    data["missing_planning_operations"] = missing_operations
    data["planning_registry"] = registry_key
    data["planning_state_ref"] = state.json()
    accepted_keys = (
        set(previous["content"].get("evaluated_candidates", [])) if previous else set()
    )
    fresh = [
        c
        for c in data["candidates"]
        if digest(c["ref"]) not in accepted_keys
        and c["content"]["assessment"] == "supported"
    ]
    candidate_pool = [
        candidate for candidate in data["candidates"]
        if candidate["content"]["assessment"] == "supported"
    ]
    requests = []
    if (
        previous is None
        or fresh
        or missing_operations
        or data["replan_required"]
        or (
            not data["routes"]
            and previous
            and previous["content"].get("progress", {}).get("retryable")
            and budget["method_timeout_ms"]
            > previous["content"]["progress"].get("budget", 0)
        )
    ):
        requests.append(
            replace(
                root_request,
                contents={
                    **root_request.contents,
                    "focus_candidates": fresh,
                    "candidate_pool": candidate_pool,
                },
                search_context={
                    **root_request.search_context,
                    "candidates": [c["ref"] for c in fresh],
                    "candidate_pool": [c["ref"] for c in candidate_pool],
                },
            )
        )
    if data["routes"]:
        attempts = [
            json.loads(row[0]).get("problem_ref")
            for row in core.db.execute(
                """SELECT v.content_json FROM state_members m JOIN object_versions v
                ON v.id=m.object_id AND v.revision=m.object_revision
                WHERE m.state_id=? AND m.state_revision=? AND m.role='method_attempt' ORDER BY v.rowid""",
                (state.id, state.revision),
            )
        ]
        route_by_id = {route["ref"]["id"]: route for route in data["routes"]}
        attempted_task_ids = [
            route_by_id[problem["id"]]["content"].get("plan_task_id", "")
            for problem in attempts
            if problem and problem.get("id") in route_by_id
        ]
        ordered = fair_operation_order(data["routes"], attempted_task_ids)
        for route in ordered:
            contract = route["content"].get("operation_contract")
            if contract and contract["task_id"] not in selected_ids:
                continue
            branch = route["interpretation_id"]
            if branch not in active_interpretations:
                continue
            req = _method_request(core, Ref(**route["ref"]), budget["method_timeout_ms"], state)
            available = scoped_inputs(data, branch, req.contents["spec"]["target"], req.refs["spec"])
            if contract and missing_inputs(contract, available):
                continue
            bindings = {role: available[role] for role in contract["required_inputs"]} if contract else {}
            scoped = {
                **data,
                "candidates": [item for item in data["candidates"]
                               if item["content"].get("interpretation_id", "default") == branch],
                "routes": [item for item in data["routes"] if item["interpretation_id"] == branch],
                "products": [item for item in data["products"] if item["content"]["interpretation_id"] == branch],
                "targets": {branch: req.contents["spec"]["target"]},
            }
            p = (
                route["record"]["content"].get("progress", {})
                if route["record"]
                else {}
            )
            changed_conditions = route["content"][
                "route_kind"
            ] == "conditions" and p.get("candidate_keys") != [
                digest(c["ref"])
                for c in scoped["candidates"]
                if c["content"]["assessment"] == "conditional"
            ]
            if not changed_conditions and not retry_allowed(
                p, data["corpus_key"], budget["method_timeout_ms"]
            ):
                continue
            # Same immutable Core view is shared by all methods in this selection.
            prior = route["record"]
            requests.append(
                replace(
                    req,
                    root_problem_ref=root,
                    contents={**req.contents, "research": {**scoped, "previous": prior},
                              "planning_inputs": bindings},
                    search_context={
                        **root_request.search_context,
                        "previous": prior["ref"] if prior else None,
                        "bindings": input_refs(bindings),
                    },
                )
            )
    for req in requests:
        for method in methods:
            capability = method.describe()
            route_method = req.contents["spec"].get("route_method_id")
            route_version = req.contents["spec"].get("route_method_version")
            if (
                capability.family == FAMILY
                and (req.problem_ref != root or capability.method_id == "autonomous-research")
                and (route_method is None or capability.method_id == route_method)
                and (route_version is None or capability.version == route_version)
                and method.ready(req)
            ):
                key = _attempt_key(req, capability, budget)
                if (
                    core.db.execute(
                        "SELECT 1 FROM attempt_index WHERE input_key=?", (key,)
                    ).fetchone()
                    is None
                ):
                    return req, method, key
    return None


def run(core, request):
    from .research_tasks import current_summary as root_summary
    if not isinstance(request, dict) or not isinstance(request.get("budget", {}), dict):
        raise ResearchError("run request and budget must be objects")
    budget = {**DEFAULT_BUDGET, **request.get("budget", {})}
    if set(budget) - set(DEFAULT_BUDGET) or any(
        type(v) is not int or v < 1 for v in budget.values()
    ):
        raise ResearchError("invalid run budget")
    start = time.monotonic()
    _, state, members = core._study(request.get("study_ref"))
    steps, reason = [], "incomplete"
    for _ in range(budget["max_method_calls"]):
        summary = root_summary(core, state, members)
        if summary and summary["root_status"] == "answered":
            reason = "answered"
            break
        if summary is None and not core._open_problems(state, members):
            reason = "answered"
            break
        remaining = budget["total_timeout_ms"] - int((time.monotonic() - start) * 1000)
        if remaining <= 0:
            break
        result = core.advance(
            {
                "study_ref": request["study_ref"],
                "budget": {
                    "max_method_calls": 1,
                    "method_timeout_ms": min(remaining, budget["method_timeout_ms"]),
                },
            }
        )
        steps.append(result)
        _, state, members = core._study(request["study_ref"])
        if not result.get("attempt_refs"):
            summary = root_summary(core, state, members)
            reason = (
                summary["stop_reason"]
                if summary
                else result.get("reason", "incomplete")
            )
            break
    summary = root_summary(core, state, members)
    if summary and summary["root_status"] == "answered":
        reason = "answered"
    legacy_results = []
    if summary is None:
        progress = core._progress(state)
        for ref, kind in members.values():
            if kind != "problem" or "goal_ref" not in core._content(ref):
                continue
            status, contribution = progress.get(ref, ("open", None))
            if status == "answered" and contribution:
                reason = "answered"
                legacy_results.extend(
                    p["ref"]
                    for p in core.inspect({"ref": contribution.json()})["content"][
                        "participants"
                    ]
                    if p["role"] == "result"
                )
    return {
        "state_ref": state.json(),
        "root_status": summary["root_status"]
        if summary
        else ("answered" if reason == "answered" else "open"),
        "stop_reason": reason,
        "accepted_result_refs": summary["accepted_result_refs"]
        if summary
        else legacy_results,
        "open_obligation_refs": summary["open_obligation_refs"] if summary else [],
        "route_statuses": summary["routes"] if summary else [],
        "research": summary,
        "budget_used": {
            "method_calls": sum(bool(s.get("attempt_refs")) for s in steps),
            "elapsed_ms": int((time.monotonic() - start) * 1000),
        },
        "budget": budget,
        "steps": steps,
    }
