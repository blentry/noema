"""Synthesis and counterexample checks for straight-line integer functions."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal_library.integer_programs.functions import synthesize, verify_source


CLAMP = json.loads((Path(__file__).parents[1]/"examples/science/clamp.json").read_text())


class FormalExecutionTests(unittest.TestCase):
    def test_wrong_final_source_has_a_real_counterexample(self):
        spec = CLAMP["spec"]
        status, query, witness = verify_source(spec, "def clamp(x, lo, hi):\n    return x",
                                               spec["name"], spec["parameters"], 5000)
        self.assertEqual((status, query["result"]), ("refuted", "sat"))
        vals = {key: int(value["decimal"]) for key, value in witness.items()}
        self.assertLessEqual(vals["lo"], vals["hi"])
        self.assertNotEqual(vals["x"], max(vals["lo"], min(vals["hi"], vals["x"])))

    def test_synthesis_requires_actual_verification(self):
        result = synthesize(CLAMP["spec"], CLAMP["grammar"], 15000)
        self.assertEqual((result["status"], result["verification"]["result"]), ("verified", "unsat"))
        with patch("kernal_library.integer_programs.functions.verify_source", return_value=("unknown", {}, None)):
            result = synthesize(CLAMP["spec"], CLAMP["grammar"], 15000)
            self.assertEqual(result["status"], "unknown")
            self.assertIn("source", result)

    def test_insufficient_grammar(self):
        result = synthesize(CLAMP["spec"], {"operators": []})
        self.assertEqual(result["status"], "no_solution")
