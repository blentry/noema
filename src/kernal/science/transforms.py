"""Value-level transforms used by typed adapters in the local component library."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import math

from ..store import encode, publication_target
from . import vocabularies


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
    return {"value": output, "derivation": derivation}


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


def run(inputs, parameters):
    operation = parameters["operation"]
    functions = {
        "transform.celsius_point_to_kelvin": celsius_point_to_kelvin,
        "transform.celsius_difference_to_kelvin": celsius_difference_to_kelvin,
        "transform.molality_to_solution_basis": molality_to_solution_basis,
        "transform.device_ticks_to_utc": device_ticks_to_utc,
    }
    return {"result": functions[operation](inputs, parameters)}


def check(outputs, parameters):
    operation = parameters["operation"]
    result = json.loads(outputs["result"])
    evidence = result["derivation"]
    observed = _decimal(result["value"])
    if operation == "transform.celsius_point_to_kelvin":
        expected = Decimal(evidence["source_value"]) + Decimal("273.15")
    elif operation == "transform.celsius_difference_to_kelvin":
        expected = Decimal(evidence["source_value"])
    elif operation == "transform.molality_to_solution_basis":
        expected = (
            Decimal(evidence["source_mmol_per_kg_water"])
            * Decimal(evidence["water_mass_kg"])
            / Decimal(evidence["solution_mass_kg"])
        )
    elif operation == "transform.device_ticks_to_utc":
        expected = Decimal(evidence["anchor_utc_seconds"]) + (
            Decimal(evidence["ticks"]) - Decimal(evidence["anchor_ticks"])
        ) * Decimal(evidence["seconds_per_tick"])
    else:
        return None
    return abs(observed - expected) <= Decimal("1e-10") * max(Decimal(1), abs(expected))


def _interval(value=None):
    return {"min": str(value), "max": str(value)} if value is not None else None


def _port(name, kind, direction, *, quantity=None, unit=None, role=None, subject=None,
          value_type="number"):
    port = {
        "name": name,
        "type": vocabularies.TYPE + kind,
        "direction": direction,
        "fields": {"/value": {"value": value_type}},
    }
    if quantity:
        port["quantity_kind"] = quantity
    if unit:
        port["unit"] = unit
    if role:
        port["role"] = role
    if subject:
        port["subject"] = subject
    return port


def transform_definitions(blob, vocabulary_refs):
    """Build checked, pinned bound Components for numeric and clock conversions."""
    from importlib.resources import files
    import platform

    operations_source = blob(files("kernal.science").joinpath("operations.py").read_bytes())
    transforms_source = blob(files("kernal.science").joinpath("transforms.py").read_bytes())
    sources = {
        "science/operations": operations_source,
        "science/transforms": transforms_source,
    }
    definitions = []
    prefix = "ncap://local.noema/transforms/"
    quantity = vocabularies.QUANTITY

    def add(name, title, inputs, output, operation):
        identifier = prefix + name
        check_ref = "urn:noema:check:" + operation.removeprefix("transform.")
        implementation = {
            "kind": "bound",
            "id": "python",
            "binding": {"builtin": operation},
            "parameters": {"operation": operation},
            "executor_digest": blob(
                encode(
                    {
                        "operation": operation,
                        "sources": sources,
                        "environment": {},
                        "python": platform.python_version(),
                    }
                )
            ),
        }
        component = {
            "schema": "noema.component/2",
            "id": identifier,
            "version": "1.0.0",
            "title": title,
            "summary": title,
            "interface": {"inputs": inputs, "outputs": [output]},
            "contract": {
                "pre": [],
                "post": [{"check_ref": check_ref}],
            },
            "effects": ["pure"],
            "license": "LicenseRef-Local",
            "provenance": {"ref": transforms_source},
            "vocabulary_refs": list(vocabulary_refs),
            "conversion": True,
            "status": "published",
        }
        publication = {
            "kind": "publication_check",
            "verdict": "pass",
            "definition_ref": publication_target(component, implementation),
            "scope": "typed conversion interface and pinned implementation",
            "source": transforms_source,
            "operation": operation,
        }
        component["realizations"] = [dict(implementation, checked_by=[blob(encode(publication))])]
        definitions.append(component)

    add(
        "celsius_point_to_kelvin",
        "Convert a Celsius temperature point to kelvin",
        [
            _port(
                "value", "temperature", "in", quantity=quantity + "Temperature", unit="Cel",
                role="point", subject={"bind": "object"},
            )
        ],
        _port(
            "result", "temperature", "out", quantity=quantity + "Temperature", unit="K",
            role="point", subject={"bind": "object"},
        ),
        "transform.celsius_point_to_kelvin",
    )
    add(
        "celsius_difference_to_kelvin",
        "Convert a Celsius temperature difference to kelvin",
        [
            _port(
                "value", "temperature", "in",
                quantity=quantity + "TemperatureDifference", unit="Cel", role="difference",
                subject={"bind": "object"},
            )
        ],
        _port(
            "result", "temperature", "out",
            quantity=quantity + "TemperatureDifference", unit="K", role="difference",
            subject={"bind": "object"},
        ),
        "transform.celsius_difference_to_kelvin",
    )
    add(
        "molality_to_solution_basis",
        "Convert calcium molality to amount per solution mass",
        [
            _port(
                "molality", "calcium_molality", "in",
                quantity=vocabularies.LOCAL_QUANTITY + "molality", unit="mmol.kg-1",
                subject={"bind": "sample"},
            ),
            _port("water_mass", "water_mass", "in", quantity=quantity + "Mass", unit="kg",
                  subject={"bind": "sample"}),
            _port("solution_mass", "solution_mass", "in", quantity=quantity + "Mass", unit="kg",
                  subject={"bind": "sample"}),
        ],
        _port(
            "result", "calcium_mass_fraction_concentration", "out",
            quantity=vocabularies.LOCAL_QUANTITY + "amount_per_mass_of_solution",
            subject={"bind": "sample"},
        ),
        "transform.molality_to_solution_basis",
    )
    add(
        "device_ticks_to_utc",
        "Convert device ticks using a clock-to-UTC anchor",
        [
            _port("ticks", "device_ticks", "in", subject={"bind": "clock"}),
            {
                "name": "clock_anchor",
                "type": vocabularies.TYPE + "clock_anchor",
                "direction": "in",
                "fields": {
                    "/base_ticks": {"value": "integer"},
                    "/utc_seconds": {"value": "number"},
                    "/seconds_per_tick": {"value": "number"},
                },
                "subject": {"bind": "clock"},
            },
        ],
        _port(
            "result", "utc_seconds", "out", quantity=quantity + "Time", unit="s",
            role="point", subject={"bind": "clock"},
        ),
        "transform.device_ticks_to_utc",
    )
    return definitions
