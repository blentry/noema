"""The first local knowledge family: loop-free integer functions."""

from __future__ import annotations

import ast
import keyword
import re
import time
from typing import Any

import cvc5
from cvc5 import Kind

from .methods import MethodCapability, MethodOutcome, MethodRequest
from .state import ResearchError


FAMILY = "int_function_v1"
GRAMMAR_FAMILY = "int_function_grammar_v1"
COMPARISONS = {
    "lt": Kind.LT, "le": Kind.LEQ, "gt": Kind.GT,
    "ge": Kind.GEQ, "eq": Kind.EQUAL,
}
BOOLEANS = {"and": Kind.AND, "or": Kind.OR, "not": Kind.NOT}
TERM_KINDS = {**COMPARISONS, **BOOLEANS,
              "ite": Kind.ITE, "implies": Kind.IMPLIES}
INTEGER_PATTERN = re.compile(r"-?(0|[1-9][0-9]*)\Z")


def _name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.isidentifier() or keyword.iskeyword(value):
        raise ResearchError(f"{label} must be a Python identifier")
    return value


def _expression_type(node: Any, names: set[str]) -> str:
    if not isinstance(node, dict):
        raise ResearchError("formal expression must be an object")
    op = node.get("op")
    if op == "var":
        if node.get("name") not in names:
            raise ResearchError("formal expression refers to an undeclared variable")
        return "int"
    if op == "int":
        if not isinstance(node.get("decimal"), str) or not INTEGER_PATTERN.fullmatch(
            node["decimal"]
        ):
            raise ResearchError("integer literal must use a decimal string")
        return "int"
    if op == "bool":
        if type(node.get("value")) is not bool:
            raise ResearchError("boolean literal must be true or false")
        return "bool"
    args = node.get("args")
    if not isinstance(args, list):
        raise ResearchError(f"{op} needs args")
    types = [_expression_type(child, names) for child in args]
    if op == "ite" and types == ["bool", "int", "int"]:
        return "int"
    if op in COMPARISONS and types == ["int", "int"]:
        return "bool"
    if op == "not" and types == ["bool"]:
        return "bool"
    if op in {"and", "or"} and len(types) >= 2 and set(types) == {"bool"}:
        return "bool"
    if op == "implies" and types == ["bool", "bool"]:
        return "bool"
    raise ResearchError(f"unsupported or ill-typed formal expression: {op}")


def _validate_spec(spec: Any) -> tuple[str, list[str]]:
    if not isinstance(spec, dict) or spec.get("family") != FAMILY:
        raise ResearchError("formal input has an unsupported family")
    name = _name(spec.get("name"), "function name")
    parameters = spec.get("parameters")
    if not isinstance(parameters, list) or not parameters:
        raise ResearchError("formal function needs parameters")
    names = [_name(value, "parameter") for value in parameters]
    if len(set(names)) != len(names) or "result" in names:
        raise ResearchError("formal parameter names must be unique and not 'result'")
    if _expression_type(spec.get("precondition"), set(names)) != "bool":
        raise ResearchError("precondition must be boolean")
    if _expression_type(spec.get("postcondition"), set(names) | {"result"}) != "bool":
        raise ResearchError("postcondition must be boolean")
    return name, names


def _validate(request: MethodRequest) -> tuple[str, list[str], list[str]]:
    name, names = _validate_spec(request.contents["spec"])
    grammar = request.contents["primitives"]
    if not isinstance(grammar, dict) or grammar.get("family") != GRAMMAR_FAMILY:
        raise ResearchError("formal input has an unsupported grammar family")
    for assumption in request.assumptions:
        if not isinstance(assumption, dict) or assumption.get("family") != "int_boolean_v1":
            raise ResearchError("adopted assumption is not an integer formula")
        if _expression_type(assumption.get("expression"), set(names)) != "bool":
            raise ResearchError("adopted assumption must be boolean")
    operators = grammar.get("operators")
    if (not isinstance(operators, list) or len(set(operators)) != len(operators)
            or any(op not in set(COMPARISONS) | set(BOOLEANS) | {"ite"}
                   for op in operators)):
        raise ResearchError("grammar has unsupported or repeated operators")
    constants = grammar.get("integer_constants", [])
    if not isinstance(constants, list):
        raise ResearchError("integer_constants must be an array")
    for value in constants:
        _expression_type({"op": "int", "decimal": value}, set())
    return name, names, operators


