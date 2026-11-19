"""Instantiate a checked integer function using an explicit equation mapping."""

from __future__ import annotations

import time
from typing import Any

from .int_function import (
    INTEGER_PATTERN, _outcome, _parse_source, _source, _validate_spec, verify_source,
)
from .methods import MethodCapability, MethodOutcome, MethodRequest
from .state import Ref, ResearchError


FAMILY = "int_function_instantiation_v1"
REQUIRED_REFS = {
    "spec", "function_spec", "equation_spec", "mapping", "interpretation",
    "function_problem", "equation_problem",
    "decomposition",
}


def _substitute(node: dict[str, Any], bindings: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if node["op"] == "var" and node["name"] in bindings:
        return dict(bindings[node["name"]])
    if "args" in node:
        return {**node, "args": [_substitute(item, bindings) for item in node["args"]]}
    return dict(node)


def _integer(value: Any) -> str:
    if (not isinstance(value, dict) or value.get("kind") != "math_integer"
            or not isinstance(value.get("decimal"), str)
            or not INTEGER_PATTERN.fullmatch(value["decimal"])):
        raise ResearchError("parameter binding must be an exact mathematical integer")
    return value["decimal"]


def _judgment(
    request: MethodRequest, child: str, target: Ref, assessment: str,
    spec_key: str, spec_ref: Ref,
) -> Ref:
    refs = request.child_judgments.get(child, ())
    details = request.child_judgment_details.get(child, ())
    for ref, item in zip(refs, details):
        content = item.get("content", {})
        payload = content.get("payload", {})
        if (item.get("ref") == ref.json() and item.get("target_ref") == target.json()
                and content.get("assessment") == assessment
                and payload.get(spec_key) == spec_ref.json()
                and not payload.get("condition_refs")
                and not payload.get("adopted_assumption_refs")
                and item.get("evidence_refs")):
            return ref
    raise ResearchError(f"{child} lacks an unconditional judgment for its exact result and spec")


class IntegerFunctionInstantiationMethod:
    def describe(self) -> MethodCapability:
        return MethodCapability("integer-function-instantiation", "1", FAMILY)

    def ready(self, request: MethodRequest) -> bool:
        return (request.family == FAMILY and REQUIRED_REFS <= request.refs.keys()
                and all(request.child_results.get(name)
                        and request.child_judgments.get(name)
                        for name in ("function_problem", "equation_problem")))

    def handle(self, request: MethodRequest) -> MethodOutcome:
        deadline = time.monotonic() + request.timeout_ms / 1000
        if not self.ready(request):
            raise ResearchError("instantiation requires both answered child problems")
        for key, kind in {
            "spec": "knowledge", "function_spec": "knowledge", "equation_spec": "knowledge",
            "mapping": "semantic_relation", "decomposition": "process_link",
            "interpretation": "semantic_relation", "function_problem": "problem",
            "equation_problem": "problem",
        }.items():
            if request.ref_kinds.get(key) != kind:
                raise ResearchError(f"{key} must refer to {kind}")
        spec = request.contents["spec"]
        decomposition = request.contents["decomposition"]
        if (not isinstance(decomposition, dict)
                or decomposition.get("relation_type") != "problem_decomposition"):
            raise ResearchError("instantiation requires an explicit problem decomposition")
        for role, ref in (("parent", request.problem_ref),
                          ("function_problem", request.refs["function_problem"]),
                          ("equation_problem", request.refs["equation_problem"])):
            actual = [item.get("ref") for item in decomposition.get("participants", [])
                      if item.get("role") == role]
            if actual != [ref.json()]:
                raise ResearchError("decomposition must identify this root and its exact children")
        source_spec = request.contents["function_spec"]
        name, parameters = _validate_spec(spec)
        source_name, source_parameters = _validate_spec(source_spec)
        mapping = request.contents["mapping"]
        if (not isinstance(mapping, dict)
                or mapping.get("relation_type") != "parameter_instantiation"):
            raise ResearchError("mapping must be a parameter_instantiation relation")
        participants = mapping.get("participants", [])
        for role, key in (("function_spec", "function_spec"),
                          ("equation_spec", "equation_spec"), ("instance_spec", "spec")):
            matches = [item.get("ref") for item in participants if item.get("role") == role]
            if matches != [request.refs[key].json()]:
                raise ResearchError(f"mapping must identify the exact {role}")
        payload = mapping.get("payload", {})
        if payload.get("family") != "integer_parameter_mapping_v1":
            raise ResearchError("unsupported parameter mapping family")

        function_results = request.child_results["function_problem"]
        equation_results = request.child_results["equation_problem"]
        if len(function_results) != 1 or len(equation_results) != 1:
            raise ResearchError("instantiation requires one result from each child")
        function_ref, function = function_results[0]
        solution_ref, solution = equation_results[0]
        if (not isinstance(function, dict)
                or function.get("language") != "python_int_expr_v1"
                or not isinstance(function.get("source"), str)):
            raise ResearchError("function child did not return supported Python source")
        equation_spec = request.contents["equation_spec"]
        if (not isinstance(equation_spec, dict)
                or equation_spec.get("family") != "integer_equation_v1"
                or equation_spec.get("domain") != "Integers"
                or payload.get("equation_symbol") != equation_spec.get("symbol")):
            raise ResearchError("mapping must identify the declared integer equation symbol")
        if (not isinstance(solution, dict)
                or solution.get("family") != "integer_equation_solution_v1"
                or solution.get("equation_ref") != request.refs["equation_spec"].json()
                or solution.get("symbol") != payload["equation_symbol"]
                or solution.get("domain") != "Integers"
                or not isinstance(solution.get("values"), list)
                or len(solution["values"]) != 1):
            raise ResearchError("mapping requires the unique solution of its exact equation")
        value = _integer(solution["values"][0])
        function_judgment = _judgment(
            request, "function_problem", function_ref, "supports_within_formal_encoding",
            "spec_ref", request.refs["function_spec"],
        )
        equation_judgment = _judgment(
            request, "equation_problem", solution_ref, "unique_integer_solution",
            "equation_ref", request.refs["equation_spec"],
        )
        fixed = payload.get("fixed_bindings", {})
        if not isinstance(fixed, dict):
            raise ResearchError("fixed_bindings must be an object")
        target = payload.get("solution_parameter")
        if (not isinstance(target, str) or target not in source_parameters
                or target in fixed or target in parameters
                or any(key not in source_parameters or key in parameters for key in fixed)):
            raise ResearchError("parameter mapping conflicts with the function signature")
        bindings = {key: {"op": "int", "decimal": _integer(item)}
                    for key, item in fixed.items()}
        bindings[target] = {"op": "int", "decimal": value}
        if [p for p in source_parameters if p not in bindings] != parameters:
            raise ResearchError("unbound source parameters must match the instance signature")

        original = _parse_source(function["source"], source_name, source_parameters)
        expression = _substitute(original, bindings)
        source = _source(name, parameters, expression)
        bound_precondition = _substitute(source_spec["precondition"], bindings)
        # A failed source-domain check says nothing by itself about the root property.
        applicability_spec = {**spec, "postcondition": bound_precondition}
        query = {
            "role": "explicit_integer_function_instantiation",
            "spec_ref": request.refs["spec"].json(),
            "function_spec_ref": request.refs["function_spec"].json(),
            "equation_spec_ref": request.refs["equation_spec"].json(),
            "function_ref": function_ref.json(), "solution_ref": solution_ref.json(),
            "child_judgment_refs": [function_judgment.json(), equation_judgment.json()],
            "mapping_ref": request.refs["mapping"].json(),
            "parameter_bindings": bindings, "source_precondition": bound_precondition,
            "condition_refs": [ref.json() for ref in request.condition_refs],
        }
        remaining = int((deadline - time.monotonic()) * 1000)
        counterexample = None
        if remaining <= 0:
            status, reason = "unknown", "budget_exhausted_before_verification"
        else:
            status, applicability, counterexample = verify_source(
                applicability_spec, source, name, parameters, remaining, request.assumptions,
            )
            query["applicability"] = applicability
            if status == "refuted":
                status, reason = "inapplicable", "source_precondition_not_established"
            elif status == "unknown":
                reason = "applicability_unknown"
            else:
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    status, reason = "unknown", "budget_exhausted_before_verification"
                else:
                    status, verification, counterexample = verify_source(
                        spec, source, name, parameters, remaining, request.assumptions,
                    )
                    query["verification"] = verification
                    reason = "verification_unknown" if status == "unknown" else None
        contribution = {
            "verified": "conditional_result" if request.condition_refs else "answered",
            "refuted": "candidate_refuted", "unknown": "inconclusive",
            "inapplicable": "inconclusive",
        }[status]
        outcome = _outcome(request, status, contribution, query, source=source,
                           expression=expression, counterexample=counterexample, reason=reason)
        declarations = list(outcome.declarations)
        if status == "inapplicable":
            for declaration in declarations:
                if declaration.get("local_id") == "counterexample":
                    declaration["content"]["role"] = "source_precondition_counterexample"
        basis = [function_judgment.json(), equation_judgment.json(),
                 request.refs["mapping"].json(), {"local_id": "query"}]
        declarations.append({
            "local_id": "instantiation", "kind": "semantic_relation",
            "relation_type": "checked_parameter_instantiation",
            "explanation": "Explicit parameter substitution produced this candidate; its check is separate.",
            "participants": [
                {"role": "source_function", "ref": function_ref.json()},
                {"role": "equation_solution", "ref": solution_ref.json()},
                {"role": "mapping", "ref": request.refs["mapping"].json()},
                {"role": "instance", "ref": {"local_id": "candidate"}},
            ],
            "basis_refs": basis,
            "condition_refs": [ref.json() for ref in request.condition_refs],
            "content": {"verification_status": status, "parameter_bindings": bindings},
        })
        for declaration in declarations:
            if declaration.get("kind") == "judgment":
                declaration["basis_refs"].extend(basis[:-1])
                declaration["content"]["mapping_ref"] = request.refs["mapping"].json()
        return MethodOutcome(
            outcome.status, outcome.contribution, outcome.explanation,
            tuple(declarations), outcome.result_names, outcome.evidence_names,
            outcome.judgment_names, outcome.reason,
        )
