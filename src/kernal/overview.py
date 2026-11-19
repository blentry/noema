"""Read a research summary from one immutable state view."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .methods import MethodRequest
from .orchestration import _method_request
from .state import Ref, ResearchCore, _ref


def _json_refs(values: Any) -> list[dict[str, Any]]:
    return [value.json() if isinstance(value, Ref) else deepcopy(value) for value in values]


def _condition_overview(
    core: ResearchCore, request: MethodRequest | None, conditions: list[Ref], status: str,
) -> dict[str, Any]:
    """Display the state collector's scoped decisions without reevaluating them."""
    declared = list(dict.fromkeys(conditions))
    data = request.reassessment if request is not None else None
    supports = data.supports if data is not None else {}
    established = [condition for condition in declared if condition in supports]
    evaluations: list[dict[str, Any]] = []
    for condition in declared:
        recorded = data.condition_evaluations.get(condition, {}) if data is not None else {}
        judgments = _json_refs(recorded.get("judgment_refs", []))
        evidence = _json_refs(recorded.get("evidence_refs", []))
        support = supports.get(condition)
        if support is not None:
            if support.json() not in judgments:
                judgments.append(support.json())
        # The collector already validated scope and method origin. Read only
        # each admitted judgment's own basis, never its global backlinks.
        for judgment in judgments:
            for basis in core.inspect({"ref": judgment})["evidence_refs"]:
                if basis not in evidence:
                    evidence.append(basis)
        evaluations.append({
            "condition_ref": condition.json(),
            "scope": deepcopy(data.scope) if data is not None else None,
            "status": "established_in_root_domain" if support is not None else "unresolved",
            "evaluation_status": recorded.get(
                "status", "recorded_support" if support is not None else "not_evaluated",
            ),
            "judgment_refs": judgments,
            "evidence_refs": evidence,
            "reason": recorded.get("reason"),
        })

    latest = None
    if data is not None and data.previous_attempts:
        attempt = data.previous_attempts[-1]
        attempt_ref = attempt["ref"]
        latest = {
            "attempt_ref": attempt_ref.json() if isinstance(attempt_ref, Ref) else deepcopy(attempt_ref),
            "status": attempt.get("status"),
            "reason": attempt.get("reason"),
            "claim_refs": _json_refs(attempt.get("claim_refs", [])),
            "requested_condition_refs": _json_refs(attempt.get("requested_condition_refs", [])),
        }
    return {
        "condition_refs": [condition.json() for condition in declared],
        "established_condition_refs": [condition.json() for condition in established],
        "unresolved_condition_refs": [condition.json() for condition in declared
                                      if condition not in supports],
        "condition_evaluations": evaluations,
        "candidate_ref": data.candidate_ref.json() if data is not None else None,
        "original_judgment_ref": data.original_judgment_ref.json() if data is not None else None,
        "original_contribution_ref": data.original_contribution_ref.json() if data is not None else None,
        "reassessment_scope": deepcopy(data.scope) if data is not None else None,
        "domain_evidence_ref": (data.domain_evidence_ref.json()
                                if data is not None and data.domain_evidence_ref is not None else None),
        "claim_refs": _json_refs(data.claim_refs) if data is not None else [],
        "pending_claim_refs": (_json_refs(data.pending_claim_refs)
                               if data is not None and status == "open" else []),
        "requested_condition_refs": _json_refs(data.requested_conditions) if data is not None else [],
        "latest_reassessment": latest,
    }


