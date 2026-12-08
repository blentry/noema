"""Check archived energy and voltage evidence without running the water or instrument models."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from kernal_library.thermostatic_loop import reference
from workbench.runner import HERE, read_scenario


class WaterFixtureTests(unittest.TestCase):
    def test_energy_balance_and_sensor_conversion_use_the_issued_inputs(self):
        fixture = Path(reference.__file__).parent / "fixtures"

        def read(name):
            return json.loads((fixture / (name + ".json")).read_bytes())

        inputs = {name: read(name) for name in ("settings", "initial_temperature")}
        params = {"inputs": inputs, "reference": {"stage": "thermal", "cp_j_kg_k": 4180}}
        outputs = {name: read(name) for name in ("thermal", "signal")}
        self.assertTrue(reference.check(outputs, params))
        changed = deepcopy(outputs)
        changed["thermal"]["heater_j"][0] += 1
        self.assertFalse(reference.check(changed, params))
        changed = deepcopy(outputs)
        changed["signal"]["voltage_v"][1] += 0.1
        self.assertFalse(reference.check(changed, params))

    def test_faults_and_withheld_material_have_distinct_inputs(self):
        scenario = read_scenario("water")
        site = HERE / "scenarios/water"
        self.assertIn(scenario["handoff"], scenario["materials"])
        for case in scenario["negatives"]:
            self.assertEqual(case["expect"], "rejected")
            for port, name in case["replace"].items():
                self.assertNotEqual(
                    (site / name).read_bytes(), (site / scenario["materials"][port]).read_bytes()
                )
