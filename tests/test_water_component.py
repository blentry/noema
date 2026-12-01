"""Independent invariants for the water, sensor and solution-chemistry stages."""

from __future__ import annotations

import json
import math
import importlib.util
from pathlib import Path
import unittest

from workbench import environment
from kernal_library.voltage_sampling import simulate as instrument

if importlib.util.find_spec("CoolProp"):
    from kernal_library.thermostatic_loop import simulate as water

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "workbench/scenarios/water"


class WaterWorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        environment.activate()
        from shutil import which
        missing = [t for t in ("phreeqc","ngspice","gcc","arm-none-eabi-gcc","qemu-system-arm","kicad-cli") if not which(t)]
        if not importlib.util.find_spec("CoolProp") or missing:
            raise unittest.SkipTest("Install the software workbench to run the water integration tests")

    def _settings(self, name="settings.json"):
        return json.loads((SCENARIO / name).read_text())

    def _composition(self):
        return json.loads((SCENARIO / "composition.json").read_text())

    def test_published_if97_reference_and_usgs_phase_equilibrium(self):
        result = water.doctor()
        self.assertTrue(math.isclose(result["if97_h_kj_per_kg"], 115.331273, abs_tol=2e-6))
        self.assertEqual(result["equilibrium_rows"], 51)
        self.assertRegex(result["database_sha256"], r"^\w{64}$")

    def test_closed_loop_energy_sample_grid_and_integrated_mass_balance(self):
        thermal = water.thermal({"settings": self._settings(), "initial_temperature": 22.0}, {})
        self.assertTrue(water.check(thermal, {"stage": "thermal"}))
        self.assertEqual(len(thermal["thermal"]["temperature_c"]), 101)
        self.assertLess(abs(water._energy_residual(thermal["thermal"])), 0.005)

        chemistry = water.chemistry(
            {"thermal": thermal["thermal"], "composition": self._composition()}, {}
        )
        self.assertTrue(water.check(chemistry, {"stage": "chemistry"}))
        measurement = instrument.run({"signal": thermal["signal"]}, {})
        result = water.assess(
            {
                "thermal": thermal["thermal"],
                "ions": chemistry["ions"],
                "measurement": measurement["measurement"],
            },
            {},
        )
        self.assertTrue(water.check(result, {"stage": "assess"}))
        self.assertLess(result["water_report"]["max_control_error_k"], 0.65)

    def test_thermal_step_energy_and_liquid_phase(self):
        from kernal_library.thermostatic_loop import reference
        cfg = self._settings()
        inputs = {"settings": cfg, "initial_temperature": 22.0}
        result = water.thermal(inputs, {})
        result["thermal"]["temperature_c"][25] = 65.0
        result["signal"]["voltage_v"][25] = 65.0 * cfg["volts_per_deg_c"]
        self.assertFalse(water.check(result, {"stage":"thermal"}))
        self.assertFalse(reference.check(result, {"inputs": inputs,
            "reference":{"stage":"thermal", "cp_j_kg_k":4180}}))
        with self.assertRaisesRegex(ValueError, "liquid water"):
            water.thermal(dict(inputs, settings=dict(cfg,pressure_pa=2000)), {})

    def test_slow_sensor_sampling_and_type_roles_fail(self):
        slow = water.thermal(
            {"settings": self._settings("slow-sampling.json"), "initial_temperature": 22.0}, {}
        )
        chemistry = water.chemistry(
            {"thermal": slow["thermal"], "composition": self._composition()}, {}
        )
        measurement = instrument.run({"signal": slow["signal"]}, {})
        report = water.assess(
            {
                "thermal": slow["thermal"],
                "ions": chemistry["ions"],
                "measurement": measurement["measurement"],
            },
            {},
        )
        self.assertFalse(water.check(report, {"stage": "assess"}))
        bad = dict(self._settings(), period_s=-2)
        with self.assertRaisesRegex(ValueError, "positive"):
            water.thermal({"settings": bad, "initial_temperature": 22.0}, {})
        with self.assertRaisesRegex(ValueError, "calcium"):
            water.chemistry(
                {
                    "thermal": slow["thermal"],
                    "composition": {**self._composition(), "calcium_mmol_per_kg": 2000},
                },
                {},
            )

    def test_slow_clock_cannot_heat_above_full_power_equilibrium(self):
        from kernal_library.thermostatic_loop import reference

        cfg = dict(self._settings(), period_s=600, duration_s=1200, heater_w=58,
                   ambient_c=20, loss_w_per_k=10, settle_after_s=600)
        inputs = {"settings": cfg, "initial_temperature": 29}
        actual = water.thermal(inputs, {})
        temperatures = actual["thermal"]["temperature_c"]
        self.assertTrue(all(20 < t < 29 for t in temperatures[1:]))
        self.assertTrue(water.check(actual, {"stage": "thermal"}))
        evidence = {"inputs": inputs, "reference": {"stage": "thermal", "cp_j_kg_k": 4180}}
        self.assertTrue(reference.check(actual, evidence))
        # At the same held relay state, two half steps converge to the same endpoint.
        initial = temperatures[0]
        for state, reported in zip(actual["thermal"]["heater_on"], temperatures[1:], strict=True):
            watts = cfg["heater_w"] if state else 0
            mid, _ = water._advance(initial, 300, watts, cfg)
            endpoint, _ = water._advance(mid, 300, watts, cfg)
            self.assertAlmostEqual(endpoint, reported, places=6)
            initial = reported

    def test_speciation_uses_independent_raw_composition(self):
        from kernal_library.thermostatic_loop import reference

        fixture = ROOT / "library/kernal_library/thermostatic_loop/fixtures"
        inputs = {k: json.loads((fixture / (k + ".json")).read_bytes())
                  for k in ("thermal", "composition")}
        results = water.chemistry(inputs, {})
        params = {"inputs": inputs, "reference": {"stage": "chemistry"}}
        self.assertTrue(reference.check(results, params))
        results["ions"]["log_k"] -= 2
        results["ions"]["si_gypsum"] += 2
        self.assertFalse(reference.check(results, params))


if __name__ == "__main__":
    unittest.main()