def research_overview(
    core: ResearchCore, state: Ref, members: dict[str, tuple[Ref, str]],
) -> dict[str, Any]:
    """Summarize recorded progress without selecting or running a method.

    Only the supplied view chooses problems, continuations, and contributions.
    Their explicit immutable references may point outside that view; global
    relation and judgment backlinks are never used to infer progress.
    """
    progress = core._progress(state)
    problem_refs = [ref for ref, role in members.values() if role == "problem"]
    visible_problems = set(problem_refs)
    roots: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []

    for problem in problem_refs:
        status, contribution = progress.get(problem, ("open", None))
        content = core._content(problem)
        if isinstance(content, dict) and "goal_ref" in content and status != "superseded":
            roots.append(problem.json())

        request = _method_request(core, problem, 1, state)
        children = list(dict.fromkeys(
            ref for name, ref in request.refs.items()
            if request.ref_kinds[name] == "problem" and ref != problem
        )) if request is not None else []
        conditions = list(request.condition_refs) if request is not None else []
        continuation = request.continuation_ref if request is not None else None
        waiting = [
            ref for ref in children
            if ref in visible_problems and progress.get(ref, ("open", None))[0] == "open"
        ] if status == "open" else []
        unavailable = [
            ref for ref in children
            if ref not in visible_problems
            or progress.get(ref, ("open", None))[0] == "superseded"
        ] if status == "open" else []
        entry: dict[str, Any] = {
            "problem_ref": problem.json(),
            "status": status,
            "continuation_ref": continuation.json() if continuation is not None else None,
            "child_problem_refs": [ref.json() for ref in children],
            "waiting_on_problem_refs": [ref.json() for ref in waiting],
            "unavailable_problem_refs": [ref.json() for ref in unavailable],
            "condition_refs": [],
            "latest_contribution_ref": contribution.json() if contribution is not None else None,
            "latest_effect": None,
            "latest_attempt_ref": None,
            "latest_status": None,
            "latest_reason": None,
            "result_refs": [],
            "judgment_refs": [],
            "evidence_refs": [],
        }
        if contribution is not None and members.get(contribution.id) == (
            contribution, "process_link"
        ):
            details = core.inspect({"ref": contribution.json()})
            relation = details["content"]
            if relation["relation_type"] == "method_contribution":
                conditions.extend(_ref(value, "contribution condition")
                                  for value in details["conditions"])
                entry["latest_effect"] = relation["payload"].get("effect")
                entry["result_refs"] = [item["ref"] for item in relation["participants"]
                                        if item["role"] == "result"]
                entry["judgment_refs"] = [item["ref"] for item in relation["participants"]
                                          if item["role"] == "judgment"]
                entry["evidence_refs"] = details["evidence_refs"]
                attempts = [
                    _ref(item["ref"], "contribution attempt")
                    for item in relation["participants"] if item["role"] == "attempt"
                ]
                if len(attempts) == 1:
                    attempt = attempts[0]
                    if members.get(attempt.id) == (attempt, "method_attempt"):
                        recorded = core._content(attempt)
                        if recorded.get("problem_ref") == problem.json():
                            entry["latest_attempt_ref"] = attempt.json()
                            entry["latest_status"] = recorded.get("status")
                            entry["latest_reason"] = recorded.get("reason")
        entry.update(_condition_overview(core, request, conditions, status))
        if request is not None and request.family == "mmt_research_v1":
            spec = request.contents["spec"]
            entry["goal_obligations"] = deepcopy(spec["obligations"])
            entry["unresolved_conditions"] = deepcopy(spec["query"].get("conditions", []))
            for ref in entry["evidence_refs"]:
                record = core._content(_ref(ref, "evidence"))
                if record.get("role") == "StudyRecord":
                    entry["goal_obligations"] = record["outcome"]["obligations"]
                    entry["unresolved_conditions"] = record["outcome"]["open_conditions"]
                    entry["method_result"] = record["outcome"]["method_result"]
                    if "search" in record:
                        entry["adoption_search"] = deepcopy(record["search"])
                        entry["adoption_diagnostics"] = deepcopy(record.get("diagnostics", []))
            if spec["query"]["operation"] == "adopt":
                entry["adoptions"] = []
                for relation_ref, role in members.values():
                    if role != "semantic_relation":
                        continue
                    detail = core.inspect({"ref": relation_ref.json()})
                    relation = detail["content"]
                    if relation["relation_type"] == "checked_function_adoption" and any(
                        p["role"] == "problem" and p["ref"] == problem.json() for p in relation["participants"]
                    ):
                        entry["adoptions"].append({"relation_ref": relation_ref.json(),
                            "participants": relation["participants"], "bindings": relation["payload"]["bindings"],
                            "open_conditions": relation["payload"]["open_conditions"],
                            "evidence_refs": detail["evidence_refs"]})
        problems.append(entry)

    from .goal_graph import root_summary
    autonomous = root_summary(core, state, members)
    from .quantity_context import overview as quantity_overview
    quantities = quantity_overview(core, state, members)
    from .research_tasks import root_summary as revision_summary
    revision = revision_summary(core, state, members)
    return {"root_problem_refs": roots, "problems": problems, **({"autonomous": autonomous} if autonomous else {}),
            **({"quantities": quantities} if quantities else {}),
            **({"model_revision": revision} if revision else {})}
