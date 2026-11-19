"""Organize one equation-bound function problem without solving its children."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import sympy as sp

from .equation import FAMILY as EQUATION_FAMILY, _expression as equation_expression
from .int_function import FAMILY as FUNCTION_FAMILY, _expression_type, _validate, _validate_spec
from .methods import MethodCapability, MethodOutcome, MethodRequest
from .state import ResearchError
from .transfer import FAMILY as TRANSFER_FAMILY, _integer


FAMILY = "equation_bound_function_v1"
REQUIRED_REFS = {
    "spec", "function_spec", "primitives", "equation_spec", "binding", "interpretation",
}


def _validate_inputs(request: MethodRequest) -> None:
    for name in REQUIRED_REFS:
        kind = "semantic_relation" if name == "interpretation" else "knowledge"
        if request.ref_kinds.get(name) != kind:
            raise ResearchError(f"{name} must refer to {kind}")
    _, parameters = _validate_spec(request.contents["spec"])
    function_request = replace(
        request, family=FUNCTION_FAMILY,
        contents={"spec": request.contents["function_spec"],
                  "primitives": request.contents["primitives"]},
        assumptions=(), assumption_refs=(),
    )
    _, source_parameters, _ = _validate(function_request)
    for assumption in request.assumptions:
        if (not isinstance(assumption, dict)
                or assumption.get("family") != "int_boolean_v1"
                or _expression_type(assumption.get("expression"), set(parameters)) != "bool"):
            raise ResearchError("root assumptions must be formulas over final function parameters")

    equation = request.contents["equation_spec"]
    if (not isinstance(equation, dict) or equation.get("family") != EQUATION_FAMILY
            or equation.get("domain") != "Integers"):
        raise ResearchError("organization requires a single-variable integer equation")
    symbol_name = equation.get("symbol")
    if not isinstance(symbol_name, str) or not symbol_name.isidentifier():
        raise ResearchError("equation symbol must be an identifier")
    # Build only the local expressions to validate syntax; do not call a solver.
    symbol = sp.Symbol(symbol_name, integer=True)
    equation_expression(equation.get("lhs"), symbol)
    equation_expression(equation.get("rhs"), symbol)

    binding = request.contents["binding"]
    if (not isinstance(binding, dict)
            or binding.get("family") != "integer_parameter_mapping_v1"):
        raise ResearchError("binding requires integer_parameter_mapping_v1")
    if binding.get("equation_symbol") != symbol_name:
        raise ResearchError("binding must identify the declared equation symbol")
    fixed = binding.get("fixed_bindings", {})
    if not isinstance(fixed, dict):
        raise ResearchError("fixed_bindings must be an object")
    target = binding.get("solution_parameter")
    if (not isinstance(target, str) or target not in source_parameters
            or target in fixed or target in parameters
            or any(name not in source_parameters or name in parameters for name in fixed)):
        raise ResearchError("parameter binding conflicts with function signatures")
    for value in fixed.values():
        _integer(value)
    bound = set(fixed) | {target}
    if [name for name in source_parameters if name not in bound] != parameters:
        raise ResearchError("unbound source parameters must match the final signature")


class EquationBoundFunctionMethod:
    """One reusable problem-solving method, with caller-defined scientific inputs."""

    def describe(self) -> MethodCapability:
        return MethodCapability("equation-bound-function", "1", FAMILY)

    def ready(self, request: MethodRequest) -> bool:
        return request.family == FAMILY and REQUIRED_REFS <= request.refs.keys()

    def handle(self, request: MethodRequest) -> MethodOutcome:
        if not self.ready(request):
            raise ResearchError("equation-bound function input is incomplete")
        _validate_inputs(request)
        root = request.problem_ref.json()
        refs = {name: ref.json() for name, ref in request.refs.items()}
        local = lambda name: {"local_id": name}
        conditions = [ref.json() for ref in request.condition_refs]
        declarations = [
            {"local_id": "function_problem", "kind": "problem",
             "content": {"question": "Construct and check the declared generic integer function.",
                         "parent_problem_ref": root},
             "method_input": {
                 "family": FUNCTION_FAMILY,
                 "refs": {"spec": refs["function_spec"], "primitives": refs["primitives"],
                          "interpretation": local("function_interpretation")},
                 "assumption_refs": [],
             }},
            {"local_id": "equation_problem", "kind": "problem",
             "content": {"question": "Find and substitute-check a unique integer parameter value.",
                         "parent_problem_ref": root},
             "method_input": {
                 "family": EQUATION_FAMILY,
                 "refs": {"spec": refs["equation_spec"],
                          "interpretation": local("equation_interpretation")},
                 "assumption_refs": [],
             }},
        ]
        for name, spec in (("function", "function_spec"), ("equation", "equation_spec")):
            declarations.append({
                "local_id": f"{name}_interpretation", "kind": "semantic_relation",
                "relation_type": "operational_definition",
                "explanation": "The caller's supplied specification defines this generated subproblem.",
                "participants": [
                    {"role": "problem", "ref": local(f"{name}_problem")},
                    {"role": "spec", "ref": refs[spec]},
                ],
            })
        declarations.extend([
            {"local_id": "decomposition", "kind": "process_link",
             "relation_type": "problem_decomposition",
             "explanation": "Construct the generic function and solve its parameter equation, then check the instantiated source against the unchanged root requirement.",
             "participants": [
                 {"role": "parent", "ref": root},
                 {"role": "function_problem", "ref": local("function_problem")},
                 {"role": "equation_problem", "ref": local("equation_problem")},
             ],
             "condition_refs": conditions,
             "basis_refs": [refs["function_spec"], refs["equation_spec"], refs["binding"]]},
            {"local_id": "mapping", "kind": "semantic_relation",
             "relation_type": "parameter_instantiation",
             "explanation": "Use the caller's explicit parameter roles and fixed values; the instantiation method checks applicability and the final property.",
             "participants": [
                 {"role": "function_spec", "ref": refs["function_spec"]},
                 {"role": "equation_spec", "ref": refs["equation_spec"]},
                 {"role": "instance_spec", "ref": refs["spec"]},
             ],
             "condition_refs": conditions, "basis_refs": [refs["binding"]],
             "content": deepcopy(request.contents["binding"])},
            {"local_id": "continuation", "kind": "process_link",
             "relation_type": "method_continuation",
             "explanation": "Once both generated children have checked results, continue the same root problem with explicit instantiation and final-source evaluation.",
             "participants": [
                 {"role": "problem", "ref": root},
                 {"role": "decomposition", "ref": local("decomposition")},
             ],
             "condition_refs": conditions, "basis_refs": [local("decomposition")],
             "content": {"method_input": {
                 "family": TRANSFER_FAMILY,
                 "refs": {
                     **{name: refs[name] for name in
                        ("spec", "function_spec", "equation_spec", "interpretation")},
                     **{name: local(name) for name in
                        ("mapping", "decomposition", "function_problem", "equation_problem")},
                 },
                 "assumption_refs": [ref.json() for ref in request.assumption_refs],
             }}},
        ])
        return MethodOutcome(
            "organized", "decomposed",
            "One parameterized research route was formed; the root has not yet been answered.",
            tuple(declarations), continuation_name="continuation",
        )
