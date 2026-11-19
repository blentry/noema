"""Check root-scoped integer premises and reassess the same recorded source."""

from __future__ import annotations

from copy import deepcopy
import time
from typing import Any

import cvc5
from cvc5 import Kind

from .int_function import _expression_type, _term, _validate_spec, verify_source
from .methods import MethodCapability, MethodOutcome, MethodRequest
from .state import Ref, ResearchError


FAMILY = "int_condition_reassessment_v1"
METHOD_ID = "cvc5-condition-reassessment"
VERSION = "1.4.2+adapter1"


def _reference(value: Ref | str) -> dict[str, Any]:
    return value.json() if isinstance(value, Ref) else {"local_id": value}


def _check_formula(
    spec: dict[str, Any], timeout_ms: int, condition: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Query P or P and not A, never adopting A or any other pending premise."""
    query: dict[str, Any] = {
        "solver": {"name": "cvc5", "version": cvc5.__version__},
        "parameters": spec["parameters"], "precondition": spec["precondition"],
    }
    if condition is not None:
        query["condition"] = condition
    if timeout_ms <= 0:
        return {**query, "result": "not_run", "reason": "method_budget_exhausted"}
    tm = cvc5.TermManager()
    solver = cvc5.Solver(tm)
    solver.setLogic("LIA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(timeout_ms))
    variables = {name: tm.mkConst(tm.getIntegerSort(), name) for name in spec["parameters"]}
    assertion = _term(tm, spec["precondition"], variables)
    if condition is not None:
        assertion = tm.mkTerm(Kind.AND, assertion,
                              tm.mkTerm(Kind.NOT, _term(tm, condition, variables)))
    solver.assertFormula(assertion)
    result = solver.checkSat()
    query.update(assertion=str(assertion), result=str(result))
    if result.isSat():
        key = "witness" if condition is None else "counterexample"
        query[key] = {
            name: {"kind": "math_integer", "decimal": str(solver.getValue(value).getIntegerValue())}
            for name, value in variables.items()
        }
    if result.isUnknown():
        query["reason"] = "solver_unknown"
    return query


class IntegerConditionReassessmentMethod:
    def describe(self) -> MethodCapability:
        return MethodCapability(METHOD_ID, VERSION, FAMILY)

    def ready(self, request: MethodRequest) -> bool:
        return request.family == FAMILY and request.reassessment is not None

    def handle(self, request: MethodRequest) -> MethodOutcome:
        if not self.ready(request):
            raise ResearchError("root reassessment input is incomplete")
        data = request.reassessment
        spec = request.contents["spec"]
        name, parameters = _validate_spec(spec)
        scope = deepcopy(data.scope)
        if (scope.get("problem_ref") != request.problem_ref.json()
                or scope.get("spec_ref") != request.refs["spec"].json()
                or scope.get("interpretation_ref") != request.refs["interpretation"].json()):
            raise ResearchError("reassessment cannot change the original root scope")
        if (data.candidate.get("language") != "python_int_expr_v1"
                or not isinstance(data.candidate.get("source"), str)):
            raise ResearchError("reassessment requires the recorded integer-function source")
        source = data.candidate["source"]
        deadline = time.monotonic() + request.timeout_ms / 1000
        remaining = lambda: int((deadline - time.monotonic()) * 1000)
        declarations: list[dict[str, Any]] = []
        evidence_names: list[str] = []
        judgment_names: list[str] = []
        supports: dict[Ref, Ref | str] = dict(data.supports)
        required = tuple(dict.fromkeys(request.condition_refs))

        def evidence(local_id: str, content: dict[str, Any]) -> None:
            declarations.append({"local_id": local_id, "kind": "evidence", "content": content})
            evidence_names.append(local_id)

        def outcome(status: str, contribution: str, reason: str | None = None,
                    *, retryable: bool = False) -> MethodOutcome:
            return MethodOutcome(
                status, contribution,
                ("The same recorded source answers the unchanged root in its original input domain."
                 if contribution == "answered" else
                 "Condition checks and their evidence are preserved; the root remains open."),
                tuple(declarations), evidence_names=tuple(evidence_names),
                judgment_names=tuple(judgment_names), reason=reason,
                existing_result_refs=(data.candidate_ref,),
                condition_supports=tuple((condition, supports[condition])
                                        for condition in required if condition in supports),
                reassessment_retryable=retryable,
            )

        domain_ref: Ref | str | None = data.domain_evidence_ref
        if domain_ref is None:
            domain = _check_formula(spec, remaining())
            evidence("root_domain", {"role": "root_domain_query", "scope": scope, **domain})
            if domain["result"] == "unsat":
                return outcome("empty_domain", "inconclusive", "empty_root_domain")
            if domain["result"] != "sat":
                return outcome("unknown", "inconclusive", "root_domain_unknown", retryable=True)
            domain_ref = "root_domain"

        retryable = False
        refuted = False
        unsupported = False
        for index, condition_ref in enumerate(data.requested_conditions):
            if condition_ref not in required:
                raise ResearchError("submitted condition is not declared by this root")
            if condition_ref in supports:
                continue
            local_query = f"condition_query_{index}"
            condition = data.conditions[condition_ref]
            try:
                if (not isinstance(condition, dict)
                        or condition.get("family") != "int_boolean_v1"
                        or _expression_type(condition.get("expression"), set(parameters)) != "bool"):
                    raise ResearchError("condition is not a formula over the final function parameters")
            except ResearchError as exc:
                unsupported = True
                evidence(local_query, {"role": "condition_query", "scope": scope,
                                       "condition_ref": condition_ref.json(),
                                       "result": "unsupported", "reason": str(exc)})
                continue
            query = _check_formula(spec, remaining(), condition["expression"])
            evidence(local_query, {"role": "condition_query", "scope": scope,
                                   "condition_ref": condition_ref.json(), **query})
            if query["result"] not in {"sat", "unsat"}:
                retryable = True
                continue
            supported = query["result"] == "unsat"
            local_judgment = f"condition_judgment_{index}"
            declarations.append({
                "local_id": local_judgment, "kind": "judgment",
                "target_ref": condition_ref.json(),
                "assessment": ("supports_condition_on_root_domain" if supported
                               else "condition_not_valid_on_root_domain"),
                "claim": ("This condition holds for every legal input of the unchanged root specification."
                          if supported else
                          "A legal root input violates this condition; this does not refute the candidate."),
                "basis_refs": [_reference(domain_ref), {"local_id": local_query}],
                "content": {"role": "condition_assessment", "scope": scope, "condition_refs": []},
            })
            judgment_names.append(local_judgment)
            if supported:
                supports[condition_ref] = local_judgment
            else:
                refuted = True

        if any(condition not in supports for condition in required):
            reason = ("condition_check_unknown" if retryable else
                      "condition_not_valid_on_root_domain" if refuted else
                      "unsupported_condition" if unsupported else "awaiting_condition_claims")
            return outcome("conditions_incomplete", "inconclusive", reason, retryable=retryable)

        milliseconds = remaining()
        if milliseconds <= 0:
            evidence("source_check", {"role": "root_reassessment_query", "scope": scope,
                                      "candidate_ref": data.candidate_ref.json(),
                                      "query": {"result": "not_run", "source": source,
                                                "reason": "method_budget_exhausted"}})
            return outcome("unknown", "inconclusive", "root_verification_unknown", retryable=True)
        status, checked, counterexample = verify_source(spec, source, name, parameters, milliseconds)
        evidence("source_check", {"role": "root_reassessment_query", "scope": scope,
                                  "candidate_ref": data.candidate_ref.json(), "query": checked})
        if status == "unknown":
            return outcome("unknown", "inconclusive", "root_verification_unknown", retryable=True)
        basis = [{"local_id": "source_check"}, data.original_judgment_ref.json(),
                 _reference(domain_ref), *[_reference(supports[condition]) for condition in required]]
        if counterexample is not None:
            evidence("candidate_counterexample", {"role": "counterexample", "scope": scope,
                                                   "candidate_ref": data.candidate_ref.json(),
                                                   "values": counterexample})
            basis.append({"local_id": "candidate_counterexample"})
        source_judgment = {
            "local_id": "candidate_judgment", "kind": "judgment",
            "target_ref": data.candidate_ref.json(),
            "assessment": "supports_within_formal_encoding" if status == "verified" else "refutes_candidate",
            "claim": ("The same final source satisfies the original root property without adopting supplementary premises."
                      if status == "verified" else "A legal root input violates the property for this candidate."),
            "basis_refs": basis,
            "content": {"role": "candidate_reassessment", "scope": scope,
                        "spec_ref": request.refs["spec"].json(),
                        "interpretation_ref": request.refs["interpretation"].json(),
                        "condition_refs": [], "declared_condition_refs": [ref.json() for ref in required],
                        "adopted_assumption_refs": [],
                        "original_judgment_ref": data.original_judgment_ref.json()},
        }
        if status == "refuted":
            source_judgment["challenges_ref"] = data.original_judgment_ref.json()
        declarations.append(source_judgment)
        judgment_names.append("candidate_judgment")
        return outcome(status, "answered" if status == "verified" else "candidate_refuted")
