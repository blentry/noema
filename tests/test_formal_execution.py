from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.int_function import Cvc5IntFunctionMethod, verify_source
from kernal.state import ResearchCore


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "clamp.json"
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 15000}


class RealFormalMethodTests(unittest.TestCase):
    def request(self):
        return json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def test_wrong_final_source_has_a_real_counterexample(self):
        spec = self.request()["declarations"][0]["content"]
        status, query, counterexample = verify_source(
            spec, "def clamp(x, lo, hi):\n    return x", "clamp",
            ["x", "lo", "hi"], 5000,
        )
        self.assertEqual(status, "refuted")
        self.assertEqual(query["result"], "sat")
        values = {key: int(value["decimal"]) for key, value in counterexample.items()}
        self.assertLessEqual(values["lo"], values["hi"])
        self.assertNotEqual(values["x"], max(values["lo"], min(values["x"], values["hi"])))

    def test_insufficient_grammar_preserves_no_solution_attempt(self):
        request = self.request()
        request["declarations"][1]["content"]["operators"] = []
        with tempfile.TemporaryDirectory() as directory, ResearchCore(
            directory, method=Cvc5IntFunctionMethod(),
        ) as core:
            submitted = core.submit(request)
            result = core.advance({"study_ref": submitted["study_ref"], "budget": BUDGET})
            attempt = core.inspect({"ref": result["attempt_refs"][0]})["content"]
            self.assertEqual(attempt["status"], "no_solution")
            self.assertEqual(attempt["reason"], "no_candidate_in_grammar")
            self.assertEqual(result["result_refs"], [])
            self.assertEqual(result["judgment_refs"], [])
            self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])

    def test_unknown_check_preserves_synthesized_candidate_without_judgment(self):
        with tempfile.TemporaryDirectory() as directory, ResearchCore(
            directory, method=Cvc5IntFunctionMethod(),
        ) as core:
            submitted = core.submit(self.request())
            with patch("kernal.int_function.verify_source",
                       return_value=("unknown", {"result": "unknown"}, None)):
                result = core.advance({"study_ref": submitted["study_ref"], "budget": BUDGET})
            self.assertEqual(len(result["result_refs"]), 1)
            self.assertEqual(result["judgment_refs"], [])
            self.assertEqual(result["open_problem_refs"], submitted["problem_refs"])
            attempt = core.inspect({"ref": result["attempt_refs"][0]})["content"]
            self.assertEqual(attempt["reason"], "verification_unknown")


if __name__ == "__main__":
    unittest.main()