def _term(tm: cvc5.TermManager, node: dict[str, Any], variables: dict[str, cvc5.Term]):
    op = node["op"]
    if op == "var":
        return variables[node["name"]]
    if op == "int":
        return tm.mkInteger(node["decimal"])
    if op == "bool":
        return tm.mkBoolean(node["value"])
    children = [_term(tm, child, variables) for child in node["args"]]
    return tm.mkTerm(TERM_KINDS[op], *children)


def _term_expression(term: cvc5.Term, renamed: dict[str, str]) -> dict[str, Any]:
    kind = term.getKind()
    if kind == Kind.CONST_INTEGER:
        return {"op": "int", "decimal": str(term.getIntegerValue())}
    if kind == Kind.CONST_BOOLEAN:
        return {"op": "bool", "value": term.getBooleanValue()}
    if term.hasSymbol() and term.getNumChildren() == 0:
        symbol = term.getSymbol()
        if symbol not in renamed:
            raise ResearchError("synthesis result contains an unknown variable")
        return {"op": "var", "name": renamed[symbol]}
    operators = {
        Kind.ITE: "ite", Kind.LT: "lt", Kind.LEQ: "le",
        Kind.GT: "gt", Kind.GEQ: "ge", Kind.EQUAL: "eq",
        Kind.AND: "and", Kind.OR: "or", Kind.NOT: "not",
    }
    if kind not in operators:
        raise ResearchError("synthesis result uses a term outside the local language")
    return {"op": operators[kind],
            "args": [_term_expression(child, renamed) for child in term]}


def _solution_expression(solution: cvc5.Term, parameters: list[str]) -> dict[str, Any]:
    if solution.getKind() != Kind.LAMBDA or solution.getNumChildren() != 2:
        raise ResearchError("synthesis result is not a function expression")
    bound = list(solution[0])
    if len(bound) != len(parameters):
        raise ResearchError("synthesis result has different parameters")
    return _term_expression(solution[1], {
        value.getSymbol(): name for value, name in zip(bound, parameters)
    })


def _python_expr(node: dict[str, Any]) -> ast.expr:
    op = node["op"]
    if op == "var":
        return ast.Name(id=node["name"], ctx=ast.Load())
    if op == "int":
        return ast.Constant(value=int(node["decimal"]))
    if op == "bool":
        return ast.Constant(value=node["value"])
    args = [_python_expr(child) for child in node["args"]]
    if op == "ite":
        return ast.IfExp(test=args[0], body=args[1], orelse=args[2])
    comparisons = {
        "lt": ast.Lt, "le": ast.LtE, "gt": ast.Gt,
        "ge": ast.GtE, "eq": ast.Eq,
    }
    if op in comparisons:
        return ast.Compare(left=args[0], ops=[comparisons[op]()], comparators=[args[1]])
    if op == "not":
        return ast.UnaryOp(op=ast.Not(), operand=args[0])
    if op in {"and", "or"}:
        return ast.BoolOp(op=ast.And() if op == "and" else ast.Or(), values=args)
    raise ResearchError("cannot emit an expression outside the local language")


def _source(name: str, parameters: list[str], expression: dict[str, Any]) -> str:
    function = ast.FunctionDef(
        name=name,
        args=ast.arguments(posonlyargs=[], args=[ast.arg(arg=p) for p in parameters],
                           vararg=None, kwonlyargs=[], kw_defaults=[], kwarg=None,
                           defaults=[]),
        body=[ast.Return(value=_python_expr(expression))], decorator_list=[],
    )
    return ast.unparse(ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])))


