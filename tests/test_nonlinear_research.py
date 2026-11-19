"""Statistical and scope checks for the bounded Misra1a model method."""

from pathlib import Path
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from kernal.empirical import read_observations
from kernal.nonlinear_input import DEVELOPMENT_IDS, EVALUATION_IDS, NIST_RAW_SHA256, REUSE_DOMAIN
from kernal.nonlinear_research import (
    CERTIFIED_RELATIVE_TOLERANCE,
    _check_nist_reference,
    _fit,
    _jacobian,
    _numbers,
    _predict,
)
from kernal.nonlinear_input import prepare_submission
from kernal.state import ResearchError


ROOT = Path(__file__).resolve().parents[1]
ROWS = read_observations((ROOT / "examples/nonlinear/Misra1a.csv").read_bytes())


class NonlinearRegressionTests(unittest.TestCase):
    def test_full_dataset_reproduces_nist_parameter_and_covariance_references(self):
        fit = _fit(ROWS)
        check = _check_nist_reference(fit)
        self.assertEqual(check["assessment"], "supported")
        self.assertLessEqual(max(check["relative_errors"].values()), CERTIFIED_RELATIVE_TOLERANCE)
        self.assertEqual(fit["degrees_of_freedom"], 12)
        self.assertEqual(fit["jacobian_rank"], 2)
        self.assertFalse(fit["interval_or_coverage_claimed"])

    def test_analytic_jacobian_matches_centered_finite_difference(self):
        x, _ = _numbers(ROWS)
        parameters = (238.9, 0.00055)
        analytic = _jacobian(parameters, x)
        numeric = np.empty_like(analytic)
        for column, value in enumerate(parameters):
            delta = abs(value) * 1e-5
            before = list(parameters)
            after = list(parameters)
            before[column] -= delta
            after[column] += delta
            numeric[:, column] = (_predict(after, x) - _predict(before, x)) / (2 * delta)
        np.testing.assert_allclose(analytic, numeric, rtol=1e-7, atol=1e-9)

    def test_fixed_partition_is_disjoint_and_reuse_domain_is_inside_source_domain(self):
        self.assertEqual(len(DEVELOPMENT_IDS), 7)
        self.assertEqual(len(EVALUATION_IDS), 7)
        self.assertFalse(set(DEVELOPMENT_IDS) & set(EVALUATION_IDS))
        self.assertEqual(set(DEVELOPMENT_IDS) | set(EVALUATION_IDS), {row["id"] for row in ROWS})
        x = [float(row["x"].split("/")[0]) / float(row["x"].split("/")[1])
             if "/" in row["x"] else float(row["x"]) for row in ROWS]
        self.assertLess(min(x), float(REUSE_DOMAIN[0]))
        self.assertGreater(max(x), float(REUSE_DOMAIN[1]))

    def test_upstream_source_digest_is_recorded_as_a_distinct_identity(self):
        self.assertEqual(len(NIST_RAW_SHA256), 64)
        digest = hashlib.sha256
        self.assertNotEqual(NIST_RAW_SHA256,
                            digest((ROOT / "examples/nonlinear/Misra1a.dat").read_bytes()).hexdigest())
        self.assertEqual(digest((ROOT / "examples/nonlinear/Misra1a.csv").read_bytes()).hexdigest(),
                         digest((ROOT / "src/kernal/datasets/Misra1a.csv").read_bytes()).hexdigest())
        self.assertEqual(digest((ROOT / "examples/nonlinear/Misra1a.dat").read_bytes()).hexdigest(),
                         digest((ROOT / "src/kernal/datasets/Misra1a.dat").read_bytes()).hexdigest())

    def test_installed_package_dataset_fallback_freezes_both_source_files(self):
        request = json.loads((ROOT / "examples/nonlinear/misra1a.json").read_text(encoding="utf-8"))
        request["nonlinear_quantity"]["archives"][0]["path"] = str(ROOT / "examples/nonlinear")
        request["nonlinear_quantity"].pop("data_path")
        with tempfile.TemporaryDirectory() as base:
            prepared = prepare_submission(request, Path(base))
        materials = {item["local_id"]: Path(item["path"]) for item in prepared["initial_materials"]}
        self.assertEqual(materials["dataset"], ROOT / "src/kernal/datasets/Misra1a.csv")
        self.assertEqual(materials["nist_source"], ROOT / "src/kernal/datasets/Misra1a.dat")

    def test_expired_budget_and_rank_deficient_jacobian_remain_open(self):
        with self.assertRaisesRegex(TimeoutError, "budget_exhausted"):
            _fit(ROWS, deadline=0)
        with patch("kernal.nonlinear_research._jacobian",
                   side_effect=lambda parameters, values: np.zeros((len(values), 2))):
            with self.assertRaisesRegex(ResearchError, "rank_deficient"):
                _fit(ROWS)

    def test_modified_dataset_bytes_are_rejected_before_research(self):
        request = json.loads((ROOT / "examples/nonlinear/misra1a.json").read_text(encoding="utf-8"))
        request["nonlinear_quantity"]["archives"][0]["path"] = str(ROOT / "examples/nonlinear")
        raw = (ROOT / "examples/nonlinear/Misra1a.csv").read_bytes() + b"\n"
        with tempfile.TemporaryDirectory() as base:
            changed = Path(base) / "changed.csv"
            changed.write_bytes(raw)
            request["nonlinear_quantity"]["data_path"] = str(changed)
            with self.assertRaisesRegex(ResearchError, "reviewed NIST-derived fixture"):
                prepare_submission(request, Path(base))


if __name__ == "__main__":
    unittest.main()
