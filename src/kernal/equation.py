"""A local, single-variable integer-equation research method."""

from __future__ import annotations

import re
import signal
import time
from contextlib import contextmanager
from typing import Any, Iterator

import sympy as sp

from .methods import MethodCapability, MethodOutcome, MethodRequest
from .state import ResearchError


FAMILY = "integer_equation_v1"
INTEGER_PATTERN = re.compile(r"-?(0|[1-9][0-9]*)\Z")


def _expression(node: Any, symbol: sp.Symbol) -> sp.Expr:
    if not isinstance(node, dict):
        raise ResearchError("equation expression must be an object")
    op = node.get("op")
    if op == "var":
        if node.get("name") != symbol.name:
            raise ResearchError("equation refers to another variable")
        return symbol
    if op == "int":
        value = node.get("decimal")
        if not isinstance(value, str) or not INTEGER_PATTERN.fullmatch(value):
            raise ResearchError("equation integer must be a decimal string")
        return sp.Integer(value)
    args = node.get("args")
    if not isinstance(args, list) or not args:
        raise ResearchError("equation operator needs arguments")
    terms = [_expression(item, symbol) for item in args]
    if op == "add" and len(terms) >= 2:
        return sp.Add(*terms)
    if op == "mul" and len(terms) >= 2:
        return sp.Mul(*terms)
    if op == "sub" and len(terms) == 2:
        return terms[0] - terms[1]
    raise ResearchError(f"unsupported equation operator: {op}")


@contextmanager
def _time_limit(milliseconds: int) -> Iterator[None]:
    if type(milliseconds) is not int or milliseconds < 1:
        raise ResearchError("equation method budget must be a positive integer")

    def expired(_signum: int, _frame: Any) -> None:
        raise TimeoutError("symbolic solve exceeded the method budget")

    previous_handler = signal.signal(signal.SIGALRM, expired)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, milliseconds / 1000)
    started = time.monotonic()
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)
        if previous_timer[0] > 0:
            remaining = max(previous_timer[0] - (time.monotonic() - started), 0.000001)
            signal.setitimer(signal.ITIMER_REAL, remaining, previous_timer[1])


class SympyIntegerEquationMethod:
    def describe(self) -> MethodCapability:
        return MethodCapability("sympy-integer-equation", "1.14.0+adapter2", FAMILY)

    def ready(self, request: MethodRequest) -> bool:
        return request.family == FAMILY and {"spec", "interpretation"} <= request.refs.keys()

    def handle(self, request: MethodRequest) -> MethodOutcome:
        spec = request.contents.get("spec")
        if (not isinstance(spec, dict) or spec.get("family") != FAMILY
                or spec.get("domain") != "Integers"):
            raise ResearchError("equation method requires an integer equation spec")
        name = spec.get("symbol")
        if not isinstance(name, str) or not name.isidentifier():
            raise ResearchError("equation symbol must be an identifier")
        query = {
            "solver": {"name": "SymPy", "version": sp.__version__},
            "spec_ref": request.refs["spec"].json(),
            "symbol": name, "domain": "Integers",
            "lhs": spec.get("lhs"), "rhs": spec.get("rhs"),
            "assumption_refs": [ref.json() for ref in request.assumption_refs],
            "condition_refs": [ref.json() for ref in request.condition_refs],
        }
        if request.assumption_refs or request.assumptions:
            return self._outcome(request, "unknown", "inconclusive", query,
                                 reason="unsupported_equation_assumptions")
        try:
            with _time_limit(request.timeout_ms):
                symbol = sp.Symbol(name, integer=True)
                lhs = _expression(spec.get("lhs"), symbol)
                rhs = _expression(spec.get("rhs"), symbol)
                solutions = sp.solveset(sp.Eq(lhs, rhs), symbol, domain=sp.S.Integers)
                query["solution_set"] = str(solutions)
                query["solution_set_type"] = type(solutions).__name__
                if solutions is sp.S.EmptySet:
                    return self._outcome(request, "no_solution", "inconclusive", query,
                                         reason="no_solution_in_declared_domain")
                if not isinstance(solutions, sp.FiniteSet):
                    return self._outcome(request, "unknown", "inconclusive", query,
                                         reason="solution_set_not_finite")
                values = sorted(solutions, key=sp.default_sort_key)
                if any(value.is_Integer is not True for value in values):
                    return self._outcome(request, "unknown", "inconclusive", query,
                                         reason="solution_not_confirmed_integer")
                verified = all(
                    sp.simplify(lhs.subs(symbol, value) - rhs.subs(symbol, value)) == 0
                    for value in values
                )
                query["substitution_checked"] = verified
                if not verified:
                    return self._outcome(request, "unknown", "inconclusive", query,
                                         reason="solution_failed_substitution")
                encoded = [{"kind": "math_integer", "decimal": str(value)}
                           for value in values]
                if len(values) != 1:
                    return self._outcome(request, "multiple", "inconclusive", query,
                                         values=encoded, reason="multiple_integer_solutions")
                effect = "conditional_result" if request.condition_refs else "answered"
                return self._outcome(request, "solved", effect, query, values=encoded)
        except TimeoutError:
            return self._outcome(request, "unknown", "inconclusive", query,
                                 reason="method_timeout")

    def _outcome(
        self, request: MethodRequest, status: str, contribution: str,
        query: dict[str, Any], *, values: list[dict[str, str]] | None = None,
        reason: str | None = None,
    ) -> MethodOutcome:
        declarations: list[dict[str, Any]] = [
            {"local_id": "equation_query", "kind": "evidence",
             "content": {"role": "symbolic_query", "query": query}},
        ]
        result_names: tuple[str, ...] = ()
        judgment_names: tuple[str, ...] = ()
        if values is not None:
            declarations.append({
                "local_id": "equation_solution", "kind": "knowledge",
                "content": {"family": "integer_equation_solution_v1",
                            "equation_ref": request.refs["spec"].json(),
                            "symbol": request.contents["spec"]["symbol"],
                            "domain": "Integers", "values": values},
            })
            result_names = ("equation_solution",)
        if status == "solved":
            declarations.append({
                "local_id": "equation_judgment", "kind": "judgment",
                "target_ref": {"local_id": "equation_solution"},
                "assessment": "unique_integer_solution",
                "claim": "The unique integer solution was substituted into the declared equation.",
                "basis_refs": [{"local_id": "equation_query"}],
                "content": {"equation_ref": request.refs["spec"].json(),
                            "interpretation_ref": request.refs["interpretation"].json(),
                            "condition_refs": [ref.json() for ref in request.condition_refs]},
            })
            judgment_names = ("equation_judgment",)
        explanation = {
            "answered": "A unique integer solution answers the equation problem within its declared interpretation.",
            "conditional_result": "The unique integer solution remains conditional on the recorded premises.",
            "inconclusive": "The equation method has not established a unique integer solution for this problem.",
        }[contribution]
        return MethodOutcome(status, contribution, explanation,
                             tuple(declarations), result_names,
                             ("equation_query",), judgment_names, reason)
