"""Evaluate a defined affine model against finite, explicitly scoped observations.

The arithmetic describes the supplied rows. It does not infer a population error
bound, statistical independence, or validity outside the recorded circumstances.
"""

from __future__ import annotations

import csv
import io
from copy import deepcopy
from fractions import Fraction
from typing import Any

from .quantity_math import affine_value, exact, parse_exact, unit_transform


def _observations(rows: Any) -> list[dict[str, str]]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("observations must be a nonempty list")
    result, seen = [], set()
    for position, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != {"id", "x", "y"}:
            raise ValueError(f"observation {position + 1} must contain id, x and y")
        identity = row["id"]
        if (
            not isinstance(identity, str)
            or not identity
            or identity != identity.strip()
            or identity in seen
        ):
            raise ValueError("observation IDs must be nonempty, unpadded and unique")
        if any(not isinstance(row[key], str) for key in ("x", "y")):
            raise ValueError("observation coordinates must be exact strings")
        result.append(
            {"id": identity, "x": exact(parse_exact(row["x"])), "y": exact(parse_exact(row["y"]))}
        )
        seen.add(identity)
    return result


def read_observations(raw: bytes) -> list[dict[str, str]]:
    """Read strict UTF-8 CSV; malformed records never become missing samples."""
    if not isinstance(raw, bytes):
        raise ValueError("observation material must contain bytes")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
        header = next(reader, None)
        if header != ["id", "x", "y"]:
            raise ValueError("observation CSV requires the exact header id,x,y")
        rows = []
        for line, fields in enumerate(reader, 2):
            if len(fields) != 3:
                raise ValueError(f"observation CSV row {line} needs three fields")
            rows.append(dict(zip(header, fields)))
    except (UnicodeError, csv.Error) as exc:
        raise ValueError(f"invalid observation CSV: {exc}") from exc
    return _observations(rows)


def _domain(value: Any, label: str) -> tuple[Fraction, Fraction]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(f"{label} must be a finite closed interval")
    low, high = map(parse_exact, value)
    if low > high:
        raise ValueError(f"{label} is empty")
    return low, high


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _identities(value: Any) -> bool:
    return (
        isinstance(value, list)
        and all(_text(item) and item == item.strip() for item in value)
        and len(set(value)) == len(value)
    )