def _source_expr(node: ast.expr) -> dict[str, Any]:
    if isinstance(node, ast.Name):
        return {"op": "var", "name": node.id}
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return {"op": "int", "decimal": str(node.value)}
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        return {"op": "bool", "value": node.value}
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int):
        return {"op": "int", "decimal": str(-node.operand.value)}
    if isinstance(node, ast.IfExp):
        return {"op": "ite", "args": [_source_expr(child) for child in
                                      (node.test, node.body, node.orelse)]}
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        operators = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt",
                     ast.GtE: "ge", ast.Eq: "eq"}
        op = operators.get(type(node.ops[0]))
        if op:
            return {"op": op, "args": [_source_expr(node.left),
                                       _source_expr(node.comparators[0])]}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return {"op": "not", "args": [_source_expr(node.operand)]}
    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            raise ResearchError("final Python source uses unsupported boolean syntax")
        op = "and" if isinstance(node.op, ast.And) else "or"
        return {"op": op, "args": [_source_expr(child) for child in node.values]}
    raise ResearchError("final Python source uses unsupported syntax")


def _parse_source(source: str, name: str, parameters: list[str]) -> dict[str, Any]:
    module = ast.parse(source)
    if len(module.body) != 1 or not isinstance(module.body[0], ast.FunctionDef):
        raise ResearchError("final source must contain one function")
    function = module.body[0]
    if (function.name != name or function.decorator_list or len(function.body) != 1
            or not isinstance(function.body[0], ast.Return)
            or [arg.arg for arg in function.args.args] != parameters
            or function.args.defaults or function.args.kwonlyargs
            or function.args.posonlyargs or function.args.vararg
            or function.args.kwarg):
        raise ResearchError("final source is outside the supported function form")
    expression = _source_expr(function.body[0].value)
    if _expression_type(expression, set(parameters)) != "int":
        raise ResearchError("final source must return an integer expression")
    return expression


def verify_source(
    spec: dict[str, Any], source: str, name: str,
    parameters: list[str], timeout_ms: int,
    assumptions: tuple[dict[str, Any], ...] = (),
) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
    if _validate_spec(spec) != (name, parameters):
        raise ResearchError("source signature differs from its specification")
    if type(timeout_ms) is not int or timeout_ms < 1:
        raise ResearchError("verification needs a positive timeout")
    for assumption in assumptions:
        if (not isinstance(assumption, dict)
                or assumption.get("family") != "int_boolean_v1"
                or _expression_type(assumption.get("expression"), set(parameters)) != "bool"):
            raise ResearchError("adopted assumption is not an integer formula")
    final_expression = _parse_source(source, name, parameters)
    tm = cvc5.TermManager()
    verifier = cvc5.Solver(tm)
    verifier.setLogic("LIA")
    verifier.setOption("produce-models", "true")
    verifier.setOption("tlimit-per", str(timeout_ms))
    symbols = {p: tm.mkConst(tm.getIntegerSort(), p) for p in parameters}
    pre = _term(tm, spec["precondition"], symbols)
    for assumption in assumptions:
        pre = tm.mkTerm(Kind.AND, pre, _term(tm, assumption["expression"], symbols))
    result = _term(tm, final_expression, symbols)
    post = _term(tm, spec["postcondition"], {**symbols, "result": result})
    assertion = tm.mkTerm(Kind.AND, pre, tm.mkTerm(Kind.NOT, post))
    verifier.assertFormula(assertion)
    checked = verifier.checkSat()
    query = {"solver": {"name": "cvc5", "version": cvc5.__version__},
             "source": source, "parameters": parameters,
             "precondition": spec["precondition"],
             "postcondition": spec["postcondition"],
             "adopted_assumptions": list(assumptions),
             "counterexample_assertion": str(assertion),
             "source_expression": final_expression, "result": str(checked),
             "meaning": "precondition and adopted assumptions and not postcondition"}
    if checked.isUnsat():
        return "verified", query, None
    if checked.isSat():
        counterexample = {
            parameter: {"kind": "math_integer",
                        "decimal": str(verifier.getValue(value).getIntegerValue())}
            for parameter, value in symbols.items()
        }
        return "refuted", query, counterexample
    return "unknown", query, None


