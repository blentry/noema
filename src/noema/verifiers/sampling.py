"""Exact conditional inference for a pinned sample drawn without replacement."""

from fractions import Fraction
from math import comb

from noema import material_values
from noema.scope_evidence import (
    _claim_params,
    _expect_properties,
    _json_material,
    _value_key,
    claim_predicate,
    json_digest,
    n,
    require,
)


def sample_result(raw, params):
    """Invert an exact hypergeometric upper tail for a preselected sample without replacement."""
    require(
        set(params)
        == {"port", "input", "population_ref", "sample_ids", "alpha", "minimum_fraction"},
        "Incomplete finite-population sampling protocol",
    )
    require(isinstance(raw, dict), "Expected raw population and observations")
    rows = raw["observations"]
    require(
        isinstance(rows, list)
        and rows
        and all(
            isinstance(row, dict)
            and set(row) == {"id", "success"}
            and isinstance(row["id"], str)
            and type(row["success"]) is bool
            for row in rows
        ),
        "Expected observations with definite binary outcomes",
    )
    ids = params["sample_ids"]
    require(
        isinstance(ids, list) and ids == [row["id"] for row in rows] and len(set(ids)) == len(ids),
        "Missing, repeated or unplanned sampling units",
    )
    population = raw["population"]
    require(
        isinstance(population, list)
        and all(isinstance(i, str) and i for i in population)
        and len(population) == len(set(population))
        and set(ids) <= set(population),
        "The sample must belong to a unique finite population",
    )

    require(
        json_digest(population) == params["population_ref"],
        "Population differs from the fixed protocol",
    )
    alpha, minimum = (material_values.number(params[k]) for k in ("alpha", "minimum_fraction"))
    require(0 < alpha < 1 and 0 < minimum <= 1, "Invalid sampling confidence or target")
    size, n, k = len(population), len(rows), sum(r["success"] for r in rows)
    # Under the null K < N*minimum, the largest upper-tail probability occurs
    # at the largest admissible K. Test that value, with exact integer counts.
    product = size * minimum
    null_max = (product.numerator - 1) // product.denominator
    count = sum(
        comb(null_max, i) * comb(size - null_max, n - i)
        for i in range(max(k, n - (size - null_max)), min(null_max, n) + 1)
    )
    p = Fraction(count, comb(size, n))
    return {
        "method": "finite_population_hypergeometric",
        "population_ref": params["population_ref"],
        "sample_ids": ids,
        "successes": k,
        "sample_size": n,
        "population_size": size,
        "null_max_successes": null_max,
        "p_value": str(p),
        "alpha": str(alpha),
        "minimum_fraction": str(minimum),
        "supported": p <= alpha,
        "premises": [
            "sample IDs selected uniformly without replacement before outcomes",
            "one correctly classified outcome per sampled unit, all sampled units retained",
        ],
    }


def prepare(case, load):
    f, spec = case.f, case.certificate
    require(len(case.claims) == 1 and case.expect == "pass", "Coverage proves one positive claim")
    (claim,) = case.claims
    predicate = claim_predicate(f, claim)
    params = _claim_params(f, claim)
    _expect_properties(f, spec, ())
    require(
        predicate is not None
        and predicate.value == case.verifier.assertion["relation"]
        and case.scope_kind == n("FixedMaterialScope"),
        "Population inference requires a fixed sample and uncertainty axis",
    )
    material = case.materials[params["input"]]
    sample = _json_material(f, material, load)
    case.certificate_basis.update(inputMaterial=material, source=f.one(material, "source"))
    return {"sample": sample, "parameters": params}, params["port"], ""


def run(values, parameters):
    request = values["request"]
    sample = request["sample"]
    if _value_key(sample) != _value_key(values["actual"]):
        return {
            "report": {
                "decision": {
                    "verdict": "unknown",
                    "code": "unverified_certificate",
                    "detail": "Reported observations differ from the fixed input sample",
                }
            }
        }
    try:
        result = sample_result(sample, request["parameters"])
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        return {
            "report": {
                "decision": {
                    "verdict": "unknown",
                    "code": "unverified_certificate",
                    "detail": str(exc),
                }
            }
        }
    certificate = {
        "method": result["method"],
        "populationDigest": result["population_ref"],
        "sampleIds": result["sample_ids"],
        "successes": result["successes"],
        "sampleSize": result["sample_size"],
        "populationSize": result["population_size"],
        "nullMaxSuccesses": result["null_max_successes"],
        "pValue": result["p_value"],
        "alpha": result["alpha"],
        "minimumFraction": result["minimum_fraction"],
        "inference": "conditional_on_sampling_design",
    }
    decision = (
        {
            "verdict": "pass",
            "code": "conditional_on_sampling_design",
            "conditions": result["premises"],
        }
        if result["supported"]
        else {
            "verdict": "unknown",
            "code": "unverified_certificate",
            "detail": "The sample does not establish the requested success fraction",
        }
    )
    return {"report": {"decision": decision, "certificate": certificate}}