def evaluate_model(
    model: dict[str, Any],
    rows: list[dict[str, str]],
    metadata: dict[str, Any],
    *,
    domain: list[str],
    tolerance: str,
    claim: str = "sample_agreement",
    require_measured: bool = False,
    require_holdout: bool = False,
) -> dict[str, Any]:
    """Compare all observations, converting their coordinates to the model.

    ``domain`` uses model input coordinates; ``tolerance`` and residuals use
    model output *differences*. Reference uncertainty or applicability gaps
    preserve the descriptive arithmetic but prevent scientific acceptance.
    """
    if not isinstance(model, dict) or not isinstance(metadata, dict):
        raise ValueError("model and observation metadata must be objects")
    if type(require_measured) is not bool or type(require_holdout) is not bool:
        raise ValueError("observation requirements must be booleans")
    observations = _observations(rows)
    lo, hi = _domain(domain, "evaluation domain")
    mlo, mhi = _domain(model.get("domain"), "model domain")
    slope = parse_exact(model.get("slope"))
    intercept = parse_exact(model.get("intercept"))
    limit = parse_exact(tolerance)
    if limit < 0:
        raise ValueError("observation tolerance must be nonnegative")

    obligations: list[dict[str, Any]] = []

    def missing(code: str, message: str, **details: Any) -> None:
        obligations.append({"code": code, "assessment": "unknown", "message": message, **details})

    scope = {
        "kind": "finite_observations",
        "claim": claim,
        "observation_ids": [row["id"] for row in observations],
        "subject": metadata.get("subject"),
        "environment": metadata.get("environment"),
        "origin": metadata.get("origin"),
        "purpose": metadata.get("purpose"),
        "source": metadata.get("source"),
        "domain": [exact(lo), exact(hi)],
        "input_port": deepcopy(model.get("input")),
        "output_port": deepcopy(model.get("output")),
        "domain_meaning": "admissible inputs, not a claim of observation coverage",
        "statistical_independence": "not_inferred",
        "generalization": "not_claimed",
    }
    result: dict[str, Any] = {
        "assessment": "unknown",
        "basis_type": "method_support",
        "reason": "observation_applicability_open",
        "scope": scope,
        "count": len(observations),
        "tolerance": exact(limit),
        "rows": [],
        "observations": deepcopy(observations),
        "max_abs_error": None,
        "mse": None,
        "obligations": obligations,
        "metadata": deepcopy(metadata),
    }
    if claim != "sample_agreement":
        result.update(assessment="unsupported", reason="unsupported_empirical_claim")
        missing(
            "unsupported_empirical_claim",
            "Finite observations do not establish this requested claim.",
        )
        return result
    for field in ("subject", "environment"):
        if not _text(model.get(field)) or not _text(metadata.get(field)):
            missing(field + "_missing", f"The model and material must identify {field}.")
        elif model[field] != metadata[field]:
            missing(field + "_mismatch", f"The observations and model refer to different {field}.")
    if not _text(metadata.get("source")):
        missing("source_missing", "The observation source must be recorded.")
    origin = metadata.get("origin")
    if origin not in ("measured", "simulation", "synthetic"):
        missing("origin_missing", "The material origin must have an explicit meaning.")
    if require_measured and origin != "measured":
        missing(
            "measured_data_required",
            "This claim requires measured observations; this material does not supply them.",
        )
    if metadata.get("purpose") not in ("validation", "illustration", "calibration"):
        missing("purpose_missing", "The analysis role of the observations is required.")
    reference = metadata.get("reference_uncertainty")
    if reference != "negligible":
        missing(
            "reference_uncertainty_open",
            "The finite comparison does not model uncertain reference coordinates.",
            declared=reference,
        )
    elif not _text(metadata.get("reference_uncertainty_basis")):
        missing(
            "reference_uncertainty_basis_missing",
            "Negligible reference uncertainty needs an explicit scoped basis.",
        )
    if not (mlo <= lo <= hi <= mhi):
        missing(
            "model_domain_not_covering_request",
            "The model's declared domain does not cover the requested evaluation domain.",
        )

    if require_holdout:
        # Use acquisition identity across row renumbering, sorting and re-export.
        # An evaluation from the same acquisition can describe its rows but
        # cannot support this independent-acquisition claim.
        acquisition = metadata.get("acquisition_id")
        building = model.get("training_acquisition_ids")
        if not _text(acquisition) or not _identities(building):
            missing(
                "acquisition_lineage_missing",
                "Both the evaluation acquisition and known model-building acquisitions are required.",
            )
        elif acquisition in building:
            missing(
                "training_acquisition_reused",
                "The same acquisition supplied observations to model building.",
                acquisition=acquisition,
            )
        scope["acquisition_id"] = acquisition
        if metadata.get("purpose") != "validation":
            missing("validation_data_required", "Holdout evaluation requires validation material.")
        if metadata.get("used_for_model_building") is not False:
            missing(
                "holdout_declaration_missing",
                "The material must be declared unused for fitting, selection and threshold tuning.",
            )
        training = set()
        for owner, values in (
            ("material", metadata.get("training_observation_ids")),
            ("model", model.get("training_observation_ids", [])),
        ):
            if not _identities(values):
                missing(
                    "training_identities_missing",
                    "Known model-building observation identities must be recorded.",
                    owner=owner,
                )
            else:
                training.update(values)
        overlap = sorted(training.intersection(scope["observation_ids"]))
        if overlap:
            missing(
                "observations_reused_for_model_building",
                "Evaluation observations also contributed to model building.",
                ids=overlap,
            )

    try:
        x_transform = unit_transform(metadata.get("input_port"), model.get("input"))
        y_transform = unit_transform(metadata.get("output_port"), model.get("output"))
    except (KeyError, TypeError, ValueError) as exc:
        missing(
            "observation_interface_mismatch",
            "Observation quantity kinds, roles and units must match the model.",
            diagnostic=str(exc),
        )
        return result
    result["coordinate_transforms"] = {"input": x_transform, "output": y_transform}
    residuals = []
    for row in observations:
        x = affine_value(x_transform["slope"], x_transform["intercept"], row["x"])
        y = affine_value(y_transform["slope"], y_transform["intercept"], row["y"])
        predicted = affine_value(slope, intercept, x)
        residual = y - predicted
        within = lo <= x <= hi and mlo <= x <= mhi
        if not within:
            missing(
                "observation_outside_domain",
                "This observation lies outside the requested or declared model domain.",
                observation_id=row["id"],
                converted_x=exact(x),
            )
        result["rows"].append(
            {
                **row,
                "model_x": exact(x),
                "model_y": exact(y),
                "prediction": exact(predicted),
                "residual": exact(residual),
                "within_domain": within,
            }
        )
        residuals.append(residual)
    maximum = max(map(abs, residuals))
    result.update(
        max_abs_error=exact(maximum),
        mse=exact(sum((r * r for r in residuals), Fraction(0)) / len(residuals)),
        calculation_assessment="supported" if maximum <= limit else "counterexample",
    )
    if not obligations:
        result.update(
            assessment=result["calculation_assessment"],
            basis_type="empirical_support" if origin == "measured" else "method_support",
            reason="finite_observations_within_tolerance"
            if maximum <= limit
            else "finite_observation_counterexample",
        )
    return result


def run(inputs, parameters):
    return {"report": evaluate_model(**inputs["request"], **parameters)}
