"""Scientific boundary tests for exact affine quantities and uncertain inputs."""

from fractions import Fraction
import unittest

from kernal_library.affine_calibration.quantity_math import (
    QuantityMathError, adapt_model, affine_range, affine_value, approximation_bound,
    check_affine_equivalence, check_approximation_bound, check_model_adaptation,
    compose_error_bounds, exact,
    parse_exact, propagate_affine, unit_transform,
)


def port(kind="temperature", role="point", scale="1", offset="0", dimension="K"):
    return {"kind": kind, "role": role, "dimension": dimension,
            "unit": {"kind": kind, "dimension": dimension,
                     "scale": scale, "offset": offset}}


def model(slope="1", intercept="0", domain=None):
    return {"slope": slope, "intercept": intercept,
            "domain": domain or ["0", "100"]}


class QuantityMathTests(unittest.TestCase):
    def test_exact_constants_do_not_pass_through_machine_float(self):
        self.assertEqual(parse_exact("273.15"), Fraction(5463, 20))
        self.assertEqual(exact("-10/20"), "-1/2")
        huge = "1" + "0" * 100
        self.assertEqual(exact(huge + ".125"), str(int(huge) * 8 + 1) + "/8")
        for value in (True, 0.1, "nan", "inf", "1/0", "1e3", "1/2/3", None):
            with self.subTest(value=value), self.assertRaises(QuantityMathError):
                parse_exact(value)

    def test_point_and_difference_offsets_are_separate(self):
        celsius, kelvin = port(offset="273.15"), port()
        point = unit_transform(celsius, kelvin)
        self.assertEqual(affine_value(**point, x="20"), Fraction(5863, 20))
        delta = unit_transform(port(role="difference", offset="273.15"),
                               port(role="difference"))
        self.assertEqual(delta, {"slope": "1", "intercept": "0"})
        with self.assertRaisesRegex(QuantityMathError, "role_mismatch"):
            unit_transform(celsius, port(role="difference"))

    def test_same_dimension_does_not_authorize_kind_conversion(self):
        with self.assertRaisesRegex(QuantityMathError, "kind_mismatch"):
            unit_transform(port(kind="energy", dimension="ML2T-2"),
                           port(kind="torque", dimension="ML2T-2"))
        bad = port()
        bad["unit"]["kind"] = "different"
        with self.assertRaisesRegex(QuantityMathError, "unit_port_kind_mismatch"):
            unit_transform(bad, port())
        with self.assertRaisesRegex(QuantityMathError, "positive_unit_scale"):
            unit_transform(port(scale="0"), port())

    def test_adaptation_preserves_entire_target_domain_and_threshold(self):
        source = {**model(), "input": port(offset="273.15"),
                  "output": port(offset="273.15")}
        target = adapt_model(source, port(), port(), ["273.15", "373.15"])
        self.assertEqual(target["slope"], "1")
        self.assertEqual(target["intercept"], "0")
        self.assertEqual(affine_value(**target["input_transform"], x="293.15"), 20)
        with self.assertRaisesRegex(QuantityMathError, "domain_not_covered"):
            adapt_model(source, port(), port(), ["273", "373.15"])

    def test_negative_model_slope_and_zero_width_domain(self):
        self.assertEqual(affine_range("-2", "3", ["1/2", "2"]),
                         [Fraction(-1), Fraction(2)])
        self.assertEqual(affine_range("0", "3", ["2", "2"]), [3, 3])
        with self.assertRaisesRegex(QuantityMathError, "empty_domain"):
            affine_range("1", "0", ["2", "1"])

    def test_approximation_bound_is_global_for_affine_models_only(self):
        candidate, reference = model("101/100", "-1/5"), model()
        result = approximation_bound(candidate, reference, ["0", "100"], "1/2")
        self.assertEqual(result["max_error"], "4/5")
        self.assertEqual(result["assessment"], "counterexample")
        self.assertEqual(result["witness"]["x"], "100")
        self.assertEqual(approximation_bound(candidate, reference, ["0", "100"],
                                             "4/5")["assessment"], "supported")
        with self.assertRaisesRegex(QuantityMathError, "domain_not_covered"):
            approximation_bound(candidate, reference, ["-1", "100"])

    def test_error_composition_accounts_for_amplification_and_domain(self):
        result = compose_error_bounds("0.1", "0", "100", ["0", "2"], ["0", "1.1"])
        self.assertEqual(result["bound"], "10")
        self.assertEqual(result["assessment"], "conditional")
        self.assertIn("downstream_lipschitz_bound", result["required_premises"])
        with self.assertRaisesRegex(QuantityMathError, "intermediate_domain_not_covered"):
            compose_error_bounds("0.1", "0", "100", ["0", "1"], ["0", "1.1"])
        with self.assertRaisesRegex(QuantityMathError, "nonnegative"):
            compose_error_bounds("-1", "0", "1", ["0", "1"], ["0", "1"])

    def test_shared_input_covariance_is_not_treated_as_independence(self):
        covariance = [["4", "4"], ["4", "4"]]
        cancelled = propagate_affine("-1", "0", ["10", "10"], covariance)
        self.assertEqual(cancelled["mean"], "0")
        self.assertEqual(cancelled["variance"], "0")
        doubled = propagate_affine("1", "0", ["10", "10"], covariance)
        self.assertEqual(doubled["variance"], "16")
        self.assertEqual(doubled["standard_uncertainty"], "4")
        self.assertNotIn("coverage_probability", doubled)

    def test_covariance_must_be_complete_symmetric_and_psd(self):
        for matrix, message in (([["1"]], "complete_two"),
                                ([["1", "0"], ["1", "1"]], "not_symmetric"),
                                ([["1", "2"], ["2", "1"]], "not_positive"),
                                ([["-1", "0"], ["0", "1"]], "not_positive")):
            with self.subTest(matrix=matrix), self.assertRaisesRegex(QuantityMathError, message):
                propagate_affine("1", "0", ["0", "0"], matrix)
        with self.assertRaises(QuantityMathError):
            propagate_affine("1", "0", ["0", "0"], [["1", None], [None, "1"]])

    def test_nonrational_standard_uncertainty_remains_exact_expression(self):
        result = propagate_affine("1", "0", ["0", "0"],
                                  [["1", "0"], ["0", "1"]])
        self.assertEqual(result["variance"], "2")
        self.assertEqual(result["standard_uncertainty"], "sqrt(2)")

    def test_solver_checks_affine_adaptation_independently(self):
        source = {**model("2", "3"), "input": port(offset="273.15"),
                  "output": port(offset="273.15")}
        target = adapt_model(source, port(), port(), ["273.15", "373.15"])
        expected = {**model("2", "-270.15", ["273.15", "373.15"]), "input": port(), "output": port()}
        checked = check_affine_equivalence(target, expected, target["domain"])
        self.assertEqual(checked["result"], "unsat")
        self.assertIn("QF_LRA", checked["query"])
        expected["intercept"] = "-270"
        self.assertEqual(check_affine_equivalence(target, expected, target["domain"])["result"], "sat")

    def test_error_bound_converts_the_reference_output_unit(self):
        metres = port(kind="length", dimension="L")
        cm = port(kind="length", dimension="L", scale="0.01")
        left = {**model(domain=["0", "1"]), "input": metres, "output": metres}
        right = dict(left, output=cm)
        self.assertEqual(approximation_bound(left, right, ["0", "1"], "0")["max_error"], "99/100")
        self.assertEqual(check_approximation_bound(left, right, ["0", "1"], "0")["result"], "sat")

    def test_solver_rejects_incorrect_error_bound(self):
        candidate, reference = model("101/100", "-1/5"), model()
        exact_bound = approximation_bound(candidate, reference, ["0", "100"])["max_error"]
        self.assertEqual(check_approximation_bound(candidate, reference, ["0", "100"],
                                                  exact_bound)["result"], "unsat")
        checked = check_approximation_bound(candidate, reference, ["0", "100"], "1/2")
        self.assertEqual(checked["result"], "sat")
        self.assertIsNotNone(checked["counterexample"])

    def test_nested_source_adaptation_rejects_changed_final_coefficient(self):
        source = {**model("3/2", "-7/3"), "input": port(offset="273.15"),
                  "output": port(scale="2", offset="273.15")}
        domain = ["273.15", "373.15"]
        adapted = adapt_model(source, port(), port(), domain)
        result = check_model_adaptation(source, adapted, port(), port(), domain)
        self.assertEqual(result["result"], "unsat")
        adapted["intercept"] = exact(parse_exact(adapted["intercept"]) + Fraction(1, 1000))
        result = check_model_adaptation(source, adapted, port(), port(), domain)
        self.assertEqual(result["result"], "sat")


if __name__ == "__main__":
    unittest.main()
