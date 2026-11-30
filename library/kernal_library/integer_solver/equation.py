"""Exact solutions of a polynomial equation in one integer variable."""

from __future__ import annotations

import re
import json
import subprocess
import sys
from typing import Any

import sympy as sp


INTEGER_PATTERN = re.compile(r"(0|-?[1-9][0-9]*)\Z")


def _expression(node: Any, symbol: sp.Symbol) -> sp.Expr:
    if not isinstance(node, dict):
        raise ValueError("equation expression must be an object")
    op = node.get("op")
    if op == "var":
        if node.get("name") != symbol.name:
            raise ValueError("equation refers to another variable")
        return symbol
    if op == "int":
        value = node.get("decimal")
        if not isinstance(value, str) or not INTEGER_PATTERN.fullmatch(value):
            raise ValueError("equation integer must be a decimal string")
        return sp.Integer(value)
    args = node.get("args")
    if not isinstance(args, list) or not args:
        raise ValueError("equation operator needs arguments")
    terms = [_expression(item, symbol) for item in args]
    if op == "add" and len(terms) >= 2:
        return sp.Add(*terms)
    if op == "mul" and len(terms) >= 2:
        return sp.Mul(*terms)
    if op == "sub" and len(terms) == 2:
        return terms[0] - terms[1]
    raise ValueError(f"unsupported equation operator: {op}")


def _solve_exact(spec: dict) -> dict:
    if not isinstance(spec, dict) or spec.get("domain") != "Integers":
        raise ValueError("an integer-domain equation is required")
    if set(spec) - {"domain", "symbol", "lhs", "rhs"}:
        raise ValueError("unrecognized equation field or assumption")
    name = spec.get("symbol")
    if not isinstance(name, str) or not name.isidentifier():
        raise ValueError("equation symbol must be an identifier")
    query = {"solver": "SymPy", "version": sp.__version__, "domain": "Integers"}
    symbol = sp.Symbol(name, integer=True)
    lhs, rhs = (_expression(spec[key], symbol) for key in ("lhs", "rhs"))
    solutions = sp.solveset(sp.Eq(lhs, rhs), symbol, domain=sp.S.Integers)
    query["solution_set"] = str(solutions)
    if solutions is sp.S.EmptySet:
        return {**query, "status": "no_solution", "values": []}
    if not isinstance(solutions, sp.FiniteSet):
        return {**query, "status": "unknown", "reason": "solution_set_not_finite"}
    values = sorted(solutions, key=sp.default_sort_key)
    if not all(x.is_Integer is True and lhs.subs(symbol, x) == rhs.subs(symbol, x) for x in values):
        return {**query, "status": "unknown", "reason": "substitution_failed"}
    return {
        **query,
        "status": "unique" if len(values) == 1 else "multiple",
        "substitution_checked": True,
        "values": [str(x) for x in values],
    }


def solve(spec: dict, timeout_ms: int = 5000) -> dict:
    """Run the symbolic algorithm with a wall-clock budget on either transport."""
    if type(timeout_ms) is not int or timeout_ms < 1:
        raise ValueError("positive equation timeout required")
    try:
        completed = subprocess.run(
            [sys.executable, __file__],
            input=json.dumps(spec),
            capture_output=True,
            text=True,
            timeout=timeout_ms / 1000,
        )
    except subprocess.TimeoutExpired:
        return {
            "solver": "SymPy",
            "version": sp.__version__,
            "status": "unknown",
            "reason": "timeout",
        }
    if completed.returncode:
        raise ValueError(completed.stderr.strip() or "symbolic solver failed")
    return json.loads(completed.stdout)


if __name__ == "__main__":
    try:
        print(json.dumps(_solve_exact(json.load(sys.stdin))))
    except (ValueError, KeyError, TypeError) as error:
        sys.exit(str(error))


def run(inputs, parameters):
    return {"report": solve(**inputs["request"], **parameters)}
