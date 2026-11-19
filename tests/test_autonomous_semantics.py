"""Scientific and search boundaries, using the actual cvc5 checker."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from kernal.composition import (
    check,
    synthesize_graph,
    translated,
    verify_graph,
)


def component(key, arity, body, pre="true", post=None):
    names = ["s" + str(i) for i in range(arity)]
    body_term = translated(body, names)
    body_term["sort"] = "Int"
    return {
        "key": key,
        "arity": arity,
        "body": body_term,
        "pre": translated(pre, names),
        "post": translated(post or ["=", "answer", body], [*names, "answer"]),
        "conditions": [],
    }


def arg(variables, coefficients, offset="0"):
    return {"variables": variables, "coefficients": coefficients, "offset": offset}


def target(post, names=None):
    return {"names": names or ["x"], "domain": "true", "post": post, "parameters": {}}


def absolute(x):
    return ["ite", ["<", x, "0"], ["-", "0", x], x]


class CompositionSemanticsTests(unittest.TestCase):
    def verify(self, graph, providers, specification):
        record = {"method_results": []}
        result = verify_graph(graph, providers, specification, lambda: 10000, record)
        return result, record

    def test_three_component_synthesis_returns_actual_three_stage_dependency(self):
        providers = {"absolute": component("absolute", 1, absolute("s0"))}
        goal = target(
            ["=", "answer", absolute(["-", absolute(["-", absolute("x"), "2"]), "3"])]
        )
        samples = [{"x": str(x)} for x in (-8, -5, -3, -2, -1, 0, 1, 2, 3, 5, 8)]
        graph, evidence = synthesize_graph(
            providers, goal, 1, samples, [], 20000, nodes=3
        )
        self.assertIsNotNone(graph, evidence["result"])
        result, record = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "supported", record)
        self.assertEqual(len(graph["nodes"]), 3)
        used = [
            [
                v
                for v, c in zip(
                    n["arguments"][0]["variables"], n["arguments"][0]["coefficients"]
                )
                if c != "0"
            ]
            for n in graph["nodes"]
        ]
        self.assertIn("n0", used[1])
        self.assertIn("n1", used[2])
        self.assertTrue(
            any(
                r["role"] == "contract_bridge" and r["result"] == "unsat"
                for r in record["method_results"]
            )
        )

    def test_shared_dag_checks_every_edge_and_final_target(self):
        providers = {
            "abs": component("abs", 1, absolute("s0")),
            "add": component("add", 2, ["+", "s0", "s1"]),
        }
        graph = {
            "schema": 1,
            "nodes": [
                {"id": "n0", "provider": "abs", "arguments": [arg(["x"], ["1"])]},
                {
                    "id": "n1",
                    "provider": "abs",
                    "arguments": [arg(["n0", "y"], ["1", "-1"])],
                },
                {
                    "id": "n2",
                    "provider": "add",
                    "arguments": [arg(["n0"], ["1"]), arg(["n1"], ["1"])],
                },
            ],
            "output": {"variable": "n2", "coefficient": "1", "offset": "0"},
        }
        goal = target(
            ["=", "answer", ["+", absolute("x"), absolute(["-", absolute("x"), "y"])]],
            ["x", "y"],
        )
        result, record = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "supported")
        self.assertEqual(len(result["obligations"]), 3)
        damaged = deepcopy(graph)
        damaged["nodes"][2]["arguments"][1]["coefficients"] = ["-1"]
        bad, _ = self.verify(damaged, providers, goal)
        self.assertNotEqual(bad["status"], "supported")

    def test_intermediate_domain_is_not_silently_assumed(self):
        providers = {
            "id": component("id", 1, "s0"),
            "positive": component("positive", 1, "s0", [">=", "s0", "0"]),
        }
        graph = {
            "schema": 1,
            "nodes": [
                {"id": "n0", "provider": "id", "arguments": [arg(["x"], ["1"])]},
                {"id": "n1", "provider": "positive", "arguments": [arg(["n0"], ["1"])]},
            ],
            "output": {"variable": "n1", "coefficient": "1", "offset": "0"},
        }
        goal = target(["=", "answer", "x"])
        result, _ = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "conditional")
        counterexample = check(["not", result["guard"]], ["x"], 10000, {}, "uncovered")
        self.assertEqual(counterexample["result"], "sat")

    def test_guard_has_nonempty_domain_and_does_not_solve_absolute_goal(self):
        providers = {"id": component("id", 1, "s0")}
        graph = {
            "schema": 1,
            "nodes": [{"id": "n0", "provider": "id", "arguments": [arg(["x"], ["1"])]}],
            "output": {"variable": "n0", "coefficient": "1", "offset": "0"},
        }
        goal = target(
            [
                "and",
                [">=", "answer", "0"],
                ["or", ["=", "answer", "x"], ["=", "answer", ["-", "0", "x"]]],
            ]
        )
        result, _ = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "conditional")
        equivalence = ["not", ["=", result["guard"], [">=", "x", "0"]]]
        self.assertEqual(
            check(equivalence, ["x"], 10000, {}, "guard_equivalence")["result"], "unsat"
        )

    def test_coefficients_not_present_in_goal_are_discovered_after_expansion(self):
        providers = {"increment": component("increment", 1, ["+", "s0", "1"])}
        goal = target(["=", ["+", "answer", "answer"], ["+", ["*", "4", "x"], "6"]])
        samples = [{"x": str(x)} for x in (-2, 0, 1, 3)]
        graph, _ = synthesize_graph(providers, goal, 1, samples, [], 10000, nodes=1)
        self.assertIsNone(graph)
        graph, evidence = synthesize_graph(
            providers, goal, 3, samples, [], 10000, nodes=1
        )
        self.assertIsNotNone(graph, evidence["result"])
        result, _ = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "supported")

    def test_coarse_contract_does_not_prove_unpromised_bridge(self):
        providers = {
            "positive": component(
                "positive", 1, "s0", [">=", "s0", "0"], [">=", "answer", "0"]
            )
        }
        graph = {
            "schema": 1,
            "nodes": [
                {"id": "n0", "provider": "positive", "arguments": [arg(["x"], ["1"])]}
            ],
            "output": {"variable": "n0", "coefficient": "1", "offset": "0"},
        }
        goal = {**target(["=", "answer", "x"]), "domain": [">=", "x", "0"]}
        result, _ = self.verify(graph, providers, goal)
        self.assertEqual(result["status"], "contract_gap")

    def test_unknown_reason_text_remains_unknown_not_refutation(self):
        with patch(
            "kernal.composition.math.check",
            return_value={"result": "unknown (TIMEOUT)", "query": "(check-sat)"},
        ):
            record = {}
            result = check("true", ["x"], 10, record, "probe")
        self.assertEqual(result["result"], "unknown")
        self.assertEqual(result["raw_result"], "unknown (TIMEOUT)")
        self.assertEqual(record["method_results"][0]["result"], "unknown")

    def test_empty_domain_does_not_answer_by_vacuity(self):
        providers = {"id": component("id", 1, "s0")}
        graph = {
            "schema": 1,
            "nodes": [{"id": "n0", "provider": "id", "arguments": [arg(["x"], ["1"])]}],
            "output": {"variable": "n0", "coefficient": "1", "offset": "0"},
        }
        result, _ = self.verify(
            graph,
            providers,
            {**target(["=", "answer", "x"]), "domain": ["<", "x", "x"]},
        )
        self.assertEqual(result["status"], "empty_domain")
