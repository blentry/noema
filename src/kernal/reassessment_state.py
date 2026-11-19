"""Scoped condition-check requests, frozen candidates, and recognized local support."""

from __future__ import annotations

from typing import Any, TYPE_CHECKING
import uuid

from .methods import ReassessmentInput
from .state import Ref, ResearchError, _items, _record, _ref

if TYPE_CHECKING:
    from .methods import MethodCapability, MethodOutcome, MethodRequest
    from .state import ResearchCore


FAMILY = "int_condition_reassessment_v1"
METHOD_ID = "cvc5-condition-reassessment"
METHOD_VERSION = "1.4.2+adapter1"
METHOD_ORIGIN = f"method:{METHOD_ID}@{METHOD_VERSION}"
CLAIM_TYPE = "condition_check_request"


def _origin(core: ResearchCore, ref: Ref) -> str:
    row = core.db.execute(
        "SELECT origin FROM object_versions WHERE id = ? AND revision = ?",
        (ref.id, ref.revision),
    ).fetchone()
    if row is None:
        raise ResearchError("unknown reassessment reference")
    return row[0]


def _scope(core: ResearchCore, request: MethodRequest) -> dict[str, Any]:
    context = core.db.execute(
        "SELECT context_id, context_revision FROM problem_contexts WHERE id = ? AND revision = ?",
        (request.problem_ref.id, request.problem_ref.revision),
    ).fetchone()
    return {
        "problem_ref": request.problem_ref.json(), "spec_ref": request.refs["spec"].json(),
        "interpretation_ref": request.refs["interpretation"].json(),
        "context_ref": Ref(context[0], context[1]).json(),
    }


def claim_records(core: ResearchCore, state: Ref, problem: Ref) -> list[tuple[Ref, dict[str, Any], Ref]]:
    records = []
    members = core._members(state)
    if members.get(problem.id) != (problem, "problem"):
        return records
    for ref, kind in members.values():
        if kind != "process_link" or _origin(core, ref) != "caller":
            continue
        details = core.inspect({"ref": ref.json()})["content"]
        if details["relation_type"] != CLAIM_TYPE:
            continue
        participants = details["participants"]
        if [item["ref"] for item in participants if item["role"] == "problem"] != [problem.json()]:
            continue
        conditions = [item["ref"] for item in participants if item["role"] == "condition"]
        if len(conditions) != 1:
            raise ResearchError("condition request must identify one exact condition")
        records.append((ref, details["payload"], _ref(conditions[0], "condition_ref")))
    return records


def _candidate(core: ResearchCore, state: Ref, request: MethodRequest) -> dict[str, Any]:
    members = core._members(state)
    _, contribution = core._progress(state).get(request.problem_ref, ("open", None))
    if contribution is None or members.get(contribution.id) != (contribution, "process_link"):
        raise ResearchError("condition checking requires an existing conditional root candidate")
    detail = core.inspect({"ref": contribution.json()})["content"]
    if (detail["relation_type"] != "method_contribution"
            or detail["payload"].get("effect") != "conditional_result"
            or [item["ref"] for item in detail["participants"] if item["role"] == "problem"]
            != [request.problem_ref.json()]):
        raise ResearchError("condition checking requires the root's current conditional result")
    candidates = [_ref(item["ref"], "candidate_ref") for item in detail["participants"]
                  if item["role"] == "result"]
    if len(candidates) != 1:
        raise ResearchError("condition checking requires one unambiguous root candidate")
    candidate = candidates[0]
    value = core._content(candidate)
    if (members.get(candidate.id) != (candidate, "knowledge")
            or not _origin(core, candidate).startswith("method:")
            or not isinstance(value, dict) or value.get("language") != "python_int_expr_v1"
            or not isinstance(value.get("source"), str)):
        raise ResearchError("root candidate must be an existing method-produced integer function")
    scope = _scope(core, request)
    judgments = []
    for item in detail["participants"]:
        if item["role"] != "judgment":
            continue
        ref = _ref(item["ref"], "original_judgment_ref")
        judgment = core.inspect({"ref": ref.json()})
        payload = judgment["content"].get("payload", {})
        if (members.get(ref.id) == (ref, "judgment")
                and _origin(core, ref).startswith("method:")
                and judgment.get("target_ref") == candidate.json()
                and judgment.get("context_ref") == scope["context_ref"]
                and judgment["content"].get("assessment") == "supports_within_formal_encoding"
                and payload.get("spec_ref") == scope["spec_ref"]
                and payload.get("interpretation_ref") == scope["interpretation_ref"]
                and judgment["evidence_refs"]):
            judgments.append(ref)
    if len(judgments) != 1:
        raise ResearchError("root candidate needs one exact original supporting judgment")
    return {"scope": scope, "candidate_ref": candidate.json(),
            "original_judgment_ref": judgments[0].json(),
            "original_contribution_ref": contribution.json()}


