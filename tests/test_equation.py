from __future__ import annotations

import signal
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

import sympy as sp

from kernal.equation import FAMILY, SympyIntegerEquationMethod
from kernal.methods import MethodRequest
from kernal.state import Ref, ResearchError


def integer(value: str) -> dict:
    return {"op": "int", "decimal": value}


def equation_request(lhs: dict | None = None, rhs: dict | None = None) -> MethodRequest:
    symbol = {"op": "var", "name": "h"}
    return MethodRequest(
        problem_ref=Ref("problem", 1), family=FAMILY,
        refs={"spec": Ref("equation", 1), "interpretation": Ref("interpretation", 1)},
        contents={"spec": {
            "family": FAMILY, "symbol": "h", "domain": "Integers",
            "lhs": lhs if lhs is not None else {
                "op": "add", "args": [symbol, integer("3")],
            },
            "rhs": rhs if rhs is not None else integer("10"),
        }},
        assumption_refs=(), assumptions=(), condition_refs=(),
        child_results={}, child_judgments={}, timeout_ms=3000,
    )


def declarations(outcome) -> dict:
    return {item["local_id"]: item for item in outcome.declarations}


class IntegerEquationTests(unittest.TestCase):
    def setUp(self):
        self.method = SympyIntegerEquationMethod()

    def test_unique_integer_is_checked_and_separate_judgment_is_returned(self):
        request = equation_request()
        result = self.method.handle(request)
        records = declarations(result)
        self.assertEqual((result.status, result.contribution), ("solved", "answered"))
        self.assertEqual(records["equation_solution"]["content"]["values"],
                         [{"kind": "math_integer", "decimal": "7"}])
        query = records["equation_query"]["content"]["query"]
        self.assertEqual(query["solution_set"], "{7}")
        self.assertEqual(query["solver"]["version"], sp.__version__)
        self.assertTrue(query["substitution_checked"])
        judgment = records["equation_judgment"]
        self.assertEqual(judgment["target_ref"], {"local_id": "equation_solution"})
        self.assertEqual(judgment["assessment"], "unique_integer_solution")
        self.assertEqual(judgment["content"]["interpretation_ref"],
                         request.refs["interpretation"].json())

    def test_unique_negative_large_integer_remains_exact(self):
        value = "-" + "9" * 150
        request = equation_request({"op": "var", "name": "h"}, integer(value))
        result = self.method.handle(request)
        self.assertEqual(result.contribution, "answered")
        self.assertEqual(declarations(result)["equation_solution"]["content"]["values"],
                         [{"kind": "math_integer", "decimal": value}])

    def test_multiple_solutions_are_preserved_without_unique_judgment(self):
        h = {"op": "var", "name": "h"}
        request = equation_request({"op": "mul", "args": [h, h]}, integer("1"))
        result = self.method.handle(request)
        self.assertEqual((result.status, result.contribution), ("multiple", "inconclusive"))
        self.assertEqual(result.reason, "multiple_integer_solutions")
        self.assertEqual(declarations(result)["equation_solution"]["content"]["values"],
                         [{"kind": "math_integer", "decimal": "-1"},
                          {"kind": "math_integer", "decimal": "1"}])
        self.assertEqual(result.judgment_names, ())

    def test_no_solution_in_integer_domain_keeps_problem_unanswered(self):
        request = equation_request(
            {"op": "mul", "args": [integer("2"), {"op": "var", "name": "h"}]},
            integer("1"),
        )
        result = self.method.handle(request)
        self.assertEqual((result.status, result.contribution), ("no_solution", "inconclusive"))
        self.assertEqual(result.result_names, ())
        self.assertEqual(result.judgment_names, ())
        self.assertEqual(declarations(result)["equation_query"]["content"]["query"]
                         ["solution_set"], "EmptySet")

    def test_infinite_solution_set_is_not_a_unique_boundary(self):
        h = {"op": "var", "name": "h"}
        result = self.method.handle(equation_request(h, h))
        self.assertEqual(result.reason, "solution_set_not_finite")
        self.assertEqual(result.contribution, "inconclusive")
        self.assertEqual(result.judgment_names, ())

    def test_conditions_preserve_conditional_solution_without_answer(self):
        condition = Ref("mapping-premise", 2)
        request = replace(equation_request(), condition_refs=(condition,))
        result = self.method.handle(request)
        self.assertEqual((result.status, result.contribution), ("solved", "conditional_result"))
        records = declarations(result)
        self.assertEqual(records["equation_judgment"]["content"]["condition_refs"],
                         [condition.json()])
        self.assertEqual(records["equation_query"]["content"]["query"]["condition_refs"],
                         [condition.json()])

    def test_unsupported_assumptions_are_not_silently_ignored(self):
        premise = Ref("adopted-premise", 1)
        request = replace(equation_request(), assumption_refs=(premise,),
                          assumptions=({"statement": "h < 0"},), condition_refs=(premise,))
        with patch("kernal.equation.sp.solveset") as solve:
            result = self.method.handle(request)
        solve.assert_not_called()
        self.assertEqual((result.status, result.contribution), ("unknown", "inconclusive"))
        self.assertEqual(result.reason, "unsupported_equation_assumptions")
        self.assertEqual(result.result_names, ())
        self.assertEqual(declarations(result)["equation_query"]["content"]["query"]
                         ["assumption_refs"], [premise.json()])

    def test_condition_set_preserves_unknown_instead_of_no_solution(self):
        symbol = sp.Symbol("h", integer=True)
        unresolved = sp.ConditionSet(symbol, sp.Eq(sp.sin(symbol), 0), sp.S.Integers)
        with patch("kernal.equation.sp.solveset", return_value=unresolved):
            result = self.method.handle(equation_request())
        self.assertEqual((result.status, result.contribution), ("unknown", "inconclusive"))
        query = declarations(result)["equation_query"]["content"]["query"]
        self.assertEqual(query["solution_set_type"], "ConditionSet")
        self.assertEqual(query["solution_set"], str(unresolved))
        self.assertEqual(result.judgment_names, ())

    def test_noninteger_returned_by_solver_cannot_be_promoted(self):
        with patch("kernal.equation.sp.solveset", return_value=sp.FiniteSet(sp.Rational(1, 2))):
            result = self.method.handle(equation_request())
        self.assertEqual(result.reason, "solution_not_confirmed_integer")
        self.assertEqual(result.judgment_names, ())
        self.assertEqual(result.result_names, ())

    def test_incorrect_solver_candidate_fails_substitution(self):
        with patch("kernal.equation.sp.solveset", return_value=sp.FiniteSet(8)):
            result = self.method.handle(equation_request())
        self.assertEqual(result.reason, "solution_failed_substitution")
        self.assertFalse(declarations(result)["equation_query"]["content"]["query"]
                         ["substitution_checked"])
        self.assertEqual(result.judgment_names, ())
        self.assertEqual(result.result_names, ())

    def test_timeout_is_handled_during_parsing_solving_and_substitution(self):
        for operation in ("_expression", "sp.solveset", "sp.simplify"):
            with self.subTest(operation=operation):
                with patch("kernal.equation." + operation, side_effect=TimeoutError):
                    result = self.method.handle(equation_request())
                self.assertEqual(result.reason, "method_timeout")
                self.assertEqual((result.status, result.contribution), ("unknown", "inconclusive"))
                self.assertEqual(result.judgment_names, ())

    def test_alarm_interrupts_solve_and_restores_handler(self):
        previous = signal.getsignal(signal.SIGALRM)
        with patch("kernal.equation.sp.solveset", side_effect=lambda *a, **k: time.sleep(1)):
            result = self.method.handle(replace(equation_request(), timeout_ms=20))
        self.assertEqual(result.reason, "method_timeout")
        self.assertIs(signal.getsignal(signal.SIGALRM), previous)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))

    def test_integer_encoding_rejects_noncanonical_and_non_ascii_values(self):
        for value in ("--1", "-", "", "+1", "01", "1.0", "١", 1, True):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ResearchError, "decimal string"):
                    self.method.handle(equation_request(rhs=integer(value)))

    def test_only_declared_symbol_and_supported_operations_are_accepted(self):
        invalid = [
            {"op": "var", "name": "other"},
            {"op": "div", "args": [integer("1"), integer("2")]},
            {"op": "add", "args": [integer("1")]},
        ]
        for node in invalid:
            with self.subTest(node=node):
                with self.assertRaises(ResearchError):
                    self.method.handle(equation_request(lhs=node))

    def test_only_declared_integer_domain_is_accepted(self):
        request = equation_request()
        request.contents["spec"]["domain"] = "Reals"
        with self.assertRaisesRegex(ResearchError, "integer equation spec"):
            self.method.handle(request)


if __name__ == "__main__":
    unittest.main()
