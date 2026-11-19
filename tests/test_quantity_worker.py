"""Actual MMT checking and discovery of the bounded quantity fragment."""

import shutil
import tempfile
import unittest
from pathlib import Path

from kernal.mmt_runtime import load_runtime
from kernal.mmt_worker import MMTWorkerClient


THEORY = "http://noema.local/quantity-test?Measurements"
SOURCE = """namespace http://noema.local/quantity-test❚
import q http://noema.local/quantities❚
theory Measurements : http://cds.omdoc.org/urtheories?LF =
 include q?Core ❙
 temperature_dimension : Dimension ❙
 temperature : QuantityKind ❘ = quantity_kind temperature_dimension ❙
 other_temperature : QuantityKind ❘ = quantity_kind temperature_dimension ❙
 kelvin : Unit ❘ = unit temperature (rat 1 1) (rat 0 1) ❙
 celsius : Unit ❘ = unit temperature (rat 1 1) (rat 27315 100) ❙
 celsius_point : Port ❘ = port temperature celsius point ❙
 celsius_difference : Port ❘ = port temperature celsius difference ❙
 kelvin_point : Port ❘ = port temperature kelvin point ❙
 sensor : Subject ❙
 lab : Environment ❙
 model : AffineModel ❘ = affine celsius_point kelvin_point sensor lab (rat 1 1) (rat 27315 100) (rat 0 1) (rat 100 1) ❙
 exponential : ExponentialModel ❘ = exponential_saturation celsius_point kelvin_point sensor lab (rat 2 1) (rat 1 5) (rat 0 1) (rat 10 1) ❙
 invalid_exponential : ExponentialModel ❘ = exponential_saturation celsius_point kelvin_point sensor lab (rat 2 1) (rat 0 1) (rat 0 1) (rat 10 1) ❙
 huge : Real ❘ = rat -123456789012345678901234567890123456789 7 ❙
 huge_model : AffineModel ❘ = affine celsius_point kelvin_point sensor lab (rat 1 1) huge (rat -5 2) (rat 1 2) ❙
 wrong_port : Port ❘ = port other_temperature celsius point ❙
 invalid_unit : Unit ❘ = unit temperature (rat 0 1) (rat 0 1) ❙
 invalid_rational : Unit ❘ = unit temperature (rat 1 0) (rat 0 1) ❙
 invalid_model : AffineModel ❘ = affine wrong_port kelvin_point sensor lab (rat 1 1) (rat 0 1) (rat 0 1) (rat 100 1) ❙
❚
"""


