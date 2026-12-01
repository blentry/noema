"""Exact affine quantity calculations with explicit domains and evidence boundaries.

These functions consume checked semantic projections. They establish arithmetic
relations, never physical applicability, empirical error bounds or probabilities.
The supported real models have rational constants; arithmetic uses no floats.
"""

from __future__ import annotations

from fractions import Fraction
from math import isqrt
import re
from typing import Any

import cvc5
from cvc5 import Kind


class QuantityMathError(ValueError):
    """A supplied quantity projection is outside the operation's contract."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def parse_exact(value: Any) -> Fraction:
    """Read a finite rational value without interpreting a machine float."""
    if isinstance(value, Fraction):
        return value
    if type(value) is int:
        return Fraction(value)
    if not isinstance(value, str) or not re.fullmatch(
        r"-?(?:0|[1-9][0-9]*)(?:[.][0-9]+|/-?(?:0|[1-9][0-9]*))?", value
    ):
        raise QuantityMathError("invalid_exact_number")
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise QuantityMathError("invalid_exact_number") from exc


def exact(value: Any) -> str:
    number = parse_exact(value)
    return (
        str(number.numerator)
        if number.denominator == 1
        else f"{number.numerator}/{number.denominator}"
    )


def _domain(value: Any) -> tuple[Fraction, Fraction]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise QuantityMathError("finite_closed_domain_required")
    lower, upper = map(parse_exact, value)
    if lower > upper:
        raise QuantityMathError("empty_domain")
    return lower, upper


def _contains(scope: Any, required: Any) -> bool:
    lower, upper = _domain(scope)
    rlower, rupper = _domain(required)
    return lower <= rlower <= rupper <= upper


def _model(model: Any, domain: Any) -> tuple[Fraction, Fraction]:
    if not isinstance(model, dict) or not {"slope", "intercept", "domain"} <= model.keys():
        raise QuantityMathError("affine_model_required")
    if not _contains(model["domain"], domain):
        raise QuantityMathError("model_domain_not_covered")
    return parse_exact(model["slope"]), parse_exact(model["intercept"])


def affine_value(slope: Any, intercept: Any, x: Any) -> Fraction:
    return parse_exact(slope) * parse_exact(x) + parse_exact(intercept)


def affine_range(slope: Any, intercept: Any, domain: Any) -> list[Fraction]:
    lower, upper = _domain(domain)
    return sorted([affine_value(slope, intercept, lower), affine_value(slope, intercept, upper)])


def _port(port: Any) -> tuple[str, str, str, Fraction, Fraction]:
    if not isinstance(port, dict) or not isinstance(port.get("unit"), dict):
        raise QuantityMathError("quantity_port_required")
    unit = port["unit"]
    kind, dimension, role = (port.get(k) for k in ("kind", "dimension", "role"))
    if (
        not isinstance(kind, str)
        or not kind
        or not isinstance(dimension, str)
        or not dimension
        or role not in ("point", "difference")
    ):
        raise QuantityMathError("quantity_port_required")
    if unit.get("kind") != kind or unit.get("dimension") != dimension:
        raise QuantityMathError("unit_port_kind_mismatch")
    scale, offset = parse_exact(unit.get("scale")), parse_exact(unit.get("offset"))
    if scale <= 0:
        raise QuantityMathError("positive_unit_scale_required")
    return kind, dimension, role, scale, offset


def unit_transform(source_port: Any, target_port: Any) -> dict[str, str]:
    """Map source numeric coordinates into target for the same kind/role."""
    sk, sd, sr, scale_s, offset_s = _port(source_port)
    tk, td, tr, scale_t, offset_t = _port(target_port)
    if sk != tk:
        raise QuantityMathError("quantity_kind_mismatch")
    if sd != td:
        raise QuantityMathError("quantity_dimension_mismatch")
    if sr != tr:
        raise QuantityMathError("quantity_role_mismatch")
    return {
        "slope": exact(scale_s / scale_t),
        "intercept": exact((offset_s - offset_t) / scale_t if sr == "point" else 0),
    }


def adapt_model(model: Any, input_port: Any, output_port: Any, domain: Any) -> dict:
    """Compose input/output coordinate maps without narrowing the requested domain."""
    if (
        not isinstance(model, dict)
        or not {"input", "output", "slope", "intercept", "domain"} <= model.keys()
    ):
        raise QuantityMathError("affine_model_required")
    lower, upper = _domain(domain)
    into = unit_transform(input_port, model["input"])
    out = unit_transform(model["output"], output_port)
    provider_domain = affine_range(into["slope"], into["intercept"], domain)
    slope, intercept = _model(model, provider_domain)
    a, b = parse_exact(into["slope"]), parse_exact(into["intercept"])
    c, d = parse_exact(out["slope"]), parse_exact(out["intercept"])
    return {
        **model,
        "input": input_port,
        "output": output_port,
        "slope": exact(c * slope * a),
        "intercept": exact(c * (slope * b + intercept) + d),
        "domain": [exact(lower), exact(upper)],
        "source_domain": [exact(v) for v in _domain(model["domain"])],
        "input_transform": into,
        "output_transform": out,
    }


def _comparable(left, right, domain):
    """Compare in the left model's coordinates. Bare affine maps use numerical coordinates."""
    if not any(k in m for m in (left, right) for k in ("input", "output")):
        return right
    if any(not {"input", "output"} <= m.keys() for m in (left, right)):
        raise QuantityMathError("both_model_coordinate_systems_required")
    return adapt_model(right, left["input"], left["output"], domain)


