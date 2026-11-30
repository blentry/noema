from kernal_library import vocabularies


def _port(
    name, kind, direction, *, quantity=None, unit=None, role=None, subject=None, value_type="number"
):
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


def define(author):
    quantity = vocabularies.QUANTITY

    def add(name, title, inputs, output):
        author.add(
            "ncap://local.noema/transforms/" + name,
            title,
            inputs,
            output,
            author.checker(name),
            author.bound("convert.py", name),
            ["transforms", "math"],
            conversion=True,
        )

    add(
        "celsius_point_to_kelvin",
        "Convert a Celsius temperature point to kelvin",
        [
            _port(
                "value",
                "temperature",
                "in",
                quantity=quantity + "Temperature",
                unit="Cel",
                role="point",
                subject={"bind": "object"},
            )
        ],
        _port(
            "result",
            "temperature",
            "out",
            quantity=quantity + "Temperature",
            unit="K",
            role="point",
            subject={"bind": "object"},
        ),
    )
    add(
        "celsius_difference_to_kelvin",
        "Convert a Celsius temperature difference to kelvin",
        [
            _port(
                "value",
                "temperature",
                "in",
                quantity=quantity + "TemperatureDifference",
                unit="Cel",
                role="difference",
                subject={"bind": "object"},
            )
        ],
        _port(
            "result",
            "temperature",
            "out",
            quantity=quantity + "TemperatureDifference",
            unit="K",
            role="difference",
            subject={"bind": "object"},
        ),
    )
    add(
        "molality_to_solution_basis",
        "Convert calcium molality to amount per solution mass",
        [
            _port(
                "molality",
                "calcium_molality",
                "in",
                quantity=vocabularies.LOCAL_QUANTITY + "molality",
                unit="mmol.kg-1",
                subject={"bind": "sample"},
            ),
            _port(
                "water_mass",
                "water_mass",
                "in",
                quantity=quantity + "Mass",
                unit="kg",
                subject={"bind": "sample"},
            ),
            _port(
                "solution_mass",
                "solution_mass",
                "in",
                quantity=quantity + "Mass",
                unit="kg",
                subject={"bind": "sample"},
            ),
        ],
        _port(
            "result",
            "calcium_mass_fraction_concentration",
            "out",
            quantity=vocabularies.LOCAL_QUANTITY + "amount_per_mass_of_solution",
            subject={"bind": "sample"},
        ),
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
            "result",
            "utc_seconds",
            "out",
            quantity=quantity + "Time",
            unit="s",
            role="point",
            subject={"bind": "clock"},
        ),
    )
