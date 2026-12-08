"""Independent closed-form hydraulic and exhaustive optimality checker."""

from itertools import product
import math


_TOLERANCE = 1e-7
_ROW_FIELDS = {
    "pump_flow_m3_h",
    "pump_head_gain_m",
    "tank_end_m3",
    "service_pressure_head_m",
    "energy_kwh",
}


def _valid_problem(problem):
    required = {
        "demand_m3_h",
        "tariff_yuan_kwh",
        "step_h",
        "speeds",
        "source_head_m",
        "nominal_shutoff_head_m",
        "pump_curve_coefficient",
        "source_pipe_resistance",
        "tank_pipe_resistance",
        "service_pipe_resistance",
        "tank_base_head_m",
        "tank_area_m2",
        "tank_initial_m3",
        "tank_min_m3",
        "tank_max_m3",
        "tank_final_min_m3",
        "service_elevation_m",
        "service_min_pressure_head_m",
        "density_kg_m3",
        "gravity_m_s2",
        "wire_to_water_efficiency",
    }
    if not isinstance(problem, dict) or required - problem.keys():
        return False
    if problem.keys() - required - {"model"}:
        return False
    count = len(problem["demand_m3_h"]) if isinstance(problem["demand_m3_h"], list) else 0
    speeds = problem["speeds"]
    if not 1 <= count <= 8 or not isinstance(speeds, list) or not 2 <= len(speeds) <= 4:
        return False
    if not isinstance(problem["tariff_yuan_kwh"], list) or len(problem["tariff_yuan_kwh"]) != count:
        return False
    if len(speeds) ** count > 65536 or speeds[0] != 0:
        return False
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in speeds):
        return False
    if any(a >= b or b > 1 for a, b in zip(speeds, speeds[1:])):
        return False

    scalar_bounds = {
        "step_h": (0, 24, True),
        "source_head_m": (0, 200, False),
        "nominal_shutoff_head_m": (0, 200, True),
        "pump_curve_coefficient": (0, 1, True),
        "source_pipe_resistance": (0, 1, True),
        "tank_pipe_resistance": (0, 1, True),
        "service_pipe_resistance": (0, 1, False),
        "tank_base_head_m": (0, 200, False),
        "tank_area_m2": (0, 10000, True),
        "tank_initial_m3": (0, 100000, False),
        "tank_min_m3": (0, 100000, False),
        "tank_max_m3": (0, 100000, True),
        "tank_final_min_m3": (0, 100000, False),
        "service_elevation_m": (0, 1000, False),
        "service_min_pressure_head_m": (0, 200, False),
        "density_kg_m3": (500, 1500, False),
        "gravity_m_s2": (1, 20, False),
        "wire_to_water_efficiency": (0, 1, True),
    }
    for name, (low, high, open_low) in scalar_bounds.items():
        value = problem[name]
        if type(value) not in (int, float) or not math.isfinite(value):
            return False
        if value < low or (open_low and value == low) or value > high:
            return False
    for value in problem["demand_m3_h"]:
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 200:
            return False
    for value in problem["tariff_yuan_kwh"]:
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 2000:
            return False
    if not problem["tank_min_m3"] <= problem["tank_initial_m3"] <= problem["tank_max_m3"]:
        return False
    if not problem["tank_min_m3"] <= problem["tank_final_min_m3"] <= problem["tank_max_m3"]:
        return False
    if problem["pump_curve_coefficient"] + problem["source_pipe_resistance"] <= problem["tank_pipe_resistance"]:
        return False
    return not ("model" in problem and (not isinstance(problem["model"], str) or len(problem["model"]) > 4096))


def _quadratic_root(a, b, c):
    discriminant = b * b - 4 * a * c
    if discriminant < 0:
        return None
    return (-b + math.sqrt(discriminant)) / (2 * a)


def _pump_state(speed, tank_head, demand, problem):
    if speed == 0:
        return 0.0, 0.0
    total_resistance = problem["pump_curve_coefficient"] + problem["source_pipe_resistance"]
    tank_resistance = problem["tank_pipe_resistance"]
    available = (
        problem["source_head_m"]
        + problem["nominal_shutoff_head_m"] * speed**2
        - tank_head
    )
    if available + tank_resistance * demand**2 <= 0:
        return None

    below_a = total_resistance - tank_resistance
    below_b = 2 * tank_resistance * demand
    below_c = -(available + tank_resistance * demand**2)
    below = _quadratic_root(below_a, below_b, below_c)
    if below is not None and 0 <= below <= demand:
        flow = below
    else:
        above_a = total_resistance + tank_resistance
        above_b = -2 * tank_resistance * demand
        above_c = tank_resistance * demand**2 - available
        flow = _quadratic_root(above_a, above_b, above_c)
        if flow is None or flow < demand:
            return None
    head_gain = problem["nominal_shutoff_head_m"] * speed**2 - problem["pump_curve_coefficient"] * flow**2
    if head_gain < -_TOLERANCE:
        return None
    return flow, max(0.0, head_gain)