def approximation_bound(model: Any, reference: Any, domain: Any, tolerance: Any = None) -> dict:
    """Exact maximum absolute difference of two affine models on a closed interval."""
    lower, upper = _domain(domain)
    slope, intercept = _model(model, domain)
    reference = _comparable(model, reference, domain)
    rslope, rintercept = _model(reference, domain)
    errors = [(x, affine_value(slope - rslope, intercept - rintercept, x)) for x in (lower, upper)]
    witness, signed = max(errors, key=lambda pair: abs(pair[1]))
    bound = abs(signed)
    threshold = None if tolerance is None else parse_exact(tolerance)
    if threshold is not None and threshold < 0:
        raise QuantityMathError("nonnegative_tolerance_required")
    return {
        "assessment": "supported" if threshold is None or bound <= threshold else "counterexample",
        "claim": "affine_difference_bound",
        "error_coordinate": ({"unit": model["output"]["unit"], "role": "difference"}
                             if "output" in model else "numerical"),
        "max_error": exact(bound),
        "domain": [exact(lower), exact(upper)],
        "witness": {"x": exact(witness), "signed_error": exact(signed)},
        "tolerance": None if threshold is None else exact(threshold),
        "scope": "exact declared affine models on the finite closed domain",
        "basis_type": "method_support",
    }


def compose_error_bounds(
    epsilon1: Any, epsilon2: Any, lipschitz: Any, intermediate_domain: Any, required_domain: Any
) -> dict:
    """Conditional L*e1+e2 rule; caller supplies scientific premises and both images.

    required_domain must contain f(D) union f_hat(D). intermediate_domain is the
    domain supporting the downstream bound and Lipschitz premise. This function
    checks numeric domain inclusion; it does not establish either premise.
    """
    e1, e2, constant = map(parse_exact, (epsilon1, epsilon2, lipschitz))
    if min(e1, e2, constant) < 0:
        raise QuantityMathError("nonnegative_error_and_lipschitz_required")
    if not _contains(intermediate_domain, required_domain):
        raise QuantityMathError("intermediate_domain_not_covered")
    return {
        "assessment": "conditional",
        "bound": exact(constant * e1 + e2),
        "epsilon1": exact(e1),
        "epsilon2": exact(e2),
        "lipschitz": exact(constant),
        "intermediate_domain": [exact(v) for v in _domain(intermediate_domain)],
        "required_domain": [exact(v) for v in _domain(required_domain)],
        "required_premises": [
            "upstream_deterministic_error_bound",
            "downstream_deterministic_error_bound",
            "downstream_lipschitz_bound",
            "both_intermediate_images_covered",
            "compatible_metrics_and_quantity_roles",
        ],
        "rule": "triangle inequality and downstream Lipschitz continuity",
        "basis_type": "method_support",
    }


