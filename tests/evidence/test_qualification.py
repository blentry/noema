"""Outcome contracts for declared negative cases and execution diagnostics."""

import unittest
from pyoxigraph import Literal, Quad

from noema.graph_workspace import KIND, REGISTRY
from noema.library_graph import discover
from tests.support.assessment import CaseFixture


class QualificationTests(CaseFixture, unittest.TestCase):
    def test_discovery_distinguishes_expected_rejection_from_positive_evidence(self):
        self.db.add(Quad(self.graph, KIND, Literal("knowledge"), REGISTRY))
        self.reject("plan", "interface_mismatch")
        self.turtle(':in n:role "point" . :offered n:role "difference" .')
        self.assertEqual(self.result()["status"], "passed")
        card, = discover(self.db)["candidates"]
        record, = card["assessments"]
        self.assertEqual(record["verdict"], ["pass"])
        self.assertEqual(record["expectedOutcome"], ["reject"])
        self.assertIs(record["positive"], False)
        self.assertEqual(record["code"], ["interface_mismatch"])
        self.assertIn("no_positive_assessment", card["gaps"])

    def reject(self, stage, code):
        self.replace("case", "expectedOutcome", Literal("reject"))
        self.replace("case", "rejectionStage", Literal(stage))
        self.replace("case", "rejectionCode", Literal(code))

    def test_matching_interface_rejection_without_executing(self):
        self.reject("plan", "interface_mismatch")
        self.turtle(':in n:role "point" . :offered n:role "difference" .')
        result = self.result()
        self.assertEqual(
            (result["status"], result["positive"], result["execution"]), ("passed", False, None)
        )
        self.reject("oracle", "interface_mismatch")
        self.assertEqual(self.result()["status"], "blocked")

    def test_expected_component_exception_is_distinct_from_checker_error(self):
        self.reject("run", "ValueError")
        self.source("target", b'def run(values, p):\n    raise ValueError("outside domain")')
        result = self.result()
        self.assertEqual((result["status"], result["positive"]), ("passed", False))
        self.source("target", b'def run(values, p):\n    return {"y": 6}')
        self.source("checker", b'def compare(values, p):\n    raise ValueError("bad oracle")')
        result = self.result()
        self.assertEqual((result["status"], result["stage"]), ("blocked", "oracle"))

    def test_rejected_oracle_is_only_positive_evidence_for_an_accept_case(self):
        self.reject("oracle", "oracle_mismatch")
        self.assertEqual(self.result()["status"], "failed")
        self.source("checker", b"def compare(values, p):\n    return False")
        result = self.result()
        self.assertEqual((result["status"], result["positive"]), ("passed", False))
        self.source("checker", b"def compare(values, p):\n    return None")
        result = self.result()
        self.assertEqual((result["status"], result["grade"]), ("blocked", 0))

    def test_component_success_alone_does_not_satisfy_a_goal_check(self):
        self.source("criterion", b"def check(values, p):\n    return False")
        result = self.result()
        self.assertEqual(
            (result["status"], result["stage"], result["code"]), ("failed", "run", "claim_failed")
        )

    def test_an_oracle_cannot_count_a_missing_dependency_as_expected_input_rejection(self):
        self.reject("run", "ModuleNotFoundError")
        self.source(
            "target", b"def run(values, p):\n    import missing_dependency_for_this_contract"
        )
        self.assertEqual(self.result()["status"], "blocked")

    def test_replaying_a_matching_target_rejection_uses_the_terminal_judgment(self):
        from unittest.mock import patch

        self.reject("run", "ValueError")
        self.source("target", b'def run(values, p):\n    raise ValueError("domain")')
        first = self.result()
        with patch("noema.workflow.run", side_effect=AssertionError("replayed target binding")):
            self.assertEqual(self.result(), first)
