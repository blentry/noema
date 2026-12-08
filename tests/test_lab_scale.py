"""Check the released scale fixtures, units and rejection criteria without a solver run."""

import copy
import json
from pathlib import Path
import unittest

from kernal_library.beam_scale import simulate
from workbench.runner import HERE, read_scenario


class ScaleFixtureTests(unittest.TestCase):
    def test_refinement_direction_and_issued_negative_cases(self):
        scenario = read_scenario("scale")
        site = HERE / "scenarios/scale"
        for case in scenario["negatives"]:
            self.assertEqual(case["expect"], "rejected")
            for port, name in case["replace"].items():
                self.assertNotEqual(
                    (site / name).read_bytes(), (site / scenario["materials"][port]).read_bytes()
                )
        fixtures = Path(simulate.__file__).parent / "fixtures"
        bending = json.loads((fixtures / "bending.json").read_bytes())
        self.assertTrue(simulate.check({"bending": bending}, {"stage": "deformation"}))
        wrong = copy.deepcopy(bending)
        wrong["resolutions"][-1]["rows"][-1]["tip_z_mm"] *= -1
        self.assertFalse(simulate.check({"bending": wrong}, {"stage": "deformation"}))
        fine = bending["resolutions"][-1]
        self.assertGreater(fine["elements"], bending["resolutions"][0]["elements"])