def propagate_affine(slope: Any, intercept: Any, means: Any, covariance: Any) -> dict:
    """Propagate X/E first and second moments through Y=aX+b+E exactly."""
    if not isinstance(means, (list, tuple)) or len(means) != 2:
        raise QuantityMathError("two_explicit_means_required")
    if (
        not isinstance(covariance, (list, tuple))
        or len(covariance) != 2
        or any(not isinstance(row, (list, tuple)) or len(row) != 2 for row in covariance)
    ):
        raise QuantityMathError("complete_two_by_two_covariance_required")
    mus = list(map(parse_exact, means))
    matrix = [list(map(parse_exact, row)) for row in covariance]
    vx, cross, reverse, ve = matrix[0][0], matrix[0][1], matrix[1][0], matrix[1][1]
    if cross != reverse:
        raise QuantityMathError("covariance_not_symmetric")
    if vx < 0 or ve < 0 or vx * ve < cross * cross:
        raise QuantityMathError("covariance_not_positive_semidefinite")
    a, b = parse_exact(slope), parse_exact(intercept)
    mean = a * mus[0] + b + mus[1]
    variance = a * a * vx + 2 * a * cross + ve
    nr, dr = isqrt(variance.numerator), isqrt(variance.denominator)
    standard = (
        exact(Fraction(nr, dr))
        if nr * nr == variance.numerator and dr * dr == variance.denominator
        else f"sqrt({exact(variance)})"
    )
    return {
        "assessment": "supported",
        "claim": "affine_moment_propagation",
        "mean": exact(mean),
        "variance": exact(variance),
        "standard_uncertainty": standard,
        "means": [exact(v) for v in mus],
        "covariance": [[exact(v) for v in row] for row in matrix],
        "coefficients": [exact(a), "1"],
        "offset": exact(b),
        "cross_term": exact(2 * a * cross),
        "scope": "fixed affine model and supplied finite second moments",
        "basis_type": "method_support",
    }


