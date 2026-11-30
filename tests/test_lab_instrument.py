"""Contracts for sampled voltage and fixed-point conversion, independent of WSL tools."""

from copy import deepcopy
from fractions import Fraction
import base64
import hashlib
import math
import unittest

from kernal_library.voltage_sampling import simulate as instrument


class InstrumentTests(unittest.TestCase):
    def test_quantizer_clamps_and_rounds_half_away_from_zero(self):
        for uv, expected in (
            (-1, 0),
            (109_999, 136),
            (110_000, 137),
            (110_001, 137),
            (3_300_001, 4095),
        ):
            code, _ = instrument._reference(uv, 1_650_000, 1000)
            self.assertEqual(code, expected)
        self.assertEqual(instrument._rounded(Fraction(-1, 2)), -1)
        self.assertEqual(instrument._rounded(Fraction(1, 2)), 1)

    def test_first_order_ramp_and_settled_dc(self):
        self.assertEqual(instrument._analytical([0, 1, 10], [2, 2, 2], 0.25), [2, 2, 2])
        # For v(t)=t at t=tau=1 the solution equals 1/e.
        self.assertAlmostEqual(
            instrument._analytical([0, 1], [0, 1], 1)[1], math.exp(-1), places=12
        )

    def test_rechecks_reject_corrupted_codes_waveforms_or_artifact(self):
        elf = bytearray(52)
        elf[:6] = b"\x7fELF\x01\x01"
        elf[18:20] = b"\x28\x00"
        r = {
            "time_s": [0, 1],
            "input_v": [0, 1],
            "filtered_v": [0, math.exp(-1)],
            "resistance_ohm": 1000,
            "capacitance_f": 0.001,
            "adc_bits": 12,
            "vref_uv": 3_300_000,
            "gain_milli_per_v": 1000,
            "zero_uv": 0,
            "cortex_m3_elf_base64": base64.b64encode(elf).decode(),
            "cortex_m3_elf_sha256": hashlib.sha256(elf).hexdigest(),
        }
        codes = [instrument._reference(instrument._microvolts(v), 0, 1000) for v in r["filtered_v"]]
        r["adc_code"], r["milli_units"] = map(list, zip(*codes))
        self.assertTrue(instrument.check({"measurement": r}, {}))
        for key in ["filtered_v", "adc_code", "milli_units", "cortex_m3_elf_sha256"]:
            changed = deepcopy(r)
            if key.endswith("sha256"):
                changed[key] = "0" * 64
            else:
                changed[key][1] += 1
            self.assertFalse(instrument.check({"measurement": changed}, {}), key)

    def test_installed_toolchain_rc_and_firmware_doctor(self):
        from shutil import which
        from workbench.environment import activate

        activate()
        required = ["kicad-cli", "ngspice", "gcc", "arm-none-eabi-gcc", "qemu-system-arm"]
        missing = [tool for tool in required if which(tool) is None]
        if missing:
            self.skipTest("Run the WSL workbench install first: " + ", ".join(missing))
        result = instrument.doctor()
        self.assertEqual(len(result["rc_step"]), 2)
        for fixture in result["rc_step"]:
            self.assertLess(fixture["error_v"], 0.001)
        self.assertEqual(len(result["decoded"]), len(result["adc_boundary_uv"]))
        signal = {
            "time_s": [0, 0.01, 0.05, 0.5, 1.18],
            "voltage_v": [0, 0.2, 2.0, 2.0, 2.0],
            "resistance_ohm": 1000,
            "capacitance_f": 1e-6,
            "zero_uv": 100_000,
            "gain_milli_per_v": 10_000,
            "unit": "g",
        }
        output = instrument.run({"signal": signal}, {})
        self.assertTrue(instrument.check(output, {}))
        self.assertEqual(output["measurement"]["unit"], "g")