def _outcome(
    request: MethodRequest, status: str, contribution: str,
    query: dict[str, Any], *, source: str | None = None,
    expression: dict[str, Any] | None = None,
    counterexample: dict[str, Any] | None = None,
    reason: str | None = None,
) -> MethodOutcome:
    declarations: list[dict[str, Any]] = [
        {"local_id": "query", "kind": "evidence", "content": {
            "role": "solver_query", "query": query,
        }},
    ]
    result_names: tuple[str, ...] = ()
    evidence_names = ["query"]
    judgment_names: tuple[str, ...] = ()
    if source is not None:
        declarations.append({"local_id": "candidate", "kind": "knowledge",
                             "content": {"role": "candidate_python_function",
                                         "language": "python_int_expr_v1",
                                         "source": source, "expression": expression}})
        result_names = ("candidate",)
    if counterexample is not None:
        declarations.append({"local_id": "counterexample", "kind": "evidence",
                             "content": {"role": "counterexample",
                                         "values": counterexample}})
        evidence_names.append("counterexample")
    if status in {"verified", "refuted"}:
        if source is None or (status == "refuted" and counterexample is None):
            raise ResearchError("checked method result is missing its candidate or evidence")
        declarations.append({
            "local_id": "method_judgment", "kind": "judgment",
            "target_ref": {"local_id": "candidate"},
            "assessment": ("supports_within_formal_encoding" if status == "verified"
                           else "refutes_candidate"),
            "claim": (
                "No counterexample exists under the encoded input conditions according to cvc5."
                if status == "verified" else
                "The recorded input violates the encoded property for this candidate."
            ),
            "basis_refs": [{"local_id": name} for name in evidence_names],
            "content": {
                "spec_ref": request.refs["spec"].json(),
                "interpretation_ref": request.refs["interpretation"].json(),
                "adopted_assumption_refs": [ref.json() for ref in request.assumption_refs],
                "condition_refs": [ref.json() for ref in request.condition_refs],
            },
        })
        judgment_names = ("method_judgment",)
    explanations = {
        "answered": "The checked candidate answers the problem within its declared interpretation.",
        "conditional_result": "The checked candidate remains conditional on the recorded premises.",
        "candidate_refuted": "The counterexample refutes this candidate, not the research goal.",
        "inconclusive": "This method attempt has not answered the research problem.",
    }
    return MethodOutcome(
        status, contribution, explanations[contribution], tuple(declarations),
        result_names, tuple(evidence_names), judgment_names, reason,
    )


