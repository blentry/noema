"""Finite arithmetic, independent certificates and a published NIST reference."""

from fractions import Fraction
import hashlib
from pathlib import Path
import time
import unittest

from kernal_library.affine_calibration.affine_estimation import least_squares, check_least_squares, residual_feasibility, check_residuals


def rows(xs, ys):
    return [{"id": str(i), "x": str(x), "y": str(y)} for i, (x, y) in enumerate(zip(xs, ys))]


class AffineEstimationTests(unittest.TestCase):
    def test_exact_affine_solution_and_independent_certificate(self):
        data = rows([0, 1, 2], [1, 3, 5])
        result = least_squares(data)
        self.assertEqual((result["slope"], result["intercept"]), ("2", "1"))
        certificate = check_least_squares(data, result)
        self.assertEqual(certificate["normal_equations"], ["0", "0"])
        self.assertTrue(certificate["unique_finite_minimum"])

    def test_two_distinct_inputs_are_enough_for_point_estimation(self):
        result = least_squares(rows([0, 2], [1, 5]))
        self.assertEqual(result["assessment"], "supported")
        self.assertEqual(result["parameter_uncertainty"], "not_evaluated")
        self.assertNotIn("residual_variance", result)

    def test_rank_deficiency_does_not_claim_global_impossibility(self):
        result = least_squares(rows([1, 1], [2, 3]))
        self.assertEqual(result["reason"], "parameters_not_identifiable")
        feasible = residual_feasibility(rows([1, 1], [2, 3]), "1")
        self.assertEqual(feasible["assessment"], "supported")
        self.assertFalse(feasible["unique_parameters_claimed"])

    def test_constant_response_and_negative_slope_are_allowed(self):
        for ys, a, b in [([3, 3, 3], "0", "3"), ([4, 2, 0], "-2", "4")]:
            fitted = least_squares(rows([0, 1, 2], ys))
            self.assertEqual((fitted["slope"], fitted["intercept"]), (a, b))

    def test_weighted_solution_matches_hand_derived_normal_equations(self):
        data = rows([0, 1, 2], [0, 1, 3])
        fitted = least_squares(data, ["1", "1", "4"])
        self.assertEqual((fitted["slope"], fitted["intercept"]), ("11/7", "-4/21"))
        self.assertEqual(check_least_squares(data, fitted, ["1", "1", "4"])["objective"], "4/21")

    def test_common_weight_scale_preserves_parameter_estimate(self):
        data = rows([0, 1, 2], [0, 1, 3])
        self.assertEqual(least_squares(data, ["1", "1", "4"]), least_squares(data, ["3/7", "3/7", "12/7"]))

    def test_certificate_rejects_changed_coefficients_rows_and_weights(self):
        data = rows([0, 1, 2], [0, 1, 3])
        fit = least_squares(data, ["1", "1", "4"])
        self.assertEqual(check_least_squares(data, {**fit, "slope": "1"}, ["1", "1", "4"])["assessment"], "unknown")
        self.assertEqual(check_least_squares(data, fit)["assessment"], "unknown")
        self.assertEqual(check_least_squares(rows([0, 1, 2], [1, 1, 3]), fit, ["1", "1", "4"])["assessment"], "unknown")

    def test_nonpositive_or_incomplete_precision_is_not_silently_equal_weighted(self):
        for weights in (["1", "0"], ["1", "-1"], ["1"]):
            with self.assertRaises(ValueError):
                least_squares(rows([0, 1], [0, 1]), weights)

    def test_large_exact_coordinates_and_small_fractional_slope(self):
        x = 10 ** 100
        data = rows([x, x + 1, x + 2], [Fraction(x, 7), Fraction(x + 1, 7), Fraction(x + 2, 7)])
        fitted = least_squares(data)
        self.assertEqual((fitted["slope"], fitted["intercept"]), ("1/7", "0"))
        self.assertTrue(check_least_squares(data, fitted)["unique_finite_minimum"])

    def test_residual_feasibility_succeeds_where_square_loss_candidate_fails(self):
        data = rows([0, 1, 2], [0, 0, 3])
        self.assertEqual(check_residuals(data, least_squares(data), "4/5")["assessment"], "counterexample")
        feasible = residual_feasibility(data, "4/5")
        self.assertEqual(feasible["assessment"], "supported")
        self.assertEqual(check_residuals(data, feasible, "4/5")["assessment"], "supported")
        self.assertFalse(feasible["solver"]["physical_noise_bound_claimed"])

    def test_infeasibility_is_only_about_saved_constraints(self):
        result = residual_feasibility(rows([1, 1], [0, 3]), "1")
        self.assertEqual(result["reason"], "finite_constraints_infeasible")
        self.assertEqual(result["solver"]["result"], "unsat")
        self.assertFalse(result["global_goal_impossibility_claimed"])

    def test_exact_zero_tolerance(self):
        data = rows([0, 1, 2], [1, 3, 5])
        result = residual_feasibility(data, "0")
        self.assertEqual((result["slope"], result["intercept"]), ("2", "1"))

    def test_expired_estimation_budget_is_execution_failure(self):
        with self.assertRaises(TimeoutError):
            least_squares(rows([0, 1], [1, 3]), deadline=time.monotonic() - 1)

    def test_nist_norris_certified_numerical_reference(self):
        raw = (Path(__file__).parent / "fixtures/Norris.dat").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), "5ab6906c68a9c4b2eb1661c0cd7d2a09f5a469a6d4e05b6b691f190f5f7b944f")
        data = []
        for line in raw.decode().split("Data:       y          x", 1)[1].splitlines():
            fields = line.split()
            if fields:
                y, x = fields
                data.append({"id": str(len(data)), "x": x, "y": y})
        self.assertEqual(len(data), 36)
        fitted = least_squares(data)
        # The published certification is rounded; rational calculations are not.
        for value, reference in ((fitted["slope"], "1.00211681802045"),
                                 (fitted["intercept"], "-0.262323073774029"),
                                 (check_least_squares(data, fitted)["objective"], "26.6173985294224")):
            self.assertLess(abs(Fraction(value) - Fraction(reference)), Fraction(1, 10 ** 12))


if __name__ == "__main__":
    unittest.main()