def prepare_claims(
    core: ResearchCore, state: Ref, claims: list[Any],
) -> tuple[list[dict[str, Any]], list[Ref | str]]:
    """Validate caller declarations and freeze the first eligible candidate per root."""
    from .orchestration import _method_request

    members = core._members(state)
    progress = core._progress(state)
    pending: list[dict[str, Any]] = []
    returned: list[Ref | str] = []
    roots: dict[Ref, tuple[dict[str, Any], dict[Ref, Ref | str], MethodRequest]] = {}
    for value in claims:
        item = _record(value, "condition_claim")
        if set(item) != {"problem_ref", "condition_ref"}:
            raise ResearchError("condition_claim accepts only problem_ref and condition_ref")
        for name in ("problem_ref", "condition_ref"):
            if set(_record(item[name], name)) != {"id", "revision"}:
                raise ResearchError("condition claims require formal immutable references")
        problem, condition = _ref(item["problem_ref"], "problem_ref"), _ref(item["condition_ref"], "condition_ref")
        if (members.get(problem.id) != (problem, "problem")
                or progress.get(problem, ("open", None))[0] != "open"):
            raise ResearchError("condition claims require an exact open root in the current study")
        problem_content = core._content(problem)
        if (not isinstance(problem_content, dict) or "goal_ref" not in problem_content
                or problem_content["goal_ref"] != core._member(members, "goal").json()):
            raise ResearchError("condition claims apply only to this study's root problem")
        if problem not in roots:
            base = _method_request(core, problem, 1, state, include_reassessment=False)
            if base is None:
                raise ResearchError("root has no supported scientific binding")
            existing = claim_records(core, state, problem)
            frozen = existing[0][1] if existing else _candidate(core, state, base)
            if frozen["scope"] != _scope(core, base):
                raise ResearchError("condition request scope differs from the original root")
            for _, record, _ in existing:
                if any(record.get(key) != frozen.get(key) for key in
                       ("scope", "candidate_ref", "original_judgment_ref", "original_contribution_ref")):
                    raise ResearchError("condition requests disagree about the frozen root candidate")
            roots[problem] = frozen, {cond: ref for ref, _, cond in existing}, base
        frozen, known, base = roots[problem]
        if condition not in base.condition_refs:
            raise ResearchError("condition claim must identify an original declared root condition")
        if condition not in known:
            name = "condition_claim_" + uuid.uuid4().hex
            known[condition] = name
            pending.append({
                "local_id": name, "kind": "process_link", "relation_type": CLAIM_TYPE,
                "explanation": "The caller requests local verification of this original root condition.",
                "context_ref": frozen["scope"]["context_ref"],
                "participants": [{"role": "problem", "ref": problem.json()},
                                 {"role": "condition", "ref": condition.json()},
                                 {"role": "candidate", "ref": frozen["candidate_ref"]}],
                "basis_refs": [frozen["original_judgment_ref"], frozen["original_contribution_ref"]],
                "content": {"role": CLAIM_TYPE, **frozen},
            })
        if known[condition] not in returned:
            returned.append(known[condition])
    return pending, returned


