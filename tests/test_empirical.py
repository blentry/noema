"""Finite empirical support retains data scope, units, and scientific gaps."""

import unittest
from copy import deepcopy

from kernal_library.affine_calibration.empirical import evaluate_model, read_observations


def port(unit="celsius", role="point", kind="temperature", dimension="temperature"):
    return {
        "ref": "http://example?Ports?" + unit + "_" + role,
        "kind": kind, "dimension": dimension, "role": role,
        "unit": {"kind": kind, "dimension": dimension, "scale": "1",
                 "offset": "27315/100" if unit == "celsius" else "0"},
    }


def model():
    return {"ref": "http://example?Models?identity",
            "input": port(), "output": port(),
            "subject": "http://example?Objects?sensor_A",
            "environment": "http://example?Conditions?laboratory",
            "slope": "1", "intercept": "0", "domain": ["0", "100"],
            "training_acquisition_ids": ["bench.session_1"]}


def metadata(origin="measured"):
    return {
        "input_port": port(), "output_port": port(),
        "subject": "http://example?Objects?sensor_A",
        "environment": "http://example?Conditions?laboratory",
        "origin": origin, "purpose": "validation", "acquisition_id": "bench.session_2",
        "source": "Explicit test fixture; no real sensor was measured.",
        "used_for_model_building": False, "training_observation_ids": [],
        "reference_uncertainty": "negligible",
        "reference_uncertainty_basis": "Fixture stipulates exact reference coordinates.",
    }


class EmpiricalEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.rows = read_observations(b"id,x,y\nr1,10,10.05\nr2,20,19.95\nr3,30,30\n")

    def evaluate(self, *, candidate=None, rows=None, meta=None, **kwargs):
        return evaluate_model(candidate or model(), self.rows if rows is None else rows,
                              metadata() if meta is None else meta,
                              domain=kwargs.pop("domain", ["0", "100"]),
                              tolerance=kwargs.pop("tolerance", "0.1"), **kwargs)

    def test_exact_rows_retained_and_supported_only_with_finite_scope(self):
        result = self.evaluate(require_measured=True, require_holdout=True)
        self.assertEqual(result["assessment"], "supported")
        self.assertEqual(result["basis_type"], "empirical_support")
        self.assertEqual(result["max_abs_error"], "1/20")
        self.assertEqual(result["mse"], "1/600")
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["scope"]["generalization"], "not_claimed")
        self.assertEqual(result["scope"]["statistical_independence"], "not_inferred")
        self.assertEqual([row["id"] for row in result["rows"]], ["r1", "r2", "r3"])

    def test_celsius_and_kelvin_point_observations_share_exact_residual(self):
        meta = metadata()
        meta.update(input_port=port("kelvin"), output_port=port("kelvin"))
        rows = read_observations(b"id,x,y\nr1,283.15,283.20\nr2,293.15,293.10\nr3,303.15,303.15\n")
        result = self.evaluate(rows=rows, meta=meta)
        self.assertEqual(result["assessment"], "supported")
        self.assertEqual(result["max_abs_error"], "1/20")
        self.assertEqual(result["rows"][0]["model_x"], "10")
        self.assertEqual(result["coordinate_transforms"]["output"]["intercept"], "-5463/20")

    def test_temperature_differences_do_not_gain_point_offset(self):
        candidate, meta = model(), metadata()
        candidate.update(input=port(role="difference"), output=port(role="difference"))
        meta.update(input_port=port("kelvin", "difference"),
                    output_port=port("kelvin", "difference"))
        result = self.evaluate(candidate=candidate, meta=meta)
        self.assertEqual(result["assessment"], "supported")
        self.assertEqual(result["coordinate_transforms"]["input"]["intercept"], "0")

    def test_exact_line_with_constant_bias_still_violates_tolerance(self):
        # Correlation/R-squared cannot rescue a model whose fixed residual exceeds its target.
        rows = read_observations(b"id,x,y\nr1,10,11\nr2,20,21\nr3,30,31\n")
        result = self.evaluate(rows=rows)
        self.assertEqual(result["assessment"], "counterexample")
        self.assertEqual(result["max_abs_error"], "1")
        self.assertEqual(result["count"], 3)

    def test_real_world_and_global_claims_do_not_follow_from_exact_fit(self):
        for claim in ("reality_prediction", "global_error_bound", "coverage_probability"):
            with self.subTest(claim=claim):
                result = self.evaluate(claim=claim)
                self.assertEqual(result["assessment"], "unsupported")
                self.assertNotIn("coverage_probability", result)

    def test_synthetic_and_simulation_material_do_not_become_measured(self):
        for origin in ("synthetic", "simulation"):
            with self.subTest(origin=origin):
                result = self.evaluate(meta=metadata(origin))
                self.assertEqual(result["assessment"], "supported")
                self.assertEqual(result["basis_type"], "method_support")
                requested = self.evaluate(meta=metadata(origin), require_measured=True)
                self.assertEqual(requested["assessment"], "unknown")
                self.assertEqual(requested["calculation_assessment"], "supported")
                self.assertEqual(requested["basis_type"], "method_support")

    def test_subject_environment_and_source_are_not_implied_by_units(self):
        for key, value in (("subject", "other_sensor"), ("environment", "field"),
                           ("source", "")):
            with self.subTest(field=key):
                meta = metadata()
                meta[key] = value
                result = self.evaluate(meta=meta)
                self.assertEqual(result["assessment"], "unknown")
                self.assertEqual(result["calculation_assessment"], "supported")

    def test_kind_and_point_difference_conflicts_keep_interface_open(self):
        for replacement in (port(role="difference"), port(kind="different_quantity")):
            with self.subTest(port=replacement):
                meta = metadata()
                meta["input_port"] = replacement
                result = self.evaluate(meta=meta)
                self.assertEqual(result["assessment"], "unknown")
                self.assertIsNone(result["max_abs_error"])
                self.assertEqual(result["obligations"][-1]["code"],
                                 "observation_interface_mismatch")

    def test_domain_failures_do_not_delete_or_silently_extrapolate_rows(self):
        result = self.evaluate(domain=["0", "20"])
        self.assertEqual(result["assessment"], "unknown")
        self.assertEqual(result["count"], 3)
        self.assertEqual(len(result["rows"]), 3)
        self.assertFalse(result["rows"][-1]["within_domain"])
        result = self.evaluate(domain=["0", "101"])
        self.assertEqual(result["assessment"], "unknown")
        self.assertIn("model_domain_not_covering_request",
                      [o["code"] for o in result["obligations"]])

    def test_unknown_reference_uncertainty_remains_an_obligation(self):
        for uncertainty in ("unknown", "non_negligible", None):
            with self.subTest(uncertainty=uncertainty):
                meta = metadata()
                meta["reference_uncertainty"] = uncertainty
                result = self.evaluate(meta=meta)
                self.assertEqual(result["assessment"], "unknown")
                self.assertEqual(result["max_abs_error"], "1/20")
        meta = metadata()
        del meta["reference_uncertainty_basis"]
        self.assertEqual(self.evaluate(meta=meta)["assessment"], "unknown")

    def test_holdout_requires_explicit_use_and_known_identity_checks(self):
        for update in ({"used_for_model_building": True},
                       {"purpose": "calibration"},
                       {"training_observation_ids": ["r2"]},
                       {"training_observation_ids": None}):
            with self.subTest(update=update):
                meta = metadata()
                meta.update(update)
                self.assertEqual(self.evaluate(meta=meta, require_holdout=True)["assessment"],
                                 "unknown")
        candidate = model()
        candidate["training_observation_ids"] = ["r1"]
        self.assertEqual(self.evaluate(candidate=candidate, require_holdout=True)["assessment"],
                         "unknown")
        # Building-set data may describe itself when no independent validation is requested.
        meta = metadata()
        meta.update(used_for_model_building=True, purpose="calibration")
        self.assertEqual(self.evaluate(meta=meta)["assessment"], "supported")

    def test_relabelling_observations_preserves_acquisition_lineage(self):
        renamed = [dict(row, id=f"new_{i}") for i, row in enumerate(reversed(self.rows))]
        used = metadata()
        used["acquisition_id"] = "bench.session_1"
        report = self.evaluate(rows=renamed, meta=used, require_holdout=True)
        self.assertEqual(report["assessment"], "unknown")
        self.assertIn("training_acquisition_reused", [v["code"] for v in report["obligations"]])
        used.pop("acquisition_id")
        self.assertEqual(self.evaluate(meta=used, require_holdout=True)["assessment"], "unknown")

    def test_inputs_are_not_mutated(self):
        candidate, meta = model(), metadata()
        before = deepcopy((candidate, meta, self.rows))
        self.evaluate(candidate=candidate, meta=meta)
        self.assertEqual((candidate, meta, self.rows), before)

    def test_bad_csv_and_duplicate_observation_identity_are_rejected(self):
        for raw in (b"id,x,y\n", b"x,id,y\na,1,2\n",
                    b"id,x,y\na,1,2\na,2,3\n", b"id,x,y\na,1,2,3\n",
                    b"id,x,y\na,1,nan\n", b"id,x,y\na,1,inf\n",
                    b"id,x,y\n a,1,2\n", b"id,x,y\n\n", b"id,x,y\na,1,\xff\n"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                read_observations(raw)

    def test_direct_rows_and_bad_limits_cannot_bypass_exact_parsing(self):
        for kwargs in ({"rows": [{"id": "r1", "x": 1.0, "y": "1"}]},
                       {"tolerance": "-0.1"}, {"domain": ["10", "0"]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.evaluate(**kwargs)


if __name__ == "__main__":
    unittest.main()
