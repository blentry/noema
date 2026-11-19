from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from kernal.int_function import Cvc5IntFunctionMethod
from kernal.reassessment import IntegerConditionReassessmentMethod, _check_formula
from kernal.state import ResearchCore

from test_method_loop import formal_request


def integer(value: int) -> dict:
    return {"op": "int", "decimal": str(value)}


def compare(operator: str, value: int) -> dict:
    return {"op": operator, "args": [{"op": "var", "name": "x"}, integer(value)]}


def request(*, two_conditions: bool = True, counterexample: bool = False,
            empty_domain: bool = False) -> dict:
    value = formal_request()
    spec = next(item["content"] for item in value["declarations"] if item["local_id"] == "spec")
    spec["precondition"] = {"op": "and", "args": [
        compare("ge", 0), compare("lt", 0) if empty_domain else compare("le", 5),
    ]}
    conditions = [compare("lt", 3) if counterexample else compare("le", 7)]
    if two_conditions:
        conditions.append(compare("ge", -2))
    for index, expression in enumerate(conditions):
        value["declarations"].append({
            "local_id": f"condition_{index}", "kind": "assumption",
            "content": {"family": "int_boolean_v1", "expression": expression},
        })
    value["formal_input"]["assumption_refs"] = [
        {"local_id": f"condition_{index}"} for index in range(len(conditions))
    ]
    return value


class ReassessmentOverviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.constructor = Cvc5IntFunctionMethod()
        self.evaluator = IntegerConditionReassessmentMethod()
        self.core = ResearchCore(temporary.name, methods=(self.constructor, self.evaluator))
        self.addCleanup(self.core.close)

    def advance(self, submitted: dict, timeout: int = 15000) -> dict:
        return self.core.advance({"study_ref": submitted["study_ref"], "budget": {
            "max_method_calls": 1, "method_timeout_ms": timeout,
        }})

    def start(self, **kwargs) -> tuple[dict, dict]:
        submitted = self.core.submit(request(**kwargs))
        initial = self.advance(submitted)
        self.assertEqual(initial["problem_changes"][0]["effect"], "conditional_result")
        return submitted, initial

    def claim(self, submitted: dict, *conditions: dict) -> dict:
        return self.core.submit({"study_ref": submitted["study_ref"], "condition_claims": [
            {"problem_ref": submitted["problem_refs"][0], "condition_ref": condition}
            for condition in conditions
        ]})

    def summary(self, state: dict) -> dict:
        return self.core.inspect({"ref": state})["research_overview"]

    def root(self, state: dict, submitted: dict) -> dict:
        return next(item for item in self.summary(state)["problems"]
                    if item["problem_ref"] == submitted["problem_refs"][0])

    def test_partial_then_complete_support_preserves_declarations_candidate_and_history(self):
        submitted, initial = self.start()
        condition_a = submitted["local_refs"]["condition_0"]
        condition_b = submitted["local_refs"]["condition_1"]
        initial_view = self.summary(initial["state_ref"])
        original_judgment = self.core.inspect({"ref": initial["judgment_refs"][0]})

        claimed_a = self.claim(submitted, condition_a)
        claimed_view = self.summary(claimed_a["state_ref"])
        pending = self.root(claimed_a["state_ref"], submitted)
        self.assertEqual(pending["candidate_ref"], initial["result_refs"][0])
        self.assertEqual(pending["original_judgment_ref"], initial["judgment_refs"][0])
        self.assertEqual(len(pending["claim_refs"]), 1)
        self.assertEqual(pending["pending_claim_refs"], pending["claim_refs"])
        self.assertEqual(pending["established_condition_refs"], [])
        self.assertIsNone(pending["latest_reassessment"])

        partial = self.advance(submitted)
        partial_view = self.summary(partial["state_ref"])
        root = self.root(partial["state_ref"], submitted)
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["condition_refs"], [condition_a, condition_b])
        self.assertEqual(root["established_condition_refs"], [condition_a])
        self.assertEqual(root["unresolved_condition_refs"], [condition_b])
        self.assertEqual(root["pending_claim_refs"], [])
        self.assertEqual(root["latest_reassessment"]["status"], "conditions_incomplete")
        self.assertEqual(root["latest_reassessment"]["reason"], "awaiting_condition_claims")
        established, unresolved = root["condition_evaluations"]
        self.assertEqual(established["status"], "established_in_root_domain")
        self.assertEqual(established["evaluation_status"], "unsat")
        self.assertEqual(established["scope"], root["reassessment_scope"])
        self.assertEqual(established["scope"]["problem_ref"], submitted["problem_refs"][0])
        self.assertTrue(established["judgment_refs"])
        self.assertIn(root["domain_evidence_ref"], established["evidence_refs"])
        self.assertEqual(unresolved["status"], "unresolved")
        self.assertEqual(unresolved["evaluation_status"], "not_evaluated")

        claimed_b = self.claim(submitted, condition_b)
        before_completion = self.root(claimed_b["state_ref"], submitted)
        self.assertEqual(len(before_completion["claim_refs"]), 2)
        self.assertEqual(len(before_completion["pending_claim_refs"]), 1)
        self.assertNotIn(before_completion["pending_claim_refs"][0], root["claim_refs"])
        completed = self.advance(submitted)
        finished = self.root(completed["state_ref"], submitted)
        self.assertEqual(finished["status"], "answered")
        self.assertEqual(finished["condition_refs"], [condition_a, condition_b])
        self.assertEqual(finished["established_condition_refs"], [condition_a, condition_b])
        self.assertEqual(finished["unresolved_condition_refs"], [])
        self.assertEqual(finished["pending_claim_refs"], [])
        self.assertEqual(finished["candidate_ref"], initial["result_refs"][0])
        self.assertEqual(finished["original_judgment_ref"], initial["judgment_refs"][0])
        self.assertEqual(finished["latest_reassessment"]["attempt_ref"], completed["attempt_refs"][0])
        self.assertEqual(finished["latest_reassessment"]["status"], "verified")
        self.assertEqual(self.summary(initial["state_ref"]), initial_view)
        self.assertEqual(self.summary(claimed_a["state_ref"]), claimed_view)
        self.assertEqual(self.summary(partial["state_ref"]), partial_view)
        unchanged = self.core.inspect({"ref": initial["judgment_refs"][0]})
        self.assertEqual(unchanged["content"], original_judgment["content"])
        self.assertEqual(unchanged["evidence_refs"], original_judgment["evidence_refs"])

    def test_counterexample_is_unresolved_on_this_root_not_a_global_false_condition(self):
        submitted, _ = self.start(two_conditions=False, counterexample=True)
        condition = submitted["local_refs"]["condition_0"]
        self.claim(submitted, condition)
        checked = self.advance(submitted)
        root = self.root(checked["state_ref"], submitted)
        evaluation = root["condition_evaluations"][0]
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["condition_refs"], [condition])
        self.assertEqual(root["established_condition_refs"], [])
        self.assertEqual(root["unresolved_condition_refs"], [condition])
        self.assertEqual(evaluation["status"], "unresolved")
        self.assertEqual(evaluation["evaluation_status"], "sat")
        self.assertEqual(evaluation["scope"]["problem_ref"], submitted["problem_refs"][0])
        self.assertTrue(evaluation["judgment_refs"])
        self.assertTrue(evaluation["evidence_refs"])
        self.assertEqual(root["latest_reassessment"]["reason"], "condition_not_valid_on_root_domain")
        self.assertEqual(root["pending_claim_refs"], [])

    def test_unknown_condition_is_recorded_as_evaluated_but_not_established(self):
        submitted, _ = self.start(two_conditions=False)
        condition = submitted["local_refs"]["condition_0"]
        self.claim(submitted, condition)

        def unknown(spec, timeout_ms, expression=None):
            if expression is None:
                return _check_formula(spec, timeout_ms)
            return {"parameters": spec["parameters"], "precondition": spec["precondition"],
                    "condition": expression, "result": "unknown", "reason": "injected_unknown"}

        with patch("kernal.reassessment._check_formula", side_effect=unknown):
            checked = self.advance(submitted)
        root = self.root(checked["state_ref"], submitted)
        evaluation = root["condition_evaluations"][0]
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["established_condition_refs"], [])
        self.assertEqual(root["unresolved_condition_refs"], [condition])
        self.assertEqual(evaluation["status"], "unresolved")
        self.assertEqual(evaluation["evaluation_status"], "unknown")
        self.assertEqual(evaluation["reason"], "injected_unknown")
        self.assertEqual(evaluation["judgment_refs"], [])
        self.assertTrue(evaluation["evidence_refs"])
        self.assertEqual(root["pending_claim_refs"], [])
        self.assertEqual(root["latest_reassessment"]["reason"], "condition_check_unknown")

    def test_empty_domain_does_not_establish_or_refute_any_condition(self):
        submitted, _ = self.start(two_conditions=False, empty_domain=True)
        condition = submitted["local_refs"]["condition_0"]
        self.claim(submitted, condition)
        checked = self.advance(submitted)
        root = self.root(checked["state_ref"], submitted)
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["established_condition_refs"], [])
        self.assertEqual(root["unresolved_condition_refs"], [condition])
        self.assertIsNone(root["domain_evidence_ref"])
        self.assertEqual(root["latest_reassessment"]["status"], "empty_domain")
        self.assertEqual(root["latest_reassessment"]["reason"], "empty_root_domain")
        self.assertEqual(root["condition_evaluations"][0]["status"], "unresolved")
        self.assertEqual(root["condition_evaluations"][0]["evaluation_status"], "not_evaluated")
        self.assertEqual(root["condition_evaluations"][0]["judgment_refs"], [])

    def test_established_conditions_do_not_hide_an_unknown_final_reassessment(self):
        submitted, initial = self.start(two_conditions=False)
        condition = submitted["local_refs"]["condition_0"]
        self.claim(submitted, condition)
        with patch("kernal.reassessment.verify_source", return_value=(
            "unknown", {"result": "unknown", "reason": "injected_unknown"}, None,
        )):
            unknown = self.advance(submitted)
        earlier = self.summary(unknown["state_ref"])
        root = self.root(unknown["state_ref"], submitted)
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["established_condition_refs"], [condition])
        self.assertEqual(root["unresolved_condition_refs"], [])
        self.assertEqual(root["latest_reassessment"]["status"], "unknown")
        self.assertEqual(root["latest_reassessment"]["reason"], "root_verification_unknown")
        completed = self.advance(submitted, 20000)
        finished = self.root(completed["state_ref"], submitted)
        self.assertEqual(finished["status"], "answered")
        self.assertEqual(finished["candidate_ref"], initial["result_refs"][0])
        self.assertEqual(finished["latest_reassessment"]["status"], "verified")
        self.assertEqual(self.summary(unknown["state_ref"]), earlier)

    def test_caller_judgment_backlinks_are_not_treated_as_scoped_support(self):
        submitted, initial = self.start(two_conditions=False)
        condition = submitted["local_refs"]["condition_0"]
        claimed = self.claim(submitted, condition)
        original_view = self.summary(claimed["state_ref"])
        scope = self.root(claimed["state_ref"], submitted)["reassessment_scope"]
        forged = self.core.submit({"study_ref": submitted["study_ref"], "declarations": [{
            "local_id": "asserted_support", "kind": "judgment", "target_ref": condition,
            "assessment": "supports_condition_on_root_domain", "claim": "A caller assertion.",
            "basis_refs": initial["evidence_refs"],
            "content": {"role": "condition_assessment", "scope": scope, "condition_refs": []},
        }]})
        global_judgments = self.core.inspect({"ref": condition})["judgment_refs"]
        self.assertIn(forged["local_refs"]["asserted_support"], global_judgments)
        root = self.root(forged["state_ref"], submitted)
        self.assertEqual(root["established_condition_refs"], [])
        self.assertEqual(root["unresolved_condition_refs"], [condition])
        self.assertEqual(root["condition_evaluations"][0]["judgment_refs"], [])
        self.assertEqual(root["condition_evaluations"][0]["evaluation_status"], "not_evaluated")
        self.assertEqual(self.summary(claimed["state_ref"]), original_view)

    def test_support_for_the_same_condition_in_another_root_is_not_reused_by_the_view(self):
        submitted, _ = self.start(two_conditions=False)
        condition = submitted["local_refs"]["condition_0"]
        self.claim(submitted, condition)
        checked = self.advance(submitted)
        old_root = self.root(checked["state_ref"], submitted)
        old_support = old_root["condition_evaluations"][0]["judgment_refs"][0]

        other_request = request(two_conditions=False)
        other_request["declarations"] = [item for item in other_request["declarations"]
                                         if item["local_id"] != "condition_0"]
        other_request["formal_input"]["assumption_refs"] = [condition]
        other_request["initial_refs"] = [condition, old_support]
        other = self.core.submit(other_request)
        self.advance(other)
        claimed = self.claim(other, condition)
        other_root = self.root(claimed["state_ref"], other)
        self.assertEqual(other_root["condition_refs"], [condition])
        self.assertEqual(other_root["established_condition_refs"], [])
        self.assertEqual(other_root["condition_evaluations"][0]["judgment_refs"], [])
        self.assertNotEqual(other_root["reassessment_scope"], old_root["reassessment_scope"])
        self.assertEqual(self.root(checked["state_ref"], submitted), old_root)

    def test_superseded_root_keeps_historical_claims_without_pending_work(self):
        submitted, initial = self.start(two_conditions=False)
        condition = submitted["local_refs"]["condition_0"]
        claimed = self.claim(submitted, condition)
        previous = self.root(claimed["state_ref"], submitted)
        reframed = self.core.submit({"study_ref": submitted["study_ref"],
                                    "goal": {"question": "A changed research requirement."}})
        old_root = self.root(reframed["state_ref"], submitted)
        self.assertEqual(old_root["status"], "superseded")
        self.assertEqual(old_root["claim_refs"], previous["claim_refs"])
        self.assertEqual(old_root["pending_claim_refs"], [])
        self.assertEqual(old_root["candidate_ref"], initial["result_refs"][0])
        self.assertEqual(old_root["waiting_on_problem_refs"], [])
        self.assertNotIn(submitted["problem_refs"][0],
                         self.summary(reframed["state_ref"])["root_problem_refs"])
        self.assertEqual(self.root(claimed["state_ref"], submitted), previous)

    def test_inspection_reads_admitted_records_without_selecting_solving_or_writing(self):
        submitted, _ = self.start(two_conditions=False)
        self.claim(submitted, submitted["local_refs"]["condition_0"])
        checked = self.advance(submitted)
        before = self.core.db.total_changes
        with patch.object(self.constructor, "ready", side_effect=AssertionError("no selection")), \
                patch.object(self.constructor, "handle", side_effect=AssertionError("no construction")), \
                patch.object(self.evaluator, "ready", side_effect=AssertionError("no selection")), \
                patch.object(self.evaluator, "handle", side_effect=AssertionError("no evaluation")), \
                patch("kernal.reassessment._check_formula", side_effect=AssertionError("no query")), \
                patch("kernal.reassessment.verify_source", side_effect=AssertionError("no query")):
            historical = self.summary(checked["state_ref"])
            current = self.core.inspect({"ref": submitted["study_ref"]})["research_overview"]
            self.assertEqual(current, historical)
        self.assertEqual(self.core.db.total_changes, before)


if __name__ == "__main__":
    unittest.main()
