from decimal import Decimal


def _close(value, expected):
    return abs(Decimal(str(value)) - expected) <= Decimal("1e-10") * max(Decimal(1), abs(expected))


def celsius_point_to_kelvin(outputs, parameters):
    r = outputs["result"]
    return _close(r["value"], Decimal(r["derivation"]["source_value"]) + Decimal("273.15"))


def celsius_difference_to_kelvin(outputs, parameters):
    r = outputs["result"]
    return _close(r["value"], Decimal(r["derivation"]["source_value"]))


def molality_to_solution_basis(outputs, parameters):
    r = outputs["result"]
    data = r["derivation"]
    expected = (
        Decimal(data["source_mmol_per_kg_water"])
        * Decimal(data["water_mass_kg"])
        / Decimal(data["solution_mass_kg"])
    )
    return _close(r["value"], expected)


def device_ticks_to_utc(outputs, parameters):
    r = outputs["result"]
    d = r["derivation"]
    expected = Decimal(d["anchor_utc_seconds"]) + (
        Decimal(d["ticks"]) - Decimal(d["anchor_ticks"])
    ) * Decimal(d["seconds_per_tick"])
    return _close(r["value"], expected)
