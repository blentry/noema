"""Minimum-cost discrete heat-pump schedule for a single thermal zone."""

from decimal import Decimal, localcontext
from math import inf, nextafter


def _decimal(value):
    return Decimal(str(value))


def run(inputs, parameters):
    with localcontext() as context:
        context.prec = 50
        return {"answer": _solve(inputs["problem"])}


def _solve(problem):
    step = _decimal(problem["step_h"])
    initial = _decimal(problem["initial_c"])
    capacity = _decimal(problem["capacity_kwh_per_k"])
    loss = _decimal(problem["loss_kw_per_k"])
    lower = _decimal(problem["occupied_min_c"])
    upper = _decimal(problem["occupied_max_c"])
    choices = sorted({_decimal(power) for power in problem["power_choices_kw"]})
    occupied = problem["occupied"]
    if step <= 0 or capacity <= 0 or loss < 0 or lower > upper:
        raise ValueError("Invalid time step, thermal constants, or comfort interval")

    # Constant forcing gives an exponential approach to equilibrium.
    # With no heat loss, the temperature instead changes linearly.
    response = step / capacity
    if loss:
        response = (1 - (-loss * step / capacity).exp()) / loss

    slots = []
    required = [False] * (len(occupied) + 1)
    for hour, values in enumerate(zip(
        problem["outdoor_c"], problem["gains_kw"], problem["cop"],
        problem["power_cap_kw"], problem["tariff_yuan_kwh"], occupied,
        strict=True,
    )):
        outdoor, gain, cop, cap, tariff = map(_decimal, values[:5])
        if values[5]:
            required[hour] = required[hour + 1] = True
        actions = [
            (power, loss * outdoor + cop * power + gain, step * power * tariff)
            for power in choices if power <= cap
        ]
        if not actions:
            raise ValueError(f"No allowed power setting in slot {hour}")
        slots.append(actions)

    def end_temperature(start, forcing):
        return start + response * (forcing - loss * start)

    # The transition increases with both starting temperature and heat input.
    # Maximizing the heat input in every slot gives the reachable upper envelope.
    warmest = initial
    for boundary in range(len(required)):
        elapsed = step * boundary
        if required[boundary] and warmest < lower and elapsed == int(elapsed):
            reported = float(warmest)
            if _decimal(reported) < warmest:
                reported = nextafter(reported, inf)
            if _decimal(reported) < lower:
                return {
                    "status": "infeasible",
                    "boundary_h": int(elapsed),
                    "temperature_upper_bound_c": reported,
                }
        if boundary < len(slots):
            forcing = max(action[1] for action in slots[boundary])
            warmest = end_temperature(warmest, forcing)

    best = None

    def search(hour, powers, temperatures, cost):
        nonlocal best
        current = temperatures[-1]
        # A slot cannot overshoot either endpoint under constant forcing.
        if required[hour] and not lower <= current <= upper:
            return
        if hour == len(slots):
            if best is None or cost < best[0]:
                best = (cost, powers, temperatures)
            return
        for power, forcing, cost_increment in slots[hour]:
            search(
                hour + 1, powers + (power,),
                temperatures + (end_temperature(current, forcing),),
                cost + cost_increment,
            )

    search(0, (), (initial,), Decimal(0))
    if best is None:
        raise ValueError(
            "No feasible schedule and no expressible occupied integer-hour "
            "upper bound below the comfort minimum"
        )
    cost, powers, temperatures = best
    return {
        "status": "optimal",
        "power_kw": [float(power) for power in powers],
        "boundary_c": [float(value) for value in temperatures],
        "energy_kwh": float(step * sum(powers)),
        "peak_kw": float(max(powers, default=0)),
        "cost_yuan": float(cost),
    }
