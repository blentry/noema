"""One problem-driven method step and its incorporation into shared state."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any

from .methods import MethodCapability, MethodOutcome, MethodRequest, ResearchMethod
from .state import Ref, ResearchCore, ResearchError, _record, _ref


def _attempt_key(
    request: MethodRequest, capability: MethodCapability, budget: dict[str, int]
) -> str:
    payload = {
        "problem_ref": request.problem_ref.json(),
        "family": request.family,
        "input_refs": {name: ref.json() for name, ref in sorted(request.refs.items())},
        "assumption_refs": [ref.json() for ref in request.assumption_refs],
        "condition_refs": [ref.json() for ref in request.condition_refs],
        "child_results": {name: [ref.json() for ref, _ in items]
                          for name, items in sorted(request.child_results.items())},
        "child_judgments": {name: [ref.json() for ref in items]
                            for name, items in sorted(request.child_judgments.items())},
        "method_id": capability.method_id,
        "method_version": capability.version,
        "budget": budget,
    }
    if request.continuation_ref is not None:
        payload["continuation_ref"] = request.continuation_ref.json()
    if request.family == "mmt_research_v1":
        if request.contents["spec"]["query"]["operation"] == "adopt":
            data = request.contents["adoption"]
            payload["adoption_corpus"] = data["corpus_key"]
            previous = data.get("previous")
            payload["adoption_progress"] = previous["record_ref"] if previous and not previous["progress"].get("exhausted") else None
        payload["condition_checks"] = request.contents["spec"].get("condition_checks", [])
        if request.contents.get("previous"):
            payload["native_candidate"] = request.contents["previous"]["ref"]
    if request.reassessment is not None:
        item = request.reassessment
        payload.pop("child_results")
        payload.pop("child_judgments")
        payload["reassessment"] = {
            "candidate_ref": item.candidate_ref.json(), "scope": item.scope,
            "original_judgment_ref": item.original_judgment_ref.json(),
            "original_contribution_ref": item.original_contribution_ref.json(),
            "claim_refs": [ref.json() for ref in item.claim_refs],
        }
    if request.family in {"autonomous_research_v1", "quantity_research_v1", "quantity_revision_v1",
                          "nonlinear_quantity_v1", "research_task_v1"}:
        payload["search_context"] = request.search_context
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _method_request(
    core: ResearchCore, problem: Ref, timeout_ms: int, state: Ref | None = None,
    *, include_reassessment: bool = True,
) -> MethodRequest | None:
    content = core._content(problem)
    if not isinstance(content, dict):
        return None
    continuation = core._continuation(state, problem) if state is not None else None
    continuation_conditions: tuple[Ref, ...] = ()
    if continuation is not None:
        details = core.inspect({"ref": continuation.json()})
        content = {"method_input": details["content"]["payload"]["method_input"]}
        continuation_conditions = tuple(_ref(value, "continuation condition")
                                        for value in details["conditions"])
    if "method_input" in content:
        binding = _record(content["method_input"], "method_input")
        family = binding["family"]
        refs = {name: _ref(value, name) for name, value in binding["refs"].items()}
        assumptions = tuple(_ref(value, "assumption_ref")
                            for value in binding.get("assumption_refs", []))
    elif "formal_input" in content:
        binding = _record(content["formal_input"], "formal_input")
        refs = {name: _ref(binding[name + "_ref"], name)
                for name in ("spec", "primitives", "interpretation")}
        assumptions = tuple(_ref(value, "assumption_ref")
                            for value in binding["assumption_refs"])
        family = core._content(refs["spec"]).get("family")
    else:
        return None
    ref_kinds = {name: core._kind(ref) for name, ref in refs.items()}
    inputs = {
        name: (core.inspect({"ref": ref.json()})["content"]
               if ref_kinds[name] in {"semantic_relation", "process_link"}
               else core._content(ref))
        for name, ref in refs.items()
    }
    conditions = [*assumptions, *continuation_conditions]
    children: dict[str, tuple[tuple[Ref, Any], ...]] = {}
    child_judgments: dict[str, tuple[Ref, ...]] = {}
    child_judgment_details: dict[str, tuple[dict[str, Any], ...]] = {}
    progress = core._progress(state) if state else {}
    for name, ref in refs.items():
        if ref_kinds[name] in {"semantic_relation", "process_link"}:
            details = core.inspect({"ref": ref.json()})
            conditions.extend(_ref(value, "relation condition")
                              for value in details["conditions"])
        if ref_kinds[name] == "problem" and ref in progress:
            status, contribution = progress[ref]
            if status != "answered" or contribution is None:
                continue
            relation = core.inspect({"ref": contribution.json()})
            conditions.extend(_ref(value, "child contribution condition")
                              for value in relation["conditions"])
            result_refs = tuple(_ref(item["ref"], "result")
                                for item in relation["content"]["participants"]
                                if item["role"] == "result")
            children[name] = tuple((item, core._content(item)) for item in result_refs)
            child_judgments[name] = tuple(
                _ref(item["ref"], "judgment")
                for item in relation["content"]["participants"]
                if item["role"] == "judgment"
            )
            details = tuple(core.inspect({"ref": item.json()})
                            for item in child_judgments[name])
            child_judgment_details[name] = details
            for judgment in details:
                payload = judgment["content"].get("payload", {})
                if isinstance(payload, dict):
                    conditions.extend(_ref(value, "child judgment condition")
                                      for value in payload.get("condition_refs", []))
    request = MethodRequest(
        problem, family, refs, inputs, assumptions,
        tuple(core._content(ref) for ref in assumptions),
        tuple(dict.fromkeys(conditions)), children, child_judgments, timeout_ms,
        child_judgment_details, ref_kinds, continuation,
        material_paths={
            name: core._material_path(ref)
            for name, ref in refs.items() if ref_kinds[name] == "material"
        },
    )
    if family == "mmt_research_v1" and state is not None:
        _, contribution = core._progress(state).get(problem, ("open", None))
        checks = getattr(core, "_native_condition_checks", [])
        if checks:
            if contribution is None:
                raise ResearchError("condition checks require an existing conditional candidate")
            relation = core.inspect({"ref": contribution.json()})["content"]
            if relation["payload"].get("effect") not in {"conditional_result", "inconclusive"}:
                raise ResearchError("condition checks require an open candidate")
            result_refs = [_ref(p["ref"], "candidate") for p in relation["participants"] if p["role"] == "result"]
            if len(result_refs) != 1:
                raise ResearchError("condition checks require one candidate")
            prior = result_refs[0]
            evidence_refs = core.inspect({"ref": contribution.json()})["evidence_refs"]
            records = [core._content(_ref(r, "evidence")) for r in evidence_refs]
            previous_record = next((r for r in records if r.get("role") == "StudyRecord"), None)
            if previous_record is None:
                raise ResearchError("candidate has no native research record")
            request = replace(request, contents={**request.contents,
                "previous": {"candidate": core._content(prior), "ref": prior.json(),
                             "supports": previous_record.get("condition_supports", {}),
                             "evidence_refs": evidence_refs},
                "spec": {**request.contents["spec"], "condition_checks": checks}})
        return request
    if family == "research_task_v1":
        return replace(request, contents={**request.contents, "task": content},
                       root_problem_ref=Ref(**content["root_problem_ref"]))
    if family in {"autonomous_research_v1", "quantity_research_v1", "quantity_revision_v1",
                  "nonlinear_quantity_v1"}:
        return request
    if include_reassessment and state is not None:
        from .reassessment_state import FAMILY, collect_reassessment

        reassessment = collect_reassessment(core, state, request)
        if reassessment is not None:
            request = replace(request, family=FAMILY, reassessment=reassessment)
    return request


class FirstApplicableStrategy:
    """Select the first open problem supported by the available method."""

    def select(
        self, core: ResearchCore, state: Ref,
        members: dict[str, tuple[Ref, str]], methods: tuple[ResearchMethod, ...],
        budget: dict[str, int],
    ) -> tuple[MethodRequest, ResearchMethod, str] | None:
        from .research_tasks import root_problem as revision_root, select as select_revision
        if revision_root(core, state, members) is not None:
            return select_revision(core, state, members, methods, budget)
        from .goal_graph import root_problem
        if root_problem(core, state, members) is not None:
            from .routes import select
            return select(core, state, members, methods, budget)
        for value in core._open_problems(state, members):
            request = _method_request(core, _ref(value, "problem_ref"),
                                      budget["method_timeout_ms"], state)
            if request is None:
                continue
            if request.family == "quantity_research_v1":
                from .quantity_context import prepare, eligible as quantity_eligible
                request = prepare(core, state, request)
                if not quantity_eligible(request):
                    continue
            if request.family == "mmt_research_v1" and request.contents["spec"]["query"]["operation"] == "adopt":
                from .knowledge_query import prepare_adoption
                request = replace(request, contents={**request.contents,
                    "adoption": prepare_adoption(core, state, request)})
            for method in methods:
                capability = method.describe()
                if request.family != capability.family or not method.ready(request):
                    continue
                from .reassessment_state import eligible

                if not eligible(request, capability):
                    continue
                key = _attempt_key(request, capability, budget)
                if core.db.execute(
                    "SELECT 1 FROM attempt_index WHERE input_key = ?", (key,)
                ).fetchone() is None:
                    return request, method, key
        return None

    def has_matching_input(
        self, core: ResearchCore, state: Ref,
        members: dict[str, tuple[Ref, str]], methods: tuple[ResearchMethod, ...],
        timeout_ms: int,
    ) -> bool:
        for value in core._open_problems(state, members):
            item = _method_request(core, _ref(value, "problem_ref"), timeout_ms, state)
            if item is not None and any(
                item.family == method.describe().family and method.ready(item)
                for method in methods
            ):
                return True
        return False


def advance(core: ResearchCore, request: dict[str, Any]) -> dict[str, Any]:
    request = _record(request, "request")
    checks = request.get("condition_checks", [])
    if not isinstance(checks, list) or any(not isinstance(x, str) for x in checks):
        raise ResearchError("condition_checks must be a list of MMT declaration URIs")
    core._native_condition_checks = checks
    budget = _record(request.get("budget"), "budget")
    for name in ("max_method_calls", "method_timeout_ms"):
        value = budget.get(name)
        if type(value) is not int or value < 1:
            raise ResearchError(f"budget.{name} must be a positive integer")
    study, state, members = core._study(request.get("study_ref"))
    result: dict[str, Any] = {
        "state_ref": state.json(),
        "problem_changes": [], "result_refs": [], "judgment_refs": [],
        "evidence_refs": [], "attempt_refs": [],
        "created_problem_refs": [], "continuation_refs": [],
        "open_problem_refs": core._open_problems(state, members),
    }
    methods = tuple(core.methods) if core.methods else ((core.method,) if core.method else ())
    if not methods:
        result["reason"] = "no_applicable_method"
        return result

    selection = core.strategy.select(core, state, members, methods, budget)
    if selection is None:
        result["reason"] = (
            "already_attempted" if core.strategy.has_matching_input(
                core, state, members, methods, budget["method_timeout_ms"]
            ) else "no_applicable_method"
        )
        if result["reason"] == "no_applicable_method":
            result["missing_inputs"] = [{"category": "internal_research_or_authoring",
                                        "operation": "goal_operationalization",
                                        "message": "No supported operational query is available for the saved goal and problem world."}]
        return result
    method_request, method, key = selection
    capability = method.describe()
    outcome = method.handle(method_request)
    if method_request.contents.get("spec", {}).get("route_operation"):
        from .plan_inputs import verify_proposals
        verify_proposals(method_request, outcome, method)
    return _incorporate(core, study, method_request, capability, outcome, key, budget)


def _incorporate(
    core: ResearchCore, study: Ref, request: MethodRequest,
    capability: MethodCapability, outcome: MethodOutcome, key: str,
    budget: dict[str, int],
) -> dict[str, Any]:
    if outcome.contribution not in {
        "answered", "conditional_result", "candidate_refuted", "inconclusive", "decomposed", "task_completed"
    }:
        raise ResearchError("method returned an unsupported problem contribution")
    if not isinstance(outcome.status, str) or not outcome.status:
        raise ResearchError("method outcome needs a status")
    if not isinstance(outcome.explanation, str) or not outcome.explanation:
        raise ResearchError("method outcome needs an explanation")
    by_name = {item.get("local_id"): item for item in outcome.declarations}
    if len(by_name) != len(outcome.declarations):
        raise ResearchError("method declarations need unique local ids")
    if {"method_attempt", "contribution"} & set(by_name):
        raise ResearchError("method outcome uses a reserved local id")
    continuation_names = [
        name for name, item in by_name.items()
        if item.get("relation_type") == "method_continuation"
    ]
    if outcome.contribution == "decomposed":
        if (not isinstance(outcome.continuation_name, str)
                or not outcome.continuation_name
                or continuation_names != [outcome.continuation_name]
                or by_name[outcome.continuation_name].get("kind") != "process_link"):
            raise ResearchError("decomposed outcome needs exactly one named continuation")
        if request.continuation_ref is not None:
            raise ResearchError("a problem cannot receive a second continuation")
    elif outcome.continuation_name is not None or continuation_names:
        raise ResearchError("a continuation requires a decomposed contribution")
    for names, expected in (
        (outcome.result_names, {"knowledge", "material"}),
        (outcome.evidence_names, {"evidence", "material"}),
        (outcome.judgment_names, {"judgment"}),
    ):
        for name in names:
            if name not in by_name or by_name[name].get("kind") not in expected:
                raise ResearchError(f"method outcome has an invalid reference: {name}")
    from .goal_graph import validate_result
    validate_result(core, request, outcome)
    from .research_tasks import validate_task_outcome
    validate_task_outcome(core, request, capability, outcome)
    from .revision_method import validate_outcome as validate_revision_outcome
    validate_revision_outcome(core, request, capability, outcome)
    from .quantity_context import validate_result as validate_quantity_result
    validate_quantity_result(core, request, capability, outcome)
    from .nonlinear_research import validate_outcome as validate_nonlinear_outcome
    validate_nonlinear_outcome(core, request, capability, outcome)
    from .reassessment_state import validate_outcome

    established = validate_outcome(core, request, capability, outcome)
    if outcome.contribution == "answered" and request.reassessment is None and (
        request.condition_refs
        or not (outcome.result_names or outcome.existing_result_refs) or not outcome.judgment_names
    ):
        raise ResearchError("answered contribution lacks results or has open conditions")
    if (outcome.contribution == "answered"
            and outcome.status in {"unknown", "no_solution", "refuted"}):
        raise ResearchError("unresolved or refuted method status cannot answer a problem")
    if (outcome.contribution == "candidate_refuted"
            and (not (outcome.result_names or outcome.existing_result_refs) or not outcome.judgment_names)):
        raise ResearchError("refutation needs a candidate and its judgment")
    if (outcome.contribution == "inconclusive" and not outcome.reason
            and not outcome.declarations):
        raise ResearchError("inconclusive attempt has nothing to preserve")

    from .plan_inputs import consumption_links, input_refs
    planning_links, bound_refs = consumption_links(request, outcome)
    extra_inputs: list[Ref] = list(bound_refs)
    extra_inputs.extend(outcome.imported_refs)
    if request.family == "mmt_research_v1" and request.contents.get("previous"):
        previous = request.contents["previous"]
        extra_inputs = [_ref(previous["ref"], "candidate"),
                        *[_ref(r, "previous evidence") for r in previous["evidence_refs"]]]
    reassessment_record: dict[str, Any] = {}
    if request.reassessment is not None:
        item = request.reassessment
        support_basis = [ref for _, ref in outcome.condition_supports if isinstance(ref, Ref)]
        for ref in tuple(support_basis):
            support_basis.extend(_ref(value, "support basis")
                                 for value in core.inspect({"ref": ref.json()})["evidence_refs"])
        if item.domain_evidence_ref is not None:
            support_basis.append(item.domain_evidence_ref)
        support_basis = list(dict.fromkeys(support_basis))
        extra_inputs = [item.candidate_ref, item.original_judgment_ref,
                        item.original_contribution_ref, *item.claim_refs, *support_basis]
        reassessment_record = {
            "scope": item.scope, "candidate_ref": item.candidate_ref.json(),
            "original_judgment_ref": item.original_judgment_ref.json(),
            "original_contribution_ref": item.original_contribution_ref.json(),
            "claim_refs": [ref.json() for ref in item.claim_refs],
            "requested_condition_refs": [ref.json() for ref in item.requested_conditions],
            "support_basis_refs": [ref.json() for ref in support_basis],
            "reassessment_retryable": outcome.reassessment_retryable,
        }

    declarations: list[dict[str, Any]] = [
        {"local_id": "method_attempt", "kind": "method_attempt", "content": {
            "method_id": capability.method_id, "method_version": capability.version,
            "problem_ref": request.problem_ref.json(), "input_key": key,
            "input_refs": [ref.json() for ref in dict.fromkeys([
                *request.refs.values(), *request.assumption_refs,
                *request.condition_refs,
                *(ref for items in request.child_results.values() for ref, _ in items),
                *(ref for items in request.child_judgments.values() for ref in items),
                *([request.continuation_ref] if request.continuation_ref else []),
                *extra_inputs,
            ])],
            "budget": budget, "status": outcome.status, "reason": outcome.reason,
            **({"planning_inputs": input_refs(request.contents["planning_inputs"]),
                "plan_task_id": request.contents["spec"]["route_operation"]["task_id"]}
               if request.contents.get("spec", {}).get("route_operation") else {}),
            **reassessment_record,
        }},
        *outcome.declarations,
        *planning_links,
    ]
    effect = outcome.contribution
    answered = effect in {"answered", "task_completed"}
    participants = [
        {"role": "problem", "ref": request.problem_ref.json()},
        {"role": "attempt", "ref": {"local_id": "method_attempt"}},
    ]
    participants.extend({"role": "result", "ref": {"local_id": name}}
                        for name in outcome.result_names)
    participants.extend({"role": "result", "ref": ref.json()}
                        for ref in outcome.existing_result_refs)
    participants.extend({"role": "judgment", "ref": {"local_id": name}}
                        for name in outcome.judgment_names)
    support_refs = [({"local_id": ref} if isinstance(ref, str) else ref.json())
                    for _, ref in outcome.condition_supports]
    participants.extend({"role": "condition_support", "ref": ref} for ref in support_refs)
    contribution_content = {"effect": effect}
    if request.reassessment is not None:
        contribution_content.update({
            "reassessment": True, "candidate_ref": request.reassessment.candidate_ref.json(),
            "established_condition_refs": [ref.json() for ref in established],
            "unresolved_condition_refs": [ref.json() for ref in request.condition_refs if ref not in established],
        })
    declarations.append({
        "local_id": "contribution", "kind": "process_link",
        "relation_type": "method_contribution",
        "explanation": outcome.explanation,
        "participants": participants,
        "condition_refs": [ref.json() for ref in request.condition_refs],
        "basis_refs": [{"local_id": name} for name in outcome.evidence_names] + support_refs,
        "content": contribution_content,
    })
    published = core._publish(
        {"study_ref": study.json(), "declarations": declarations,
         "initial_refs": [ref.json() for ref in dict.fromkeys([*outcome.imported_refs, *bound_refs])]},
        origin=f"method:{capability.method_id}@{capability.version}",
        attempt_key=key,
        problem_effect=(request.problem_ref, "answered" if answered else "open",
                        "contribution"),
        continuation_name=outcome.continuation_name,
        expected_continuation=request.continuation_ref,
        required_conditions=request.condition_refs,
        expected_reassessment=request.reassessment,
    )
    refs = published["local_refs"]
    state = Ref(published["state_ref"]["id"], published["state_ref"]["revision"])
    native_record = next((x["content"] for x in outcome.declarations
                          if x.get("content", {}).get("role") == "StudyRecord"), None)
    return {
        "state_ref": published["state_ref"],
        "problem_changes": [{"problem_ref": request.problem_ref.json(),
                             "effect": effect,
                             "contribution_ref": refs["contribution"]}],
        "result_refs": ([refs[name] for name in outcome.result_names]
                        + [ref.json() for ref in outcome.existing_result_refs]),
        "judgment_refs": [refs[name] for name in outcome.judgment_names],
        "evidence_refs": [refs[name] for name in outcome.evidence_names],
        "attempt_refs": [refs["method_attempt"]],
        "created_problem_refs": [refs[name] for name, item in by_name.items()
                                 if item.get("kind") == "problem" and "revises" not in item],
        "continuation_refs": ([refs[outcome.continuation_name]]
                              if outcome.continuation_name is not None else []),
        "open_problem_refs": core._open_problems(state, core._members(state)),
        **(
            {"method_outcome": native_record["outcome"]}
            if native_record and "outcome" in native_record
            else {}
        ),
    }