class QuantityWorkerTests(unittest.TestCase):
    def setUp(self):
        self.runtime = load_runtime()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(self.runtime["lf_archive"], self.root / "archives/MMT/urtheories")
        shutil.copytree(self.runtime["core_archive"], self.root / "archives/Noema/core")
        author = self.root / "archives/Noema/quantity-test"
        (author / "META-INF").mkdir(parents=True)
        (author / "source").mkdir()
        (author / "META-INF/MANIFEST.MF").write_text(
            "id: Noema/quantity-test\ncontent-base: http://noema.local/quantity-test\n"
            "dependencies: Noema/core,MMT/urtheories\n"
        )
        (author / "source/measurements.mmt").write_text(SOURCE)

    def worker(self):
        worker = MMTWorkerClient(self.root, timeout_seconds=30)
        self.addCleanup(worker.close)
        loaded = worker.request("workspace.load", {"archives": [
            {"id": name, "path": "archives/" + name}
            for name in ("MMT/urtheories", "Noema/core", "Noema/quantity-test")
        ]})
        self.assertEqual(loaded["operation_status"], "completed", loaded["diagnostics"])
        return worker

    def describe(self, worker, name):
        return worker.request("quantity.describe", {"ref": THEORY + "?" + name})

    def test_exact_unit_roles_and_model_projection(self):
        worker = self.worker()
        unit = self.describe(worker, "celsius")
        self.assertEqual(unit["operation_status"], "completed", unit)
        self.assertEqual(unit["offset"], "5463/20")
        self.assertEqual(unit["scale"], "1")
        self.assertEqual(unit["kind"], THEORY + "?temperature")
        point = self.describe(worker, "celsius_point")
        difference = self.describe(worker, "celsius_difference")
        self.assertEqual(point["role"], "point")
        self.assertEqual(difference["role"], "difference")
        self.assertEqual(point["unit"], difference["unit"])
        model = self.describe(worker, "model")
        self.assertEqual(model["operation_status"], "completed", model)
        self.assertEqual(model["domain"], ["0", "100"])
        self.assertEqual(model["input"]["ref"], THEORY + "?celsius_point")
        self.assertEqual(model["subject"], THEORY + "?sensor")
        self.assertIn("archives/Noema/core/source/quantities.mmt", model["source_paths"])
        self.assertIn("archives/Noema/quantity-test/source/measurements.mmt", model["source_paths"])
        self.assertNotIn("judgment", model)

    def test_large_negative_rational_is_exact(self):
        from fractions import Fraction

        result = self.describe(self.worker(), "huge_model")
        self.assertEqual(result["operation_status"], "completed", result)
        self.assertEqual(
            Fraction(result["intercept"]),
            Fraction(-123456789012345678901234567890123456789, 7),
        )
        self.assertEqual(result["domain"], ["-5/2", "1/2"])

    def test_exponential_model_has_a_bounded_typed_projection(self):
        worker = self.worker()
        result = self.describe(worker, "exponential")
        self.assertEqual(result["operation_status"], "completed", result)
        self.assertEqual(result["category"], "exponential_model")
        self.assertEqual((result["capacity"], result["rate"]), ("2", "1/5"))
        self.assertEqual(result["domain"], ["0", "10"])
        invalid = self.describe(worker, "invalid_exponential")
        self.assertEqual(invalid["operation_status"], "unsupported")

    def test_quantity_errors_and_unestablished_type_never_project(self):
        worker = self.worker()
        for name in ("wrong_port", "invalid_unit", "invalid_rational", "invalid_model"):
            with self.subTest(name=name):
                result = self.describe(worker, name)
                self.assertEqual(result["operation_status"], "unsupported", result)
                self.assertTrue(result["diagnostics"])
                self.assertNotIn("scale", result)
                self.assertNotIn("slope", result)
        other = self.describe(worker, "other_temperature")
        original = self.describe(worker, "temperature")
        self.assertEqual(other["dimension"], original["dimension"])
        self.assertNotEqual(other["ref"], original["ref"])

    def test_qmt_paging_preserves_bad_candidate_diagnostic(self):
        worker = self.worker()
        first = worker.request("quantity.discover", {"offset": 0, "limit": 1})
        self.assertEqual(first["operation_status"], "completed", first)
        self.assertEqual(first["query"], "Paths(IsConstant)")
        self.assertEqual(first["total"], 3)
        self.assertEqual(first["next_offset"], 1)
        self.assertFalse(first["complete"])
        all_items = worker.request("quantity.discover", {"offset": 0, "limit": 32})
        self.assertEqual(len(all_items["candidates"]), 2, all_items)
        self.assertTrue(all_items["complete"])
        self.assertEqual(len(all_items["diagnostics"]), 1)
        self.assertEqual(all_items["diagnostics"][0]["uri"], THEORY + "?invalid_model")

    def test_canonical_constructor_redefinition_is_rejected(self):
        path = self.root / "archives/Noema/core/source/quantities.mmt"
        path.write_text(path.read_text().replace("difference : QuantityRole ❙", "difference : QuantityRole ❘ = point ❙"))
        result = self.describe(self.worker(), "model")
        self.assertEqual(result["operation_status"], "unsupported", result)
        self.assertIn("canonical quantity declaration changed", result["diagnostics"][0]["message"])

    def test_mmt_type_failure_prevents_workspace_activation(self):
        path = self.root / "archives/Noema/quantity-test/source/measurements.mmt"
        path.write_text(path.read_text().replace(
            " celsius : Unit ❘ = unit temperature (rat 1 1) (rat 27315 100) ❙",
            " celsius : Unit ❘ = unit temperature (rat 1 1) point ❙",
        ))
        worker = MMTWorkerClient(self.root, timeout_seconds=30)
        self.addCleanup(worker.close)
        result = worker.request("workspace.load", {"archives": [
            {"id": name, "path": "archives/" + name}
            for name in ("MMT/urtheories", "Noema/core", "Noema/quantity-test")
        ]})
        self.assertEqual(result["operation_status"], "failed")
        self.assertTrue(result["diagnostics"])
        projected = worker.request("quantity.describe", {"ref": THEORY + "?model"})
        self.assertEqual(projected["operation_status"], "failed")

    def test_operations_require_loaded_workspace(self):
        worker = MMTWorkerClient(self.root, timeout_seconds=30)
        self.addCleanup(worker.close)
        result = worker.request("quantity.describe", {"ref": THEORY + "?model"})
        self.assertEqual(result["operation_status"], "failed")
        self.assertNotIn("slope", result)


if __name__ == "__main__":
    unittest.main()
