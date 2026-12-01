"""The weighing-scale Component stages use the real local CAD, FEA and SPICE tools."""

import importlib.util
from importlib.resources import files
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.composition import compatible
from kernal_library.vocabularies import TYPE
from tests.vocabulary_fixtures import register
from workbench import environment
from kernal_library.beam_scale import simulate as scale


ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "workbench/scenarios/scale"
SCENARIO, BEAM, LOADS, WIRING = [
    json.loads((DIRECTORY / f"{name}.json").read_text())
    for name in ("scenario", "beam", "loads", "wiring")
]


class CantileverScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        environment.activate()
        missing = [x for x in ("ccx", "ngspice") if shutil.which(x) is None]
        missing += [x for x in ("cadquery", "gmsh") if importlib.util.find_spec(x) is None]
        if missing:
            raise unittest.SkipTest("Lab dependencies absent: " + ", ".join(missing))
        cls.vocabulary_directory = TemporaryDirectory()
        cls.addClassCleanup(cls.vocabulary_directory.cleanup)
        register(Path(cls.vocabulary_directory.name) / "workspace", artifacts=("load",))
        cls.geometry = scale.geometry({"beam": BEAM}, {})
        cls.meshes = scale.mesh({"beam": BEAM, **cls.geometry}, {})
        cls.bending = scale.deformation({"beam": BEAM, "loads": LOADS, **cls.meshes}, {})
        cls.bridge = scale.bridge({"bending": cls.bending["bending"], "wiring": WIRING}, {})

    def test_step_mesh_refinement_and_analytic_tip_displacement(self):
        self.assertTrue(scale.check(self.geometry, {"stage": "geometry"}))
        self.assertEqual(scale.geometry({"beam": BEAM}, {})["step"], self.geometry["step"])
        self.assertTrue(scale.check(self.meshes, {"stage": "mesh"}))
        self.assertTrue(scale.check(self.bending, {"stage": "deformation"}))
        values = self.bending["bending"]["resolutions"]
        self.assertEqual([model["elements"] for model in values], [80, 640])
        self.assertTrue(all(row["tip_z_mm"] <= 0 for row in values[-1]["rows"]))

    def test_small_deflection_domain_is_required_before_fea(self):
        result = scale.deformation({"beam": dict(BEAM, height_mm=0.45), "loads": LOADS, **self.meshes}, {})
        applicability = result["bending"]["small_deflection"]
        self.assertGreater(applicability["predicted_tip_over_length"], applicability["limit"])
        self.assertEqual(result["bending"]["resolutions"], [])
        self.assertFalse(scale.check(result, {"stage": "deformation"}))

    def test_spice_bridge_independent_divider_and_tare(self):
        self.assertTrue(scale.check(self.bridge, {"stage": "bridge"}))
        levels = self.bridge["bridge_result"]["levels_v"]
        self.assertAlmostEqual(levels[0], WIRING["offset_v"], places=8)
        length, width, height = (BEAM[key] for key in ("length_mm", "width_mm", "height_mm"))
        force = 0.001 * max(LOADS["grams"]) * LOADS["gravity_m_s2"]
        strain = (
            6
            * force
            * (length - sum(BEAM["gauge_x_mm"]) / 2)
            / (BEAM["young_mpa"] * width * height**2)
        )
        dr = WIRING["gauge_factor"] * strain
        span = WIRING["excitation_v"] * WIRING["amplifier_gain"] * dr / (4 + 2 * dr)
        self.assertAlmostEqual(levels[1] - levels[0], span, delta=0.05 * span)
        self.assertEqual(self.bridge["signal"]["unit"], "g")
        from kernal_library.voltage_sampling import simulate as instrument

        measurement = instrument.run({"signal": self.bridge["signal"]}, {})
        report = scale.weigh(
            {
                "measurement": measurement["measurement"],
                "bridge_result": self.bridge["bridge_result"],
                "bending": self.bending["bending"],
            },
            {},
        )
        self.assertTrue(scale.check(report, {"stage": "weigh"}), report)

    def test_only_declared_points_define_the_calibration(self):
        # The heaviest load remains held out when a lower span was issued.
        cfg = dict(WIRING, calibration_g=[0.0, 650.0])
        output = scale.bridge({"bending": self.bending["bending"], "wiring": cfg}, {})
        levels = output["bridge_result"]["levels_v"]
        idx = LOADS["grams"].index(650.0)
        self.assertEqual(
            output["signal"]["gain_milli_per_v"], round(650000 / (levels[idx] - levels[0]))
        )
        self.assertEqual(output["bridge_result"]["calibration_g"], cfg["calibration_g"])
        with self.assertRaisesRegex(ValueError, "zero tare"):
            scale.bridge(
                {
                    "bending": self.bending["bending"],
                    "wiring": dict(WIRING, calibration_g=[150, 650]),
                },
                {},
            )

    def test_reversed_bridge_is_a_physical_sign_failure(self):
        reversed_wiring = dict(WIRING, bridge_polarity=-1)
        result = scale.bridge({"bending": self.bending["bending"], "wiring": reversed_wiring}, {})
        self.assertFalse(scale.check(result, {"stage": "bridge"}))
        from kernal_library.voltage_sampling import simulate as instrument

        measurement = instrument.run({"signal": result["signal"]}, {})
        weigh = scale.weigh(
            {
                "measurement": measurement["measurement"],
                "bridge_result": result["bridge_result"],
                "bending": self.bending["bending"],
            },
            {},
        )
        self.assertFalse(scale.check(weigh, {"stage": "weigh"}))

    def test_upward_load_injected_into_downward_measurement_is_rejected(self):
        upward = dict(LOADS, load_direction=1)
        result = scale.deformation({"beam": BEAM, "loads": upward, **self.meshes}, {})
        self.assertFalse(scale.check(result, {"stage": "deformation"}))

    def test_cross_domain_units_do_not_connect_by_name(self):
        self.assertFalse(
            compatible(
                {
                    "name": "load",
                    "type": TYPE + "load",
                    "direction": "out",
                    "unit": "m",
                    "quantity_kind": "http://qudt.org/vocab/quantitykind/Length",
                },
                {
                    "name": "load",
                    "type": TYPE + "load",
                    "direction": "in",
                    "unit": "kg",
                    "quantity_kind": "http://qudt.org/vocab/quantitykind/Mass",
                },
            )
        )

    def test_scenario_descriptor_has_one_typed_handoff_and_closed_edges(self):
        self.assertEqual(SCENARIO["handoff"], "wiring")
        assembly = json.loads(
            files("kernal_library.beam_scale").joinpath("assembly.json").read_bytes()
        )
        self.assertEqual(SCENARIO["root"], assembly["id"])
        calls = {stage["call"] for stage in assembly["stages"]}
        self.assertEqual(len(calls), len(assembly["stages"]))
        for source, target in assembly["edges"]:
            self.assertTrue(source.startswith("$in.") or source.split(".")[0] in calls)
            self.assertTrue(target.startswith("$out.") or target.split(".")[0] in calls)
        self.assertEqual(assembly["inputs"]["beam"]["fields"]["/length_mm"]["unit"], "mm")
        self.assertEqual(assembly["inputs"]["loads"]["fields"]["/grams"]["unit"], "g")