def _domain(content: Any, scope: dict[str, Any], spec: dict[str, Any]) -> bool:
    return (isinstance(content, dict) and content.get("role") == "root_domain_query"
            and content.get("scope") == scope and content.get("result") == "sat"
            and content.get("precondition") == spec["precondition"]
            and content.get("parameters") == spec["parameters"])


def _condition_query(content: Any, scope: dict[str, Any], condition: Ref,
                     expression: Any, spec: dict[str, Any], result: str) -> bool:
    return (isinstance(content, dict) and content.get("role") == "condition_query"
            and content.get("scope") == scope and content.get("condition_ref") == condition.json()
            and content.get("result") == result and content.get("condition") == expression
            and content.get("precondition") == spec["precondition"])


def _formal_condition(content: Any, spec: dict[str, Any]) -> bool:
    from .int_function import _expression_type

    try:
        return (isinstance(content, dict) and content.get("family") == "int_boolean_v1"
                and _expression_type(content.get("expression"), set(spec["parameters"])) == "bool")
    except ResearchError:
        return False


def collect_reassessment(core: ResearchCore, state: Ref, request: MethodRequest) -> ReassessmentInput | None:
    records = claim_records(core, state, request.problem_ref)
    if not records:
        return None
    members = core._members(state)
    frozen = records[0][1]
    scope = _scope(core, request)
    if frozen.get("scope") != scope:
        raise ResearchError("stored condition request does not match the root scope")
    for _, record, condition in records:
        if (condition not in request.condition_refs or any(record.get(key) != frozen.get(key) for key in
                ("scope", "candidate_ref", "original_judgment_ref", "original_contribution_ref"))):
            raise ResearchError("stored condition requests have inconsistent frozen inputs")
    candidate = _ref(frozen["candidate_ref"], "candidate_ref")
    conditions = {ref: core._content(ref) for ref in request.condition_refs}
    spec = request.contents["spec"]
    owned: dict[Ref, tuple[str, dict[str, Any]]] = {}
    for ref, kind in members.values():
        if kind in {"evidence", "judgment", "method_attempt"} and _origin(core, ref) == METHOD_ORIGIN:
            value = core._content(ref)
            if isinstance(value, dict):
                owned[ref] = kind, value
    domain = next((ref for ref, (kind, value) in owned.items()
                   if kind == "evidence" and _domain(value, scope, spec)), None)
    supports: dict[Ref, Ref] = {}
    evaluations: dict[Ref, dict[str, Any]] = {}
    queries: dict[Ref, Ref] = {}
    for ref, (kind, content) in owned.items():
        if kind != "evidence" or content.get("role") != "condition_query" or content.get("scope") != scope:
            continue
        try:
            condition = _ref(content.get("condition_ref"), "condition_ref")
        except ResearchError:
            continue
        if condition not in conditions or content.get("result") not in {
            "sat", "unsat", "unknown", "unsupported", "not_run"
        }:
            continue
        if content["result"] in {"sat", "unsat"} and (
            not _formal_condition(conditions[condition], spec)
            or content.get("precondition") != spec["precondition"]
            or content.get("condition") != conditions[condition]["expression"]
        ):
            continue
        queries[ref] = condition
        evaluations[condition] = {
            "condition_ref": condition.json(), "status": content.get("result"),
            "judgment_refs": [], "evidence_refs": [ref.json()], "reason": content.get("reason"),
        }
    for ref, (kind, content) in owned.items():
        if kind != "judgment" or content.get("role") != "condition_assessment" or content.get("scope") != scope:
            continue
        judgment = core.inspect({"ref": ref.json()})
        condition = _ref(judgment["target_ref"], "condition_ref")
        if (condition not in conditions or judgment["context_ref"] != scope["context_ref"]
                or content.get("condition_refs") != []):
            continue
        basis = [_ref(value, "basis_ref") for value in judgment["evidence_refs"]]
        has_domain = any(item in owned and owned[item][0] == "evidence"
                         and _domain(owned[item][1], scope, spec) for item in basis)
        query_refs = [item for item in basis if queries.get(item) == condition]
        for item in query_refs:
            if evaluations[condition]["evidence_refs"] == [item.json()]:
                evaluations[condition]["judgment_refs"].append(ref.json())
                if judgment["content"]["assessment"] == "condition_not_valid_on_root_domain":
                    evaluations[condition]["reason"] = "condition_not_valid_on_root_domain"
        if (judgment["content"]["assessment"] == "supports_condition_on_root_domain" and has_domain
                and _formal_condition(conditions[condition], spec)
                and any(_condition_query(owned[item][1], scope, condition,
                                         conditions[condition]["expression"], spec, "unsat") for item in query_refs)):
            supports.setdefault(condition, ref)
    attempts = []
    for ref, (kind, content) in owned.items():
        if (kind == "method_attempt" and content.get("scope") == scope
                and content.get("candidate_ref") == candidate.json()):
            attempts.append({**content, "ref": ref.json()})
    processed = {_ref(value, "claim_ref") for attempt in attempts for value in attempt.get("claim_refs", [])}
    claim_refs = tuple(ref for ref, _, _ in records)
    return ReassessmentInput(
        candidate, core._content(candidate), _ref(frozen["original_judgment_ref"], "original_judgment_ref"),
        _ref(frozen["original_contribution_ref"], "original_contribution_ref"), scope,
        claim_refs, tuple(dict.fromkeys(condition for _, _, condition in records)), conditions,
        supports, domain, tuple(attempts), evaluations,
        tuple(ref for ref in claim_refs if ref not in processed),
    )