def _solver_record(left: Any, right: Any, domain: Any, timeout_ms: int, bound: Any = None) -> dict:
    a, b = _model(left, domain)
    right = _comparable(left, right, domain)
    c, d = _model(right, domain)
    lower, upper = _domain(domain)
    if type(timeout_ms) is not int or timeout_ms < 1:
        raise QuantityMathError("positive_timeout_required")
    tm = cvc5.TermManager()
    solver = cvc5.Solver(tm)
    solver.setLogic("QF_LRA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(timeout_ms))
    x = tm.mkConst(tm.getRealSort(), "x")

    def real(value):
        return tm.mkReal(exact(value))

    def affine(slope, intercept):
        return tm.mkTerm(Kind.ADD, tm.mkTerm(Kind.MULT, real(slope), x), real(intercept))

    lhs, rhs = affine(a, b), affine(c, d)
    if bound is None:
        violation = tm.mkTerm(Kind.DISTINCT, lhs, rhs)
    else:
        epsilon = parse_exact(bound)
        if epsilon < 0:
            raise QuantityMathError("nonnegative_tolerance_required")
        difference = tm.mkTerm(Kind.SUB, lhs, rhs)
        violation = tm.mkTerm(
            Kind.OR,
            tm.mkTerm(Kind.GT, difference, real(epsilon)),
            tm.mkTerm(Kind.LT, difference, real(-epsilon)),
        )
    formula = tm.mkTerm(
        Kind.AND,
        tm.mkTerm(Kind.LEQ, real(lower), x),
        tm.mkTerm(Kind.LEQ, x, real(upper)),
        violation,
    )
    solver.assertFormula(formula)
    result = solver.checkSat()
    query = (
        "(set-logic QF_LRA)\n(declare-const x Real)\n(assert " + str(formula) + ")\n(check-sat)\n"
    )
    return {
        "solver": "cvc5",
        "version": cvc5.__version__,
        "fragment": "QF_LRA",
        "result": str(result),
        "query": query,
        "counterexample": {"x": str(solver.getValue(x))} if result.isSat() else None,
        "purpose": "affine_equivalence" if bound is None else "affine_error_bound",
        "timeout_ms": timeout_ms,
        "basis_type": "method_support",
    }


def check_affine_equivalence(left: Any, right: Any, domain: Any, timeout_ms: int = 1000) -> dict:
    """UNSAT supports equality; SAT supplies a real counterexample in the domain."""
    return _solver_record(left, right, domain, timeout_ms)


def check_approximation_bound(
    model: Any, reference: Any, domain: Any, bound: Any, timeout_ms: int = 1000
) -> dict:
    """Independently check the declared whole-domain absolute-error bound."""
    return _solver_record(model, reference, domain, timeout_ms, bound)


def check_model_adaptation(
    source: Any,
    adapted: Any,
    input_port: Any,
    output_port: Any,
    domain: Any,
    timeout_ms: int = 1000,
) -> dict:
    """Check the final coefficients against nested source/unit operations in QF-LRA.

    This leaves composition to the solver, independently of adapt_model's
    coefficient calculation. Kind, role and entire source-domain checks precede
    the query. Object, environment and empirical applicability remain separate.
    """
    into = unit_transform(input_port, source["input"])
    out = unit_transform(source["output"], output_port)
    image = affine_range(into["slope"], into["intercept"], domain)
    a, b = _model(source, image)
    final_a, final_b = _model(adapted, domain)
    lo, hi = _domain(domain)
    if type(timeout_ms) is not int or timeout_ms < 1:
        raise QuantityMathError("positive_timeout_required")
    tm = cvc5.TermManager()
    solver = cvc5.Solver(tm)
    solver.setLogic("QF_LRA")
    solver.setOption("produce-models", "true")
    solver.setOption("tlimit-per", str(timeout_ms))
    x = tm.mkConst(tm.getRealSort(), "x")

    def affine(slope, intercept, argument):
        return tm.mkTerm(
            Kind.ADD,
            tm.mkTerm(Kind.MULT, tm.mkReal(exact(slope)), argument),
            tm.mkReal(exact(intercept)),
        )

    original = affine(
        out["slope"], out["intercept"], affine(a, b, affine(into["slope"], into["intercept"], x))
    )
    final = affine(final_a, final_b, x)
    formula = tm.mkTerm(
        Kind.AND,
        tm.mkTerm(Kind.LEQ, tm.mkReal(exact(lo)), x),
        tm.mkTerm(Kind.LEQ, x, tm.mkReal(exact(hi))),
        tm.mkTerm(Kind.DISTINCT, original, final),
    )
    solver.assertFormula(formula)
    result = solver.checkSat()
    return {
        "solver": "cvc5",
        "version": cvc5.__version__,
        "fragment": "QF_LRA",
        "result": str(result),
        "query": "(set-logic QF_LRA)\n(declare-const x Real)\n(assert "
        + str(formula)
        + ")\n(check-sat)\n",
        "counterexample": {"x": str(solver.getValue(x))} if result.isSat() else None,
        "purpose": "affine_unit_adaptation",
        "timeout_ms": timeout_ms,
        "basis_type": "method_support",
    }


def convert(inputs, parameters):
    return {"report": unit_transform(**inputs["request"], **parameters)}


def adapt(inputs, parameters):
    return {"report": adapt_model(**inputs["request"], **parameters)}


def bound_error(inputs, parameters):
    return {"report": approximation_bound(**inputs["request"], **parameters)}


def covariance(inputs, parameters):
    return {"report": propagate_affine(**inputs["request"], **parameters)}
