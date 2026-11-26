"""Check the bundled sources, actual control trajectories, and published NIST reference."""

from hashlib import sha256
import json
import unittest

from kernal.planner import validate_component
from kernal.science import assess, execute
from kernal.science.catalog import definitions


class BundledScienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.components, cls.blobs = definitions([])
        cls.catalog = {}
        for component in cls.components:
            validate_component(component, cls.catalog)
            cls.catalog[component["id"], component["version"]] = component

    def definition(self, name):
        return next(c for c in self.components if c["id"].endswith("/" + name))

    def material(self, name):
        return self.blobs[self.definition(name)["realizations"][0]["blob_ref"]]

    def test_referenced_blobs_are_real(self):
        for ref, data in self.blobs.items():
            self.assertEqual(ref, "sha256:" + sha256(data).hexdigest())
        for component in self.components:
            self.assertIn(component["provenance"]["ref"], self.blobs)
            for item in component["realizations"]:
                for ref in item["checked_by"]:
                    self.assertIn(ref, self.blobs)
                if item["kind"] == "bound":
                    self.assertIn(item["executor_digest"], self.blobs)

    def test_closed_loop_models_and_reversed_sensor(self):
        for subject in ("cartpole", "line_follower"):
            for sign in (1, -1):
                with self.subTest(subject=subject, sign=sign):
                    sensor = execute(
                        "calibrate_sensor", {"calibration": json.dumps({"sign": sign}).encode()}, {}
                    )
                    trajectory = execute(
                        "rollout", {"model": self.material(subject + "_plant"), **sensor}, {}
                    )
                    self.assertTrue(assess("urn:noema:check:control.integrated", trajectory, {}))
                    report = execute(subject + "_summary", trajectory, {})
                    self.assertEqual(
                        assess("urn:noema:check:control." + subject, report, {}), sign == 1
                    )
                    other = "cartpole" if subject == "line_follower" else "line_follower"
                    with self.assertRaisesRegex(ValueError, "subject"):
                        execute(other + "_summary", trajectory, {})

    def test_misra_reference_and_measurement_direction(self):
        outputs = execute("misra1a_fit", {"observations": self.material("misra1a_data")}, {})
        self.assertTrue(
            assess("urn:noema:check:statistics.misra1a_reference", outputs, {})
        )
        report = json.loads(outputs["report"])
        report["input_property"], report["output_property"] = (
            report["output_property"],
            report["input_property"],
        )
        self.assertFalse(
            assess(
                "urn:noema:check:statistics.misra1a_reference",
                {"report": json.dumps(report).encode()},
                {},
            )
        )
        with self.assertRaisesRegex(ValueError, "NIST observations"):
            execute("misra1a_fit", {"observations": b"different experiment"}, {})