def eligible(request: MethodRequest, capability: MethodCapability) -> bool:
    reassessment = request.reassessment
    if reassessment is None:
        return True
    claims = [ref.json() for ref in reassessment.claim_refs]
    previous = [item for item in reassessment.previous_attempts
                if item.get("claim_refs") == claims and item.get("method_id") == capability.method_id
                and item.get("method_version") == capability.version]
    if not previous:
        return True
    if any(not item.get("reassessment_retryable", False) for item in previous):
        return False
    return request.timeout_ms > max(item["budget"]["method_timeout_ms"] for item in previous)


def assert_current_request(core: ResearchCore, state: Ref, problem: Ref,
                           expected: ReassessmentInput | None) -> None:
    from .orchestration import _method_request

    base = _method_request(core, problem, 1, state, include_reassessment=False)
    current = collect_reassessment(core, state, base) if base is not None else None
    if current is None and expected is None:
        return
    if (current is None or expected is None or current.claim_refs != expected.claim_refs
            or current.candidate_ref != expected.candidate_ref or current.scope != expected.scope
            or [item["ref"] for item in current.previous_attempts]
            != [item["ref"] for item in expected.previous_attempts]):
        raise ResearchError("condition reassessment inputs changed before publication")


def validate_outcome(
    core: ResearchCore, request: MethodRequest, capability: MethodCapability, outcome: MethodOutcome,
) -> tuple[Ref, ...]:
    """Check scoped evidence wiring; scientific checks remain the local method's job."""
    reassessment = request.reassessment
    if request.family == "mmt_research_v1":
        from copy import deepcopy
        supplied = deepcopy(request.contents["spec"])
        supplied.pop("condition_checks", None)
        if supplied != core._content(request.refs["spec"]):
            raise ResearchError("native method input differs from its immutable reference")
        expected_method = "mmt-adoption" if supplied["query"]["operation"] == "adopt" else "mmt-research"
        if capability.method_id != expected_method:
            raise ResearchError("native outcomes must come from the native research method")
        if expected_method == "mmt-adoption":
            allowed = {Ref(**p["source_ref"]) for p in request.contents["adoption"]["providers"] if p.get("source_ref")}
            allowed.update(Ref(**r) for r in request.contents["adoption"].get("existing_candidates", {}).values())
            if not set(outcome.existing_result_refs) <= allowed:
                raise ResearchError("adoption cannot return an unrelated existing result")
            return ()
    if request.family == "mmt_research_v1" and request.contents.get("previous"):
        previous = request.contents["previous"]
        candidate = _ref(previous["ref"], "candidate")
        if capability.method_id != "mmt-research" or outcome.existing_result_refs != (candidate,):
            raise ResearchError("native reassessment must retain its exact candidate")
        if core._content(candidate) != previous["candidate"]:
            raise ResearchError("native reassessment candidate changed")
        if outcome.result_names:
            raise ResearchError("native reassessment must not publish a replacement candidate")
        records = [core._content(_ref(value, "previous evidence")) for value in previous["evidence_refs"]]
        record = next((r for r in records if r.get("role") == "StudyRecord"), None)
        if record is None or record.get("condition_supports", {}) != previous["supports"]:
            raise ResearchError("native reassessment support differs from its saved evidence")
        return ()
    if reassessment is None:
        if outcome.existing_result_refs or outcome.condition_supports or outcome.reassessment_retryable:
            raise ResearchError("existing reassessment results require a frozen root request")
        return ()
    if (capability.method_id, capability.version) != (METHOD_ID, METHOD_VERSION):
        raise ResearchError("condition reassessment requires the recognized local method")
    if type(outcome.reassessment_retryable) is not bool:
        raise ResearchError("reassessment_retryable must be boolean")
    if outcome.result_names or outcome.existing_result_refs not in ((), (reassessment.candidate_ref,)):
        raise ResearchError("reassessment must preserve its one frozen candidate reference")
    by_name = {item.get("local_id"): item for item in outcome.declarations}
    scope = reassessment.scope
    spec = core._content(_ref(scope["spec_ref"], "scope.spec_ref"))
    candidate = core._content(reassessment.candidate_ref)
    conditions = {ref: core._content(ref) for ref in request.condition_refs}
    if request.contents.get("spec") != spec:
        raise ResearchError("reassessment specification differs from its immutable reference")
    if reassessment.candidate != candidate:
        raise ResearchError("reassessment candidate differs from its immutable reference")
    if reassessment.conditions != conditions:
        raise ResearchError("reassessment conditions differ from their immutable references")

    def token(value: Any) -> Ref | str:
        item = _record(value, "basis reference")
        if "local_id" in item:
            name = item["local_id"]
            if not isinstance(name, str) or name not in by_name:
                raise ResearchError("reassessment basis has an unknown local reference")
            return name
        return _ref(item, "basis reference")

    def load(reference: Ref | str) -> tuple[str, dict[str, Any], dict[str, Any]]:
        if isinstance(reference, str):
            if reference not in by_name:
                raise ResearchError("unknown reassessment judgment name")
            item = by_name[reference]
            content = _record(item.get("content", {}), "reassessment content")
            return item["kind"], content, {
                "target_ref": item.get("target_ref"), "assessment": item.get("assessment"),
                "context_ref": item.get("context_ref", scope["context_ref"]),
                "basis": [token(value) for value in item.get("basis_refs", [])],
            }
        if not isinstance(reference, Ref) or _origin(core, reference) != METHOD_ORIGIN:
            raise ResearchError("reassessment support is not owned by the recognized local method")
        detail = core.inspect({"ref": reference.json()})
        content = _record(core._content(reference), "reassessment content")
        return detail["kind"], content, {
            "target_ref": detail.get("target_ref"),
            "assessment": detail.get("content", {}).get("assessment"),
            "context_ref": detail.get("context_ref"),
            "basis": [_ref(value, "basis reference") for value in detail["evidence_refs"]],
        }

    def has_domain(basis: list[Ref | str]) -> bool:
        for reference in basis:
            if isinstance(reference, Ref) and reference == reassessment.original_judgment_ref:
                continue
            kind, content, _ = load(reference)
            if kind == "evidence" and _domain(content, scope, spec):
                return True
        return False

    supported: dict[Ref, Ref | str] = {}
    for condition, reference in outcome.condition_supports:
        if condition not in reassessment.requested_conditions or condition in supported:
            raise ResearchError("condition support must uniquely identify a requested original condition")
        if isinstance(reference, Ref) and reassessment.supports.get(condition) != reference:
            raise ResearchError("cached support was not part of the scoped reassessment input")
        if isinstance(reference, str) and reference not in outcome.judgment_names:
            raise ResearchError("new condition support must be returned as a judgment")
        if not _formal_condition(conditions[condition], spec):
            raise ResearchError("positive support requires a supported integer condition")
        kind, content, detail = load(reference)
        if (kind != "judgment" or content.get("role") != "condition_assessment"
                or content.get("scope") != scope or content.get("condition_refs") != []
                or detail["target_ref"] != condition.json() or detail["context_ref"] != scope["context_ref"]
                or detail["assessment"] != "supports_condition_on_root_domain" or not has_domain(detail["basis"])):
            raise ResearchError("condition support lacks exact scope or a nonempty root domain")
        expression = conditions[condition]["expression"]
        if not any(kind == "evidence" and _condition_query(value, scope, condition, expression, spec, "unsat")
                   for kind, value, _ in (load(item) for item in detail["basis"])):
            raise ResearchError("condition support lacks its exact successful condition query")
        supported[condition] = reference

    if outcome.contribution in {"answered", "candidate_refuted"}:
        if set(supported) != set(request.condition_refs):
            raise ResearchError("root reassessment requires support for every declared condition")
        if outcome.existing_result_refs != (reassessment.candidate_ref,):
            raise ResearchError("root reassessment must return the frozen candidate")
        expected_assessment = "supports_within_formal_encoding" if outcome.contribution == "answered" else "refutes_candidate"
        expected_result = "unsat" if outcome.contribution == "answered" else "sat"
        checked = False
        for name in outcome.judgment_names:
            kind, content, detail = load(name)
            if (kind != "judgment" or content.get("role") != "candidate_reassessment"
                    or content.get("scope") != scope or detail["target_ref"] != reassessment.candidate_ref.json()
                    or detail["context_ref"] != scope["context_ref"] or detail["assessment"] != expected_assessment
                    or content.get("spec_ref") != scope["spec_ref"]
                    or content.get("interpretation_ref") != scope["interpretation_ref"]
                    or content.get("original_judgment_ref") != reassessment.original_judgment_ref.json()
                    or content.get("condition_refs") != [] or content.get("adopted_assumption_refs") != []
                    or {_ref(value, "declared condition") for value in content.get("declared_condition_refs", [])}
                    != set(request.condition_refs)):
                continue
            basis = detail["basis"]
            if (reassessment.original_judgment_ref not in basis
                    or not set(supported.values()) <= set(basis) or not has_domain(basis)):
                continue
            for reference in basis:
                if isinstance(reference, Ref) and reference == reassessment.original_judgment_ref:
                    continue
                evidence_kind, evidence, _ = load(reference)
                query = evidence.get("query", {})
                if (evidence_kind == "evidence" and evidence.get("role") == "root_reassessment_query"
                        and evidence.get("scope") == scope
                        and evidence.get("candidate_ref") == reassessment.candidate_ref.json()
                        and isinstance(query, dict) and query.get("result") == expected_result
                        and query.get("source") == candidate["source"]
                        and query.get("precondition") == spec["precondition"]
                        and query.get("postcondition") == spec["postcondition"]
                        and query.get("adopted_assumptions") == []):
                    checked = True
        if not checked:
            raise ResearchError("root reassessment lacks a new check of the exact frozen source under the original domain")
    return tuple(supported)