def _simulate(speeds, problem):
    volume = problem["tank_initial_m3"]
    rows = []
    cost = 0.0
    for demand, tariff, speed in zip(
        problem["demand_m3_h"], problem["tariff_yuan_kwh"], speeds, strict=True
    ):
        frozen_head = problem["tank_base_head_m"] + volume / problem["tank_area_m2"]
        state = _pump_state(speed, frozen_head, demand, problem)
        if state is None:
            return None
        flow, head_gain = state
        signed_tank_flow = flow - demand
        junction = frozen_head + problem["tank_pipe_resistance"] * signed_tank_flow * abs(signed_tank_flow)
        pressure = junction - problem["service_pipe_resistance"] * demand**2 - problem["service_elevation_m"]
        ending_volume = volume + signed_tank_flow * problem["step_h"]
        energy = (
            problem["density_kg_m3"]
            * problem["gravity_m_s2"]
            * flow
            * head_gain
            * problem["step_h"]
            / (3600 * 1000 * problem["wire_to_water_efficiency"])
        )
        if (
            ending_volume < problem["tank_min_m3"] - _TOLERANCE
            or ending_volume > problem["tank_max_m3"] + _TOLERANCE
            or pressure < problem["service_min_pressure_head_m"] - _TOLERANCE
        ):
            return None
        rows.append(
            {
                "pump_flow_m3_h": flow,
                "pump_head_gain_m": head_gain,
                "tank_end_m3": ending_volume,
                "service_pressure_head_m": pressure,
                "energy_kwh": energy,
            }
        )
        volume = ending_volume
        cost += tariff * energy
    if volume < problem["tank_final_min_m3"] - _TOLERANCE:
        return None
    return {"speeds": list(speeds), "hours": rows, "total_cost_yuan": cost}


def _close(actual, expected):
    return type(actual) in (int, float) and math.isfinite(actual) and abs(actual - expected) <= _TOLERANCE


def check(values, parameters):
    """Check feasibility, every reported value, full search coverage, and optimality."""
    del parameters
    try:
        dispatch = values["dispatch"]
        problem = dispatch["problem"]
        answer = dispatch["answer"]
        search = dispatch["search"]
        if not _valid_problem(problem):
            return False
        schedule_count = len(problem["speeds"]) ** len(problem["demand_m3_h"])
        if search != {
            "complete": True,
            "candidate_schedule_count": schedule_count,
            "feasible_schedule_count": search["feasible_schedule_count"],
        }:
            return False
        if type(search["feasible_schedule_count"]) is not int or not 0 <= search["feasible_schedule_count"] <= schedule_count:
            return False

        best_cost = None
        checked_feasible = 0
        for candidate_speeds in product(problem["speeds"], repeat=len(problem["demand_m3_h"])):
            candidate = _simulate(candidate_speeds, problem)
            if candidate is None:
                continue
            checked_feasible += 1
            if best_cost is None or candidate["total_cost_yuan"] < best_cost:
                best_cost = candidate["total_cost_yuan"]
        if checked_feasible != search["feasible_schedule_count"]:
            return False

        if best_cost is None:
            return answer == {"status": "infeasible"}
        if not isinstance(answer, dict) or answer.get("status") != "optimal":
            return False
        if set(answer) != {"status", "speeds", "hours", "total_cost_yuan"}:
            return False
        speeds = answer["speeds"]
        if not isinstance(speeds, list) or len(speeds) != len(problem["demand_m3_h"]):
            return False
        if any(speed not in problem["speeds"] for speed in speeds):
            return False
        selected = _simulate(speeds, problem)
        if selected is None or abs(selected["total_cost_yuan"] - best_cost) > _TOLERANCE:
            return False
        if not _close(answer["total_cost_yuan"], selected["total_cost_yuan"]):
            return False
        reported_rows = answer["hours"]
        if not isinstance(reported_rows, list) or len(reported_rows) != len(selected["hours"]):
            return False
        for reported, expected in zip(reported_rows, selected["hours"], strict=True):
            if not isinstance(reported, dict) or set(reported) != _ROW_FIELDS:
                return False
            if any(not _close(reported[field], expected[field]) for field in _ROW_FIELDS):
                return False
        return True
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return False
