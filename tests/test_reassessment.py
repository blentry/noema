from __future__ import annotations

import tempfile
import unittest
from copy import deepcopy
from unittest.mock import patch

from kernal.int_function import Cvc5IntFunctionMethod
from kernal.reassessment import _check_formula
from kernal.state import ResearchCore

from reassessment_fixtures import advance, candidate, claim, declaration, methods, request


class IntegerConditionReassessmentTests(unittest.TestCase):
    def make_core(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        core = ResearchCore(temporary.name, methods=methods())
        self.addCleanup(core.close)
        return core

    def content(self, core, ref):
        return core.inspect({"ref": ref})["content"]

    def test_two_batches_reuse_one_candidate_in_both_research_paths(self):
        for case in ("identity", "organized_clamp"):
            with self.subTest(case=case):
                core = self.make_core()
                submitted, initial = candidate(core, case)
                self.assertEqual(initial["problem_changes"][0]["effect"], "conditional_result")
                original_candidate = initial["result_refs"][0]
                original_judgment = initial["judgment_refs"][0]
                old_source = self.content(core, original_candidate)
                old_judgment = self.content(core, original_judgment)
                old_root = self.content(core, submitted["problem_refs"][0])
                before = core.inspect({"ref": initial["state_ref"]})
                added = claim(core, submitted, "upper_condition")
                self.assertEqual(len(added["condition_claim_refs"]), 1)
                with patch("kernal.reassessment.verify_source", side_effect=AssertionError("partial support must not check source")):
                    partial = advance(core, submitted)
                self.assertEqual(partial["result_refs"], [original_candidate])
                self.assertEqual(partial["open_problem_refs"], submitted["problem_refs"])
                first_support = next(ref for ref in partial["judgment_refs"]
                                     if self.content(core, ref)["assessment"] == "supports_condition_on_root_domain")
                self.assertEqual(core.inspect({"ref": first_support})["target_ref"],
                                 submitted["local_refs"]["upper_condition"])
                duplicate = claim(core, submitted, "upper_condition")
                self.assertEqual(duplicate["state_ref"], partial["state_ref"])
                self.assertEqual(duplicate["condition_claim_refs"], added["condition_claim_refs"])
                self.assertEqual(advance(core, submitted)["state_ref"], partial["state_ref"])
                claim(core, submitted, "lower_condition")
                with patch("kernal.reassessment._check_formula", wraps=_check_formula) as check:
                    with patch("kernal.int_function.Cvc5IntFunctionMethod.handle", side_effect=AssertionError("must not synthesize again")), \
                            patch("kernal.equation.SympyIntegerEquationMethod.handle", side_effect=AssertionError("must not solve children again")):
                        finished = advance(core, submitted)
                self.assertEqual(check.call_count, 1, "cached domain and first condition must be reused")
                self.assertEqual(finished["result_refs"], [original_candidate])
                self.assertEqual(finished["open_problem_refs"], [])
                fresh = next(ref for ref in finished["judgment_refs"]
                             if self.content(core, ref)["payload"].get("role") == "candidate_reassessment")
                judgment = core.inspect({"ref": fresh})
                self.assertNotEqual(fresh, original_judgment)
                self.assertEqual(judgment["target_ref"], original_candidate)
                self.assertIn(original_judgment, judgment["evidence_refs"])
                self.assertIn(first_support, judgment["evidence_refs"])
                queries = [self.content(core, ref) for ref in finished["evidence_refs"]]
                final = next(item["query"] for item in queries if item["role"] == "root_reassessment_query")
                self.assertEqual(final["result"], "unsat")
                self.assertEqual(final["adopted_assumptions"], [])
                self.assertEqual(final["source"], old_source["source"])
                self.assertEqual(self.content(core, original_candidate), old_source)
                self.assertEqual(self.content(core, original_judgment), old_judgment)
                self.assertEqual(self.content(core, submitted["problem_refs"][0]), old_root)
                self.assertEqual(core.inspect({"ref": initial["state_ref"]}), before)
                self.assertEqual(advance(core, submitted)["state_ref"], finished["state_ref"])

    def test_condition_counterexample_does_not_refute_candidate_or_adopt_assumption(self):
        value = request()
        declaration(value, "spec")["content"]["precondition"] = {"op": "bool", "value": True}
        declaration(value, "upper_condition")["content"]["expression"] = {
            "op": "ge", "args": [{"op": "var", "name": "x"}, {"op": "int", "decimal": "0"}],
        }
        core = self.make_core()
        submitted, initial = candidate(core, value=value)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment.verify_source", side_effect=AssertionError("a refuted condition cannot reach source check")):
            result = advance(core, submitted)
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertTrue(result["judgment_refs"])
        for ref in result["judgment_refs"]:
            self.assertEqual(self.content(core, ref)["assessment"], "condition_not_valid_on_root_domain")
            self.assertNotEqual(core.inspect({"ref": ref})["target_ref"], initial["result_refs"][0])
        query = next(self.content(core, ref) for ref in result["evidence_refs"]
                     if self.content(core, ref).get("condition_ref") == submitted["local_refs"]["upper_condition"])
        self.assertEqual(query["result"], "sat")
        self.assertLess(int(query["counterexample"]["x"]["decimal"]), 0)

    def test_empty_domain_is_not_successful_support(self):
        value = request()
        x = {"op": "var", "name": "x"}
        declaration(value, "spec")["content"]["precondition"] = {"op": "and", "args": [
            {"op": "gt", "args": [x, {"op": "int", "decimal": "5"}]},
            {"op": "lt", "args": [x, {"op": "int", "decimal": "0"}]},
        ]}
        core = self.make_core()
        submitted, initial = candidate(core, value=value)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment.verify_source", side_effect=AssertionError("empty domain cannot answer")):
            result = advance(core, submitted)
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(self.content(core, result["attempt_refs"][0])["reason"], "empty_root_domain")
        self.assertEqual(result["result_refs"], initial["result_refs"])

    def test_mixed_support_and_unknown_are_kept_and_higher_budget_resumes(self):
        core = self.make_core()
        submitted, initial = candidate(core)
        claim(core, submitted, "upper_condition", "lower_condition")

        def sometimes_unknown(spec, timeout, condition=None):
            if condition and condition["op"] == "ge":
                return {"result": "unknown", "reason": "injected_unknown", "condition": condition,
                        "precondition": spec["precondition"]}
            return _check_formula(spec, timeout, condition)

        with patch("kernal.reassessment._check_formula", side_effect=sometimes_unknown), \
                patch("kernal.reassessment.verify_source", side_effect=AssertionError("partial conditions must wait")):
            partial = advance(core, submitted)
        self.assertEqual(len(partial["judgment_refs"]), 1)
        self.assertEqual(self.content(core, partial["judgment_refs"][0])["assessment"], "supports_condition_on_root_domain")
        self.assertEqual(advance(core, submitted)["state_ref"], partial["state_ref"])
        self.assertEqual(advance(core, submitted, 14000)["state_ref"], partial["state_ref"])
        with patch("kernal.reassessment._check_formula", wraps=_check_formula) as check:
            result = advance(core, submitted, 16000)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["open_problem_refs"], [])

    def test_supported_conditions_survive_unknown_final_check(self):
        core = self.make_core()
        submitted, initial = candidate(core)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment.verify_source", return_value=("unknown", {"result": "unknown"}, None)):
            partial = advance(core, submitted)
        self.assertEqual(len(partial["judgment_refs"]), 2)
        self.assertEqual(partial["open_problem_refs"], submitted["problem_refs"])
        self.assertEqual(advance(core, submitted)["state_ref"], partial["state_ref"])
        with patch("kernal.reassessment._check_formula", side_effect=AssertionError("established support must be reused")):
            result = advance(core, submitted, 16000)
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["open_problem_refs"], [])

    def test_mixed_positive_and_refutation_preserve_partial_support(self):
        value = request()
        declaration(value, "lower_condition")["content"]["expression"] = {
            "op": "lt", "args": [{"op": "var", "name": "x"}, {"op": "int", "decimal": "2"}],
        }
        core = self.make_core()
        submitted, initial = candidate(core, value=value)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment.verify_source", side_effect=AssertionError("must not evaluate source")):
            result = advance(core, submitted)
        assessments = {self.content(core, ref)["assessment"] for ref in result["judgment_refs"]}
        self.assertEqual(assessments, {"supports_condition_on_root_domain", "condition_not_valid_on_root_domain"})
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(advance(core, submitted, 16000)["state_ref"], result["state_ref"])

    def test_runtime_failure_does_not_publish_partial_checks(self):
        core = self.make_core()
        submitted, initial = candidate(core)
        added = claim(core, submitted, "upper_condition", "lower_condition")
        before = core.inspect({"ref": added["state_ref"]})
        with patch("kernal.reassessment.verify_source", side_effect=RuntimeError("injected execution failure")):
            with self.assertRaisesRegex(RuntimeError, "execution failure"):
                advance(core, submitted)
        self.assertEqual(core.inspect({"ref": submitted["study_ref"]})["state_ref"], added["state_ref"])
        self.assertEqual(core.inspect({"ref": added["state_ref"]}), before)
        result = advance(core, submitted)
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["open_problem_refs"], [])

    def test_same_faulty_candidate_is_refuted_by_a_real_final_check(self):
        core = self.make_core()
        real_handle = Cvc5IntFunctionMethod.handle

        def controlled_bad_producer(method, incoming):
            result = deepcopy(real_handle(method, incoming))
            item = next(item for item in result.declarations if item["local_id"] == "candidate")
            # Simulate an earlier producer defect before publication, not a database rewrite.
            item["content"]["source"] = "def identity(x):\n    return 42"
            return result

        with patch.object(Cvc5IntFunctionMethod, "handle", controlled_bad_producer):
            submitted, initial = candidate(core)
        old_judgment = self.content(core, initial["judgment_refs"][0])
        claim(core, submitted, "upper_condition", "lower_condition")
        result = advance(core, submitted)
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["problem_changes"][0]["effect"], "candidate_refuted")
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        new = next(ref for ref in result["judgment_refs"]
                   if self.content(core, ref)["assessment"] == "refutes_candidate")
        self.assertEqual(core.inspect({"ref": new})["target_ref"], initial["result_refs"][0])
        self.assertEqual(core.inspect({"ref": new})["challenges_ref"], initial["judgment_refs"][0])
        witness = next(self.content(core, ref)["values"] for ref in result["evidence_refs"]
                       if self.content(core, ref)["role"] == "counterexample")
        x = int(witness["x"]["decimal"])
        self.assertTrue(0 <= x <= 5)
        self.assertNotEqual(x, 42)
        self.assertEqual(self.content(core, initial["judgment_refs"][0]), old_judgment)

    def test_unknown_domain_preserves_candidate_without_a_condition_judgment(self):
        core = self.make_core()
        submitted, initial = candidate(core)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment._check_formula", return_value={"result": "unknown", "reason": "injected"}), \
                patch("kernal.reassessment.verify_source", side_effect=AssertionError("domain unknown")):
            result = advance(core, submitted)
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(result["result_refs"], initial["result_refs"])
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertEqual(advance(core, submitted)["state_ref"], result["state_ref"])
        self.assertEqual(advance(core, submitted, 16000)["open_problem_refs"], [])

    def test_nonformal_relation_condition_stays_unresolved(self):
        value = request()
        value["formal_input"]["assumption_refs"] = [{"local_id": "upper_condition"}]
        declaration(value, "interpretation")["condition_refs"] = [{"local_id": "lower_condition"}]
        declaration(value, "lower_condition")["content"] = {"statement": "An unformalized real-world interpretation."}
        core = self.make_core()
        submitted, initial = candidate(core, value=value)
        claim(core, submitted, "upper_condition", "lower_condition")
        with patch("kernal.reassessment.verify_source", side_effect=AssertionError("unformalized premise")):
            result = advance(core, submitted)
        self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
        self.assertEqual(len(result["judgment_refs"]), 1)
        self.assertEqual(self.content(core, result["attempt_refs"][0])["reason"], "unsupported_condition")


if __name__ == "__main__":
    unittest.main()
