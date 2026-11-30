"""Integer solutions must be independently verified in the declared domain."""
import unittest
from unittest.mock import patch

import sympy as sp

from kernal_library.integer_solver.equation import _solve_exact, solve


def integer(value):
    return {"op": "int", "decimal": str(value)}


X = {"op": "var", "name": "x"}


def equation(lhs, rhs):
    return {"symbol": "x", "domain": "Integers", "lhs": lhs, "rhs": rhs}


class EquationTests(unittest.TestCase):
    def test_exact_single_or_multiple_solutions(self):
        value = -(10**150+1)
        result = solve(equation(X, integer(value)))
        self.assertEqual(result["values"], [str(value)])
        self.assertTrue(result["substitution_checked"])
        result = solve(equation({"op": "mul", "args": [X, X]}, integer(1)))
        self.assertEqual((result["status"], result["values"]), ("multiple", ["-1", "1"]))

    def test_empty_all_integers_and_inconclusive_solver(self):
        result = solve(equation({"op": "mul", "args": [integer(2), X]}, integer(1)))
        self.assertEqual(result["status"], "no_solution")
        self.assertEqual(solve(equation(X, X))["status"], "unknown")
        self.assertEqual(solve(equation(X, integer(0)), timeout_ms=1)["reason"], "timeout")

    def test_rechecks_proposed_values(self):
        for wrong in (sp.Integer(4), sp.Rational(1, 2)):
            with patch("kernal_library.integer_solver.equation.sp.solveset", return_value=sp.FiniteSet(wrong)):
                self.assertEqual(_solve_exact(equation(X, integer(3)))["reason"], "substitution_failed")

    def test_unsupported_conditions_and_malformed_expressions(self):
        for spec in (dict(equation(X, integer(0)), assumptions=["positive"]),
                     equation({"op": "var", "name": "y"}, integer(0)),
                     dict(equation(X, integer(0)), domain="Reals"),
                     equation(X, integer("02")), equation(X, integer("٠")),
                     equation(X, integer("-0"))):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                solve(spec)
