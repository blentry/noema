"""The executable and numerical acceptance portions of the bundled components."""

from __future__ import annotations

import json
import math

from .. import affine_estimation, empirical, equation, int_function, quantity_math
from ..store import encode
from . import control, statistics, transforms


def affine_fit(rows, weights=None, acquisition_id=None):
    fit = affine_estimation.least_squares(rows, weights)
    if acquisition_id is not None:
        if not isinstance(acquisition_id, str) or not acquisition_id.strip():
            raise ValueError("Expected an acquisition identifier")
        fit["training_acquisition_ids"] = [acquisition_id]
    if fit["assessment"] == "supported":
        fit["certificate"] = affine_estimation.check_least_squares(rows, fit, weights)
    return fit


def verify_function(spec, source, timeout_ms=5000):
    verdict, query, witness = int_function.verify_source(
        spec, source, spec["name"], spec["parameters"], timeout_ms
    )
    return {"status": verdict, "verification": query, "counterexample": witness}


def synthesize_function(spec, grammar, timeout_ms=5000):
    return int_function.synthesize(spec, grammar, timeout_ms)


# Each calculation has one structured request input and one typed result.
CALCULATIONS = {
    "solve_integer": equation.solve,
    "verify_function": verify_function,
    "synthesize_function": synthesize_function,
    "convert_units": quantity_math.unit_transform,
    "adapt_affine": quantity_math.adapt_model,
    "bound_affine_error": quantity_math.approximation_bound,
    "propagate_covariance": quantity_math.propagate_affine,
    "fit_affine": affine_fit,
    "residual_feasibility": affine_estimation.residual_feasibility,
    "evaluate_observations": empirical.evaluate_model,
}

TRANSFORMS = {
    "transform.celsius_point_to_kelvin": transforms.celsius_point_to_kelvin,
    "transform.celsius_difference_to_kelvin": transforms.celsius_difference_to_kelvin,
    "transform.molality_to_solution_basis": transforms.molality_to_solution_basis,
    "transform.device_ticks_to_utc": transforms.device_ticks_to_utc,
}


def execute(op_id: str, inputs: dict[str, bytes], parameters: dict) -> dict[str, bytes]:
    if op_id in TRANSFORMS:
        values = {name: json.loads(raw) for name, raw in inputs.items()}
        result = TRANSFORMS[op_id](values, parameters)
        return {"result": encode(result)}
    if op_id == "calibrate_sensor":
        sign = json.loads(inputs["calibration"])["sign"]
        if type(sign) is not int or sign not in (-1, 1):
            raise ValueError("calibration must set sign to +1 or -1")
        return {"sensor": encode({"sign": sign})}
    if op_id == "misra1a_fit":
        result = statistics.fit_misra(inputs["observations"])
    elif op_id == "rollout":
        result = control.rollout(json.loads(inputs["model"]), json.loads(inputs["sensor"]))
        return {"trace": encode(result)}
    elif op_id in {"cartpole_summary", "line_follower_summary"}:
        result = control.summarize(op_id.removesuffix("_summary"), json.loads(inputs["trace"]))
    else:
        function = CALCULATIONS[op_id]
        request = json.loads(inputs["request"])
        if not isinstance(request, dict):
            raise ValueError("Calculation request must be a JSON object")
        if set(request).intersection(parameters):
            raise ValueError("Calculation request redefines fixed parameters")
        result = function(**request, **parameters)
    return {"report": encode(result)}


def _assess(check_ref, outputs):
    if check_ref.startswith("urn:noema:check:"):
        canonical = check_ref.removeprefix("urn:noema:check:")
        operation = "transform." + canonical
        if operation in TRANSFORMS:
            return transforms.check(outputs, {"operation": operation})
        check_ref = canonical
    if check_ref == "material.present":
        return bool(outputs) and all(len(b) > 0 for b in outputs.values())
    if check_ref == "control.sensor_direction":
        sign = json.loads(outputs["sensor"])["sign"]
        return type(sign) is int and sign in (-1, 1)
    if check_ref == "control.integrated":
        trace = json.loads(outputs["trace"])
        control.summarize(trace["subject"], trace)
        return True
    report = json.loads(outputs["report"])
    if check_ref in {"control.cartpole", "control.line_follower"}:
        subject = check_ref.removeprefix("control.")
        if report["subject"] != subject or report["samples"] != 251 or report["period_s"] != 0.020:
            return False
        if subject == "cartpole":
            return report["late_peak_deg"] <= 0.5 and report["peak_travel_m"] <= 0.20
        return report["late_peak_m"] <= 0.005 and report["peak_travel_m"] <= 0.070
    if check_ref == "statistics.misra1a_reference":
        return (
            report["data_sha256"] == statistics.MISRA_DATA_DIGEST
            and report["samples"] == 14
            and report["input_property"] == "pressure"
            and report["output_property"] == "volume"
            and all(
                math.isclose(report[k], v, rel_tol=1e-8)
                for k, v in statistics.MISRA_REFERENCE.items()
            )
        )
    operation = check_ref.removeprefix("math.")
    if check_ref != f"math.{operation}" or operation not in CALCULATIONS:
        return None
    if operation == "solve_integer":
        return report["status"] == "unique" and report["substitution_checked"] is True
    if operation in {"verify_function", "synthesize_function"}:
        if report["status"] == "unknown":
            return None
        return report["status"] == "verified" and report["verification"]["result"] == "unsat"
    if operation == "convert_units":
        return quantity_math.parse_exact(report["slope"]) > 0 and "intercept" in report
    if operation == "adapt_affine":
        return all(key in report for key in ("domain", "slope", "intercept", "input", "output"))
    if report["assessment"] in {"unknown", "conditional", "unsupported"}:
        return None
    if operation == "fit_affine":
        return (
            report["assessment"] == "supported" and report["certificate"]["unique_finite_minimum"]
        )
    return report["assessment"] == "supported"


def assess(check_ref: str, outputs: dict[str, bytes], parameters: dict) -> bool | None:
    """Unknown checker or unsupported conditions yield no evidence."""
    checker_name = check_ref.removeprefix("urn:noema:check:")
    known = {
        "control.cartpole",
        "control.line_follower",
        "control.sensor_direction",
        "control.integrated",
        "material.present",
        "statistics.misra1a_reference",
        *(name.removeprefix("transform.") for name in TRANSFORMS),
    }
    if parameters or (
        checker_name not in known and checker_name not in {"math." + op for op in CALCULATIONS}
    ):
        return None
    try:
        return _assess(check_ref, outputs)
    except (KeyError, ValueError, TypeError, ArithmeticError):
        return False
