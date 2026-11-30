"""Catalogued scientific definitions run from the same stored source as user publications."""

from hashlib import sha256
from tempfile import TemporaryDirectory
import unittest

from kernal.python_binding import call, checker_entry
from kernal.store import Store
from kernal_library import catalog


class ScientificComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.store = Store(directory.name)
        cls.addClassCleanup(cls.store.close)
        cls.packages = catalog.register(cls.store)
        cls.by_name = {c["id"].rsplit("/", 1)[-1]: c for c in cls.store.catalog().values()}

    def material(self, name):
        return self.store.read(self.by_name[name]["realizations"][0]["blob_ref"])

    def invoke(self, name, inputs):
        component = self.by_name[name]
        implementation = component["realizations"][0]
        binding = implementation["binding"]
        return call(
            self.store,
            implementation["executor_digest"],
            binding["function"],
            inputs,
            implementation.get("parameters", {}),
            binding,
        )

    def check(self, name, outputs):
        predicate = self.by_name[name]["contract"]["post"][0]
        ref = predicate["check_ref"].removeprefix("urn:noema:check:")
        source, function, _, binding = checker_entry(self.store, ref)
        return call(self.store, source, function, outputs, predicate.get("parameters", {}), binding)

    def test_referenced_blobs_are_real(self):
        for component in self.by_name.values():
            self.store.read(component["provenance"]["ref"])
            for item in component["realizations"]:
                for ref in item["checked_by"]:
                    self.store.read(ref)
                if item["kind"] == "bound":
                    for ref in (
                        item["executor_digest"],
                        *item["binding"].get("modules", {}).values(),
                    ):
                        self.assertEqual(ref, "sha256:" + sha256(self.store.read(ref)).hexdigest())

    def test_closed_loop_models_and_reversed_sensor(self):
        import json

        for subject in ("cartpole", "line_follower"):
            for sign in (1, -1):
                with self.subTest(subject=subject, sign=sign):
                    sensor = self.invoke("calibrate_sensor", {"calibration": {"sign": sign}})
                    model = json.loads(self.material(subject + "_plant"))
                    trace = self.invoke(subject + "_rollout", {"model": model, **sensor})
                    self.assertTrue(self.check(subject + "_rollout", trace))
                    report = self.invoke(subject + "_summary", trace)
                    self.assertEqual(self.check(subject + "_summary", report), sign == 1)
                    other = "cartpole" if subject == "line_follower" else "line_follower"
                    with self.assertRaisesRegex(ValueError, "subject"):
                        self.invoke(other + "_summary", trace)

    def test_misra_reference_and_measurement_direction(self):
        outputs = self.invoke("misra1a_fit", {"observations": self.material("misra1a_data")})
        self.assertTrue(self.check("misra1a_fit", outputs))
        report = outputs["report"]
        report["input_property"], report["output_property"] = (
            report["output_property"],
            report["input_property"],
        )
        self.assertFalse(self.check("misra1a_fit", outputs))
        with self.assertRaisesRegex(ValueError, "NIST observations"):
            self.invoke("misra1a_fit", {"observations": b"different experiment"})