class Cvc5IntFunctionMethod:
    def describe(self) -> MethodCapability:
        return MethodCapability("cvc5-int-function", "1.4.2+adapter2", FAMILY)

    def ready(self, request: MethodRequest) -> bool:
        return (request.family == FAMILY
                and {"spec", "primitives", "interpretation"} <= request.refs.keys())

    def handle(self, request: MethodRequest) -> MethodOutcome:
        name, parameters, operators = _validate(request)
        spec = request.contents["spec"]
        primitives = request.contents["primitives"]
        deadline = time.monotonic() + request.timeout_ms / 1000
        query: dict[str, Any] = {
            "solver": {"name": "cvc5", "version": cvc5.__version__},
            "spec_ref": request.refs["spec"].json(),
            "primitives_ref": request.refs["primitives"].json(),
            "adopted_assumption_refs": [ref.json() for ref in request.assumption_refs],
            "precondition": spec["precondition"],
            "postcondition": spec["postcondition"],
            "primitives": primitives,
        }
        tm = cvc5.TermManager()
        solver = cvc5.Solver(tm)
        solver.setLogic("LIA")
        solver.setOption("sygus", "true")
        solver.setOption("incremental", "false")
        solver.setOption("tlimit-per", str(request.timeout_ms))
        integer = tm.getIntegerSort()
        boolean = tm.getBooleanSort()
        bound = [tm.mkVar(integer, parameter) for parameter in parameters]
        inputs = [solver.declareSygusVar(parameter, integer) for parameter in parameters]
        int_nt = tm.mkVar(integer, "I")
        bool_nt = tm.mkVar(boolean, "B")
        grammar = solver.mkGrammar(bound, [int_nt, bool_nt])
        grammar.addAnyVariable(int_nt)
        for value in primitives.get("integer_constants", []):
            grammar.addRule(int_nt, tm.mkInteger(value))
        if "ite" in operators:
            grammar.addRule(int_nt, tm.mkTerm(Kind.ITE, bool_nt, int_nt, int_nt))
        grammar.addRule(bool_nt, tm.mkBoolean(True))
        grammar.addRule(bool_nt, tm.mkBoolean(False))
        for op in operators:
            if op in COMPARISONS:
                grammar.addRule(bool_nt, tm.mkTerm(COMPARISONS[op], int_nt, int_nt))
            elif op in {"and", "or"}:
                grammar.addRule(bool_nt, tm.mkTerm(BOOLEANS[op], bool_nt, bool_nt))
            elif op == "not":
                grammar.addRule(bool_nt, tm.mkTerm(Kind.NOT, bool_nt))
        function = solver.synthFun(name, bound, integer, grammar)
        variables = dict(zip(parameters, inputs))
        result = tm.mkTerm(Kind.APPLY_UF, function, *inputs)
        pre = _term(tm, spec["precondition"], variables)
        for assumption in request.assumptions:
            pre = tm.mkTerm(Kind.AND, pre,
                            _term(tm, assumption["expression"], variables))
        post = _term(tm, spec["postcondition"],
                     {**variables, "result": result})
        constraint = tm.mkTerm(Kind.IMPLIES, pre, post)
        solver.addSygusConstraint(constraint)
        query["synthesis_constraint"] = str(constraint)
        synthesis = solver.checkSynth()
        query["synthesis_result"] = str(synthesis)
        if synthesis.hasNoSolution():
            return _outcome(request, "no_solution", "inconclusive", query,
                            reason="no_candidate_in_grammar")
        if synthesis.isUnknown() or not synthesis.hasSolution():
            return _outcome(request, "unknown", "inconclusive", query,
                            reason="synthesis_unknown")
        try:
            expression = _solution_expression(solver.getSynthSolution(function), parameters)
        except ResearchError:
            return _outcome(request, "unknown", "inconclusive", query,
                            reason="unsupported_solution_term")
        if _expression_type(expression, set(parameters)) != "int":
            raise ResearchError("synthesis result has an unsupported type")
        source = _source(name, parameters, expression)
        final_expression = _parse_source(source, name, parameters)

        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return _outcome(request, "unknown", "inconclusive", query,
                            source=source, expression=final_expression,
                            reason="budget_exhausted_before_verification")

        status, verification_query, counterexample = verify_source(
            spec, source, name, parameters, remaining_ms, request.assumptions,
        )
        query["verification"] = verification_query
        if status == "verified":
            contribution = ("conditional_result" if
                            request.condition_refs
                            else "answered")
            return _outcome(request, "verified", contribution, query,
                            source=source, expression=final_expression)
        if status == "refuted":
            return _outcome(request, "refuted", "candidate_refuted", query,
                            source=source, expression=final_expression,
                            counterexample=counterexample)
        return _outcome(request, "unknown", "inconclusive", query,
                        source=source, expression=final_expression,
                        reason="verification_unknown")
