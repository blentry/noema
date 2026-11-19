from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.equation import SympyIntegerEquationMethod
from kernal.int_function import Cvc5IntFunctionMethod
from kernal.organization import EquationBoundFunctionMethod
from kernal.state import ResearchCore, ResearchError
from kernal.transfer import IntegerFunctionInstantiationMethod


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 15000}


def scientific_request(case="clamp"):
    return json.loads((EXAMPLES / f"organized_{case}.json").read_text())


def declaration(request, name):
    return next(item for item in request["declarations"] if item["local_id"] == name)


def methods():
    return (EquationBoundFunctionMethod(), Cvc5IntFunctionMethod(),
            SympyIntegerEquationMethod(), IntegerFunctionInstantiationMethod())


class OrganizedResearchTests(unittest.TestCase):
    def make_core(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        core = ResearchCore(temporary.name, methods=methods())
        self.addCleanup(core.close)
        return core

    def advance(self, core, submitted, budget=BUDGET):
        return core.advance({"study_ref": submitted["study_ref"], "budget": budget})

    def content(self, core, ref):
        return core.inspect({"ref": ref})["content"]

    def query(self, core, result):
        return next(self.content(core, ref)["query"] for ref in result["evidence_refs"]
                    if "query" in self.content(core, ref))

    def test_both_scientific_inputs_use_one_organization_and_four_steps(self):
        for case in ("clamp", "floor"):
            with self.subTest(case=case):
                core = self.make_core()
                request = scientific_request(case)
                self.assertFalse(any(item["kind"] in {"problem", "process_link"}
                                     for item in request["declarations"]))
                submitted = core.submit(request)
                self.assertEqual(len(submitted["problem_refs"]), 1)
                root = submitted["problem_refs"][0]
                original = self.content(core, root)
                with patch("kernal.int_function.cvc5.Solver", side_effect=AssertionError("organization must not solve")), \
                        patch("kernal.equation.sp.solveset", side_effect=AssertionError("organization must not solve")):
                    organized = self.advance(core, submitted)
                self.assertEqual(organized["problem_changes"][0]["effect"], "decomposed")
                self.assertEqual(organized["problem_changes"][0]["problem_ref"], root)
                self.assertEqual(len(organized["created_problem_refs"]), 2)
                self.assertEqual(len(organized["continuation_refs"]), 1)
                self.assertEqual(organized["result_refs"], [])
                self.assertEqual(organized["judgment_refs"], [])
                for ref in organized["created_problem_refs"]:
                    self.assertEqual(self.content(core, ref)["method_input"]["assumption_refs"], [])
                children = [self.advance(core, submitted), self.advance(core, submitted)]
                self.assertEqual([step["problem_changes"][0]["problem_ref"] for step in children],
                                 organized["created_problem_refs"])
                self.assertEqual(children[-1]["open_problem_refs"], [root])
                finished = self.advance(core, submitted)
                self.assertEqual(finished["problem_changes"][0]["problem_ref"], root)
                self.assertEqual(finished["problem_changes"][0]["effect"], "answered")
                self.assertEqual(finished["open_problem_refs"], [])
                self.assertEqual(self.content(core, root), original)
                self.assertEqual(finished["created_problem_refs"], [])
                self.assertEqual(finished["continuation_refs"], [])
                query = self.query(core, finished)
                self.assertEqual(query["applicability"]["result"], "unsat")
                self.assertEqual(query["verification"]["result"], "unsat")
                source = self.content(core, finished["result_refs"][0])["source"]
                self.assertEqual(query["verification"]["source"], source)
                attempt = self.content(core, finished["attempt_refs"][0])
                self.assertIn(organized["continuation_refs"][0], attempt["input_refs"])
                namespace = {}
                exec(source, namespace)
                for value in (-10**70, -3, 0, 3, 5, 7, 10**70):
                    if case == "clamp":
                        self.assertEqual(namespace["clamp_instance"](value), max(3, min(value, 7)))
                    else:
                        self.assertEqual(namespace["floor_instance"](value), max(value, -3))
                old = core.inspect({"ref": submitted["state_ref"]})
                self.assertEqual(old["open_problem_refs"], [root])
                self.assertEqual(len(old["research_overview"]["problems"]), 1)
                self.assertIsNone(old["research_overview"]["problems"][0]["continuation_ref"])
                current = core.inspect({"ref": submitted["study_ref"]})["research_overview"]
                self.assertEqual(current["root_problem_refs"], [root])
                self.assertTrue(all(item["status"] == "answered" for item in current["problems"]))
                repeated = self.advance(core, submitted)
                self.assertEqual(repeated["state_ref"], finished["state_ref"])

    def test_restart_larger_budget_and_unrelated_material_do_not_duplicate_route(self):
        with tempfile.TemporaryDirectory() as directory:
            with ResearchCore(directory, methods=methods()) as core:
                submitted = core.submit(scientific_request())
                organized = self.advance(core, submitted)
            with ResearchCore(directory, methods=methods()) as core:
                core.submit({"study_ref": submitted["study_ref"], "declarations": [{
                    "local_id": "unrelated", "kind": "knowledge", "content": {"note": "unrelated"},
                }]})
                for _ in range(3):
                    result = self.advance(core, submitted, {**BUDGET, "method_timeout_ms": 16000})
                    self.assertEqual(result["created_problem_refs"], [])
                    self.assertEqual(result["continuation_refs"], [])
                self.assertEqual(result["open_problem_refs"], [])
                overview = core.inspect({"ref": submitted["study_ref"]})["research_overview"]
                self.assertEqual(len(overview["problems"]), 3)
                root = next(item for item in overview["problems"]
                            if item["problem_ref"] == submitted["problem_refs"][0])
                self.assertEqual(root["continuation_ref"], organized["continuation_refs"][0])

    def test_root_conditions_and_adopted_assumptions_do_not_leak_into_child_queries(self):
        for adopted in (False, True):
            with self.subTest(adopted=adopted):
                request = scientific_request()
                request["declarations"].append({
                    "local_id": "premise", "kind": "assumption", "content": {
                        "family": "int_boolean_v1", "expression": {"op": "gt", "args": [
                            {"op": "var", "name": "x"}, {"op": "int", "decimal": "0"},
                        ]},
                    },
                })
                if adopted:
                    request["root_input"]["assumption_refs"] = [{"local_id": "premise"}]
                else:
                    declaration(request, "interpretation")["condition_refs"] = [{"local_id": "premise"}]
                core = self.make_core()
                submitted = core.submit(request)
                organized = self.advance(core, submitted)
                for ref in organized["created_problem_refs"]:
                    self.assertEqual(self.content(core, ref)["method_input"]["assumption_refs"], [])
                function, equation = self.advance(core, submitted), self.advance(core, submitted)
                self.assertEqual(self.query(core, function)["adopted_assumption_refs"], [])
                self.assertEqual(self.query(core, equation)["assumption_refs"], [])
                result = self.advance(core, submitted)
                self.assertEqual(result["problem_changes"][0]["effect"], "conditional_result")
                self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
                judgment = self.content(core, result["judgment_refs"][0])
                self.assertIn(submitted["local_refs"]["premise"], judgment["payload"]["condition_refs"])

    def test_invalid_scientific_binding_publishes_no_partial_route(self):
        for change in ("symbol", "parameter", "fixed", "signature", "equation"):
            with self.subTest(change=change):
                request = scientific_request()
                binding = declaration(request, "binding")["content"]
                if change == "symbol":
                    binding["equation_symbol"] = "unrelated"
                elif change == "parameter":
                    binding["solution_parameter"] = "absent"
                elif change == "fixed":
                    binding["fixed_bindings"]["lo"] = {"kind": "math_integer", "decimal": "1.5"}
                elif change == "signature":
                    declaration(request, "spec")["content"]["parameters"].append("free")
                else:
                    declaration(request, "equation_spec")["content"]["lhs"] = {"op": "unsupported", "args": []}
                core = self.make_core()
                submitted = core.submit(request)
                before = core.inspect({"ref": submitted["state_ref"]})
                with self.assertRaises(ResearchError):
                    self.advance(core, submitted)
                self.assertEqual(core.inspect({"ref": submitted["study_ref"]})["state_ref"],
                                 submitted["state_ref"])
                self.assertEqual(core.inspect({"ref": submitted["state_ref"]}), before)

    def test_changed_names_parameters_and_threshold_reuse_the_organization(self):
        request = scientific_request("floor")

        def renamed(value):
            if isinstance(value, dict):
                return {key: renamed(item) for key, item in value.items()}
            if isinstance(value, list):
                return [renamed(item) for item in value]
            return {"x": "value", "t": "limit", "q": "bound", "-3": "-7", "-6": "-14"}.get(value, value)

        for item in request["declarations"]:
            if item["local_id"] in {"function_spec", "spec", "equation_spec", "binding"}:
                item["content"] = renamed(item["content"])
        declaration(request, "function_spec")["content"]["name"] = "generic_minimum"
        declaration(request, "spec")["content"]["name"] = "specialized_minimum"
        core = self.make_core()
        submitted = core.submit(request)
        for _ in range(4):
            result = self.advance(core, submitted)
        self.assertEqual(result["open_problem_refs"], [])
        namespace = {}
        exec(self.content(core, result["result_refs"][0])["source"], namespace)
        self.assertEqual(namespace["specialized_minimum"](-20), -7)
        self.assertEqual(namespace["specialized_minimum"](9), 9)

    def test_unsolved_equation_keeps_root_waiting_without_reorganization(self):
        for multiple in (True, False):
            with self.subTest(multiple=multiple):
                request = scientific_request()
                equation = declaration(request, "equation_spec")["content"]
                h = {"op": "var", "name": "h"}
                equation["lhs"] = {"op": "mul", "args": [h if multiple else {"op": "int", "decimal": "2"}, h]}
                equation["rhs"] = {"op": "int", "decimal": "1"}
                core = self.make_core()
                submitted = core.submit(request)
                self.advance(core, submitted)
                function = self.advance(core, submitted)
                failed = self.advance(core, submitted)
                self.assertEqual(function["problem_changes"][0]["effect"], "answered")
                self.assertEqual(failed["problem_changes"][0]["effect"], "inconclusive")
                repeated = self.advance(core, submitted)
                self.assertEqual(repeated["state_ref"], failed["state_ref"])
                self.assertEqual(repeated["created_problem_refs"], [])
                overview = core.inspect({"ref": submitted["study_ref"]})["research_overview"]
                root = next(item for item in overview["problems"] if item["problem_ref"] == submitted["problem_refs"][0])
                self.assertEqual(root["waiting_on_problem_refs"], [failed["problem_changes"][0]["problem_ref"]])

    def test_source_domain_and_root_property_failures_have_distinct_meanings(self):
        for source_domain in (True, False):
            with self.subTest(source_domain=source_domain):
                request = scientific_request()
                if source_domain:
                    declaration(request, "binding")["content"]["fixed_bindings"]["lo"]["decimal"] = "8"
                else:
                    declaration(request, "spec")["content"]["postcondition"] = {
                        "op": "eq", "args": [{"op": "var", "name": "result"},
                                                {"op": "int", "decimal": "42"}],
                    }
                core = self.make_core()
                submitted = core.submit(request)
                for _ in range(4):
                    result = self.advance(core, submitted)
                self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
                if source_domain:
                    self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
                    self.assertEqual(result["judgment_refs"], [])
                    self.assertEqual(self.query(core, result)["applicability"]["result"], "sat")
                else:
                    self.assertEqual(result["problem_changes"][0]["effect"], "candidate_refuted")
                    self.assertEqual(self.query(core, result)["verification"]["result"], "sat")

    def test_unknown_root_check_keeps_candidate_and_continuation(self):
        core = self.make_core()
        submitted = core.submit(scientific_request())
        organized = self.advance(core, submitted)
        self.advance(core, submitted)
        self.advance(core, submitted)
        with patch("kernal.transfer.verify_source", side_effect=[
            ("verified", {"result": "unsat"}, None),
            ("unknown", {"result": "unknown"}, None),
        ]):
            result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
        self.assertEqual(len(result["result_refs"]), 1)
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertIn(organized["continuation_refs"][0],
                      self.content(core, result["attempt_refs"][0])["input_refs"])


if __name__ == "__main__":
    unittest.main()
