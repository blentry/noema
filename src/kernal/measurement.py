"""Check a finite measurement and its uncertainty against a particular output coordinate."""

from fractions import Fraction
from decimal import Decimal
import json
from .semantics import _pointer
from .evidence import content_key
from .store import Problem


def _object(store, ref, kind):
    try:
        obj = store.get(ref)
    except (KeyError, TypeError, ValueError) as exc:
        raise Problem("invalid_request", f"Unreadable {kind} evidence") from exc
    if not isinstance(obj, dict) or obj.get("kind") != kind:
        raise Problem("invalid_request", f"Expected structured {kind} evidence")
    return obj


def _number(value):
    if isinstance(value, bool):
        raise ValueError("Boolean measurement")
    return Fraction(str(value))


def dependencies(store, oracle):
    """Return the immutable observations and calibration records used for validation."""
    measured = _object(store, oracle["measurement_ref"], "measurement")
    error = _object(store, oracle["uncertainty_ref"], "absolute_error_bound")
    calibration = _object(store, error["calibration_ref"], "calibration")
    return {
        "measurement_ref": oracle["measurement_ref"],
        "measurement_material_ref": measured["material_ref"],
        "uncertainty_ref": oracle["uncertainty_ref"],
        "calibration_ref": error["calibration_ref"],
        "calibration_basis_ref": calibration["basis_ref"],
    }


def comparison(store, case, outputs=None):
    """Return a decision with guard bands for the stipulated absolute error bound."""
    oracle = store.get(store.get(case["oracle_ref"])["blob_ref"])
    return compare_reference(
        store,
        oracle,
        store.get(case["component_ref"])["interface"]["outputs"],
        [store.get(r) for r in case["material_refs"]],
        outputs,
    )


def compare_reference(store, oracle, output_ports, materials, outputs=None):
    """Check the same empirical evidence for a project deliverable or component use."""
    if not isinstance(oracle, dict):
        raise Problem("invalid_request", "Expected a validation comparison")
    try:
        obs = _object(store, oracle["measurement_ref"], "measurement")
        error = _object(store, oracle["uncertainty_ref"], "absolute_error_bound")
        raw = json.loads(store.read(obs["material_ref"]), parse_float=Decimal)
        val = _number(_pointer(raw, obs["pointer"]))
        radius = _number(error["bound"])
        tolerance = _number(oracle["absolute_tolerance"])
        subject = obs["subject"]
        unit = obs["unit"]
        coordinate = oracle["output_port"]
        pointer = oracle["output_pointer"]
        calibration = _object(store, error["calibration_ref"], "calibration")
        store.read(calibration["basis_ref"])
        if (
            error["measurement_ref"] != oracle["measurement_ref"]
            or error["unit"] != unit
            or calibration["unit"] != unit
            or calibration["instrument"] != obs["instrument"]
            or not all(
                isinstance(v, str) and v.strip()
                for v in (subject, unit, obs["instrument"], obs["acquisition_id"], obs["method"])
            )
            or min(tolerance, radius) < 0
        ):
            raise ValueError("Measurement, calibration and uncertainty scope must agree")
        observation_key = content_key(store, obs["material_ref"])
        if any(
            content_key(store, material["blob_ref"]) == observation_key
            or material.get("acquisition_id") == obs["acquisition_id"]
            for material in materials
        ):
            raise ValueError("The reference observation also supplied the calculation")
        port = next(p for p in output_ports if p["name"] == coordinate)
        facet = port if pointer == "" else port["fields"][pointer]
        coordinates = ("role", "property_ref", "quantity_kind", "frame_ref", "positive_direction",
                       "environment_ref", "geometry_ref", "protocol_ref")
        if (
            any(obs.get(key) != facet.get(key, port.get(key)) for key in coordinates)
            or facet.get("unit") != unit
            or facet.get("subject", port.get("subject", {})).get("instance") != subject
        ):
            raise ValueError(
                "Measurement and model output require matching physical coordinates, subject and unit"
            )
        if outputs is None:
            return None
        residual = abs(_number(_pointer(outputs[coordinate], pointer)) - val)
        if residual + radius <= tolerance:
            return True
        if residual - radius > tolerance:
            return False
        return None
    except (ValueError, TypeError, IndexError, ZeroDivisionError, KeyError, StopIteration) as exc:
        raise Problem("invalid_request", f"Invalid validation comparison: {exc}") from exc
