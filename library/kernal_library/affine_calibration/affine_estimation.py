"""Exact finite-data affine estimation and independent residual checks."""

from fractions import Fraction
import time

import cvc5
from cvc5 import Kind

from .quantity_math import exact, parse_exact


def _rows(rows, weights=None):
    if not isinstance(rows, list) or not rows:
        raise ValueError("nonempty_estimation_material_required")
    if weights is None:
        weights = ["1"] * len(rows)
    if len(weights) != len(rows):
        raise ValueError("one_precision_weight_per_observation_required")
    parsed = [
        (parse_exact(r["x"]), parse_exact(r["y"]), parse_exact(w)) for r, w in zip(rows, weights)
    ]
    if any(w <= 0 for _, _, w in parsed):
        raise ValueError("positive_precision_weights_required")
    return parsed


def _remaining(deadline):
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("estimation_budget_exhausted")


def least_squares(rows, weights=None, *, deadline=None):
    """Return the unique centered WLS solution, or a scoped rank deficiency."""
    parsed = _rows(rows, weights)
    _remaining(deadline)
    total = sum(w for _, _, w in parsed)
    mx = sum(w * x for x, _, w in parsed) / total
    my = sum(w * y for _, y, w in parsed) / total
    xx, xy = Fraction(0), Fraction(0)
    for x, y, w in parsed:
        _remaining(deadline)
        xx += w * (x - mx) ** 2
        xy += w * (x - mx) * (y - my)
    if xx == 0:
        return {
            "assessment": "unknown",
            "reason": "parameters_not_identifiable",
            "scope": "given_development_rows_and_square_loss",
        }
    slope = xy / xx
    return {
        "assessment": "supported",
        "slope": exact(slope),
        "intercept": exact(my - slope * mx),
        "criterion": "weighted_least_squares" if weights is not None else "least_squares",
        "parameter_uncertainty": "not_evaluated",
        "basis_type": "method_support",
    }


def check_least_squares(rows, candidate, weights=None, *, deadline=None):
    """Independently check raw moments, normal equations and strict convexity.

    With S=sum(w), B=sum(wx), A=sum(wx^2), D=SA-B^2, stationarity gives
    Q(a+u,b+v)-Q(a,b)=S(v+B*u/S)^2+(D/S)*u^2. S,D>0 establish uniqueness
    of the finite optimization result, not identification of physical truth.
    """
    parsed = _rows(rows, weights)
    a, b = parse_exact(candidate["slope"]), parse_exact(candidate["intercept"])
    s = bx = axx = r0 = r1 = loss = Fraction(0)
    residuals = []
    for row, (x, y, w) in zip(rows, parsed):
        _remaining(deadline)
        r = a * x + b - y
        s += w
        bx += w * x
        axx += w * x * x
        r0 += w * r
        r1 += w * x * r
        loss += w * r * r
        residuals.append({"id": row["id"], "residual": exact(r), "weight": exact(w)})
    determinant = s * axx - bx * bx
    valid = s > 0 and determinant > 0 and r0 == r1 == 0
    return {
        "assessment": "supported" if valid else "unknown",
        "reason": "exact_square_loss_certificate" if valid else "estimation_certificate_failed",
        "moments": {"S": exact(s), "B": exact(bx), "A": exact(axx), "D": exact(determinant)},
        "normal_equations": [exact(r0), exact(r1)],
        "objective": exact(loss),
        "residuals": residuals,
        "unique_finite_minimum": valid,
        "rule": "stationarity_and_positive_quadratic_identity_v1",
        "scope": "saved_numerical_rows_and_weights",
        "basis_type": "method_support",
    }


def residual_feasibility(rows, tolerance, *, timeout_ms=1000):
    """Find a rational witness for finite affine residual constraints (QF-LRA)."""
    parsed = _rows(rows)
    eps = parse_exact(tolerance)
    if eps < 0:
        raise ValueError("nonnegative_residual_tolerance_required")
    if type(timeout_ms) is not int or timeout_ms < 1:
        raise ValueError("positive_timeout_required")
    tm = cvc5.TermManager()
    solver = cvc5.Solver(tm)
    solver.setLogic("QF_LRA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(timeout_ms))
    a, b = (tm.mkConst(tm.getRealSort(), name) for name in ("slope", "intercept"))
    constraints = []
    for x, y, _ in parsed:
        response = tm.mkTerm(Kind.ADD, tm.mkTerm(Kind.MULT, tm.mkReal(exact(x)), a), b)
        for op, endpoint in ((Kind.GEQ, y - eps), (Kind.LEQ, y + eps)):
            formula = tm.mkTerm(op, response, tm.mkReal(exact(endpoint)))
            constraints.append(str(formula))
            solver.assertFormula(formula)
    result = solver.checkSat()
    record = {
        "solver": "cvc5",
        "version": cvc5.__version__,
        "fragment": "QF_LRA",
        "result": str(result),
        "timeout_ms": timeout_ms,
        "query": "(set-logic QF_LRA)\n(declare-const slope Real)\n(declare-const intercept Real)\n"
        + "".join("(assert " + c + ")\n" for c in constraints)
        + "(check-sat)\n",
        "tolerance": exact(eps),
        "scope": "finite_development_constraints",
        "physical_noise_bound_claimed": False,
        "basis_type": "method_support",
    }
    if result.isSat():
        candidate = {
            "slope": exact(solver.getValue(a).getRealValue()),
            "intercept": exact(solver.getValue(b).getRealValue()),
        }
        checked = check_residuals(rows, candidate, tolerance)
        return {
            **candidate,
            "assessment": checked["assessment"],
            "certificate": checked,
            "solver": record,
            "criterion": "finite_residual_feasibility",
            "unique_parameters_claimed": False,
            "parameter_uncertainty": "not_evaluated",
        }
    return {
        "assessment": "counterexample" if result.isUnsat() else "unknown",
        "reason": "finite_constraints_infeasible" if result.isUnsat() else "solver_unknown",
        "solver": record,
        "global_goal_impossibility_claimed": False,
    }


def check_residuals(rows, candidate, tolerance):
    eps = parse_exact(tolerance)
    if eps < 0:
        raise ValueError("nonnegative_residual_tolerance_required")
    a, b = parse_exact(candidate["slope"]), parse_exact(candidate["intercept"])
    values = [
        {"id": row["id"], "residual": exact(a * x + b - y)}
        for row, (x, y, _) in zip(rows, _rows(rows))
    ]
    maximum = max(abs(parse_exact(r["residual"])) for r in values)
    return {
        "assessment": "supported" if maximum <= eps else "counterexample",
        "rows": values,
        "max_abs_error": exact(maximum),
        "tolerance": exact(eps),
        "scope": "finite_saved_rows",
        "basis_type": "method_support",
    }


def fit(inputs, parameters):
    request = dict(inputs["request"])
    acquisition = request.pop("acquisition_id", None)
    result = least_squares(**request)
    if acquisition is not None:
        if not isinstance(acquisition, str) or not acquisition.strip():
            raise ValueError("Expected an acquisition identifier")
        result["training_acquisition_ids"] = [acquisition]
    if result["assessment"] == "supported":
        result["certificate"] = check_least_squares(request["rows"], result, request.get("weights"))
    return {"report": result}


def residual(inputs, parameters):
    return {"report": residual_feasibility(**inputs["request"], **parameters)}
