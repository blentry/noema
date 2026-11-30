"""Value-level transforms used by typed adapters in the local component library."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import math


def _decimal(value):
    if isinstance(value, dict):
        value = value["value"]
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("Expected one finite numeric value")
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Expected one finite numeric value") from error
    if not result.is_finite():
        raise ValueError("Expected one finite numeric value")
    return result


def _result(value, derivation):
    output = float(value)
    if not math.isfinite(output):
        raise ValueError("Converted value is outside the finite numeric range")
    return {"result": {"value": output, "derivation": derivation}}


def celsius_point_to_kelvin(inputs, parameters):
    source = _decimal(inputs["value"])
    return _result(
        source + Decimal("273.15"),
        {"source_value": str(source), "source_unit": "Cel", "target_unit": "K", "role": "point"},
    )


def celsius_difference_to_kelvin(inputs, parameters):
    source = _decimal(inputs["value"])
    return _result(
        source,
        {
            "source_value": str(source),
            "source_unit": "Cel",
            "target_unit": "K",
            "role": "difference",
        },
    )


def molality_to_solution_basis(inputs, parameters):
    concentration = _decimal(inputs["molality"])
    water_mass = _decimal(inputs["water_mass"])
    solution_mass = _decimal(inputs["solution_mass"])
    if concentration < 0 or water_mass <= 0 or solution_mass < water_mass:
        raise ValueError("Concentration and sample masses violate the declared basis")
    result = concentration * water_mass / solution_mass
    return _result(
        result,
        {
            "source_mmol_per_kg_water": str(concentration),
            "water_mass_kg": str(water_mass),
            "solution_mass_kg": str(solution_mass),
            "formula": "molality * water_mass / solution_mass",
        },
    )


def device_ticks_to_utc(inputs, parameters):
    ticks = _decimal(inputs["ticks"])
    anchor = inputs["clock_anchor"]
    base_ticks = _decimal(anchor["base_ticks"])
    utc_seconds = _decimal(anchor["utc_seconds"])
    seconds_per_tick = _decimal(anchor["seconds_per_tick"])
    if ticks != ticks.to_integral_value() or base_ticks != base_ticks.to_integral_value():
        raise ValueError("Device clock readings must be integer ticks")
    if seconds_per_tick <= 0:
        raise ValueError("Device clock rate must be positive")
    converted = utc_seconds + (ticks - base_ticks) * seconds_per_tick
    return _result(
        converted,
        {
            "ticks": str(ticks),
            "anchor_ticks": str(base_ticks),
            "anchor_utc_seconds": str(utc_seconds),
            "seconds_per_tick": str(seconds_per_tick),
        },
    )
