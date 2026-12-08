"""Search and simulate a bounded single-service pump handover problem.

Hydraulic assumptions follow the source model archived with this curation. The
problem's numeric fields are authoritative. Its optional free-text ``model``
field is retained as source context and is not parsed by this implementation.
"""

from itertools import product
import math


_REQUIRED = {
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
_OPTIONAL = {"model"}


def _number(value, lower, upper, name, *, lower_open=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value < lower or (lower_open and value == lower) or value > upper:
        bound = "<" if lower_open else "<="
        raise ValueError(f"{name} must be {lower}{bound} value <= {upper}")
    return float(value)


def validate_problem(problem):
    """Check the documented finite operating envelope before searching."""
    if not isinstance(problem, dict) or _REQUIRED - problem.keys():
        raise ValueError("problem is missing required hydraulic fields")
    if problem.keys() - _REQUIRED - _OPTIONAL:
        raise ValueError("problem contains unsupported fields")
    if "model" in problem and (not isinstance(problem["model"], str) or len(problem["model"]) > 4096):
        raise ValueError("model must be a short descriptive string")

    demand = problem["demand_m3_h"]
    tariffs = problem["tariff_yuan_kwh"]
    speeds = problem["speeds"]
    if not isinstance(demand, list) or not 1 <= len(demand) <= 8:
        raise ValueError("the horizon must contain between one and eight intervals")
    if not isinstance(tariffs, list) or len(tariffs) != len(demand):
        raise ValueError("one tariff is required for each demand interval")
    if not isinstance(speeds, list) or not 2 <= len(speeds) <= 4:
        raise ValueError("provide between two and four allowed pump speeds")

    for index, value in enumerate(demand):
        _number(value, 0, 200, f"demand_m3_h[{index}]", lower_open=True)
    for index, value in enumerate(tariffs):
        _number(value, 0, 2000, f"tariff_yuan_kwh[{index}]")
    for index, speed in enumerate(speeds):
        _number(speed, 0, 1, f"speeds[{index}]")
    if speeds[0] != 0 or any(left >= right for left, right in zip(speeds, speeds[1:])):
        raise ValueError("speeds must be strictly increasing and start with zero")

    ranges = {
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
    for name, (lower, upper, lower_open) in ranges.items():
        _number(problem[name], lower, upper, name, lower_open=lower_open)

    if not problem["tank_min_m3"] <= problem["tank_initial_m3"] <= problem["tank_max_m3"]:
        raise ValueError("initial tank volume must be within its operating limits")
    if not problem["tank_min_m3"] <= problem["tank_final_min_m3"] <= problem["tank_max_m3"]:
        raise ValueError("final tank requirement must be within its operating limits")
    if problem["pump_curve_coefficient"] + problem["source_pipe_resistance"] <= problem["tank_pipe_resistance"]:
        raise ValueError("pump and source resistance must exceed tank-branch resistance")
    if len(speeds) ** len(demand) > 65536:
        raise ValueError("the finite search exceeds 65,536 schedules")
    return problem


def _residual(flow, speed, tank_head, demand, problem):
    shutoff = problem["nominal_shutoff_head_m"] * speed**2
    source_loss = (
        problem["pump_curve_coefficient"] + problem["source_pipe_resistance"]
    ) * flow**2
    tank_flow = flow - demand
    junction_head = tank_head + problem["tank_pipe_resistance"] * tank_flow * abs(tank_flow)
    return problem["source_head_m"] + shutoff - source_loss - junction_head


def _pump_state(speed, tank_head, demand, problem):
    if speed == 0:
        return 0.0, 0.0

    shutoff = problem["nominal_shutoff_head_m"] * speed**2
    maximum_curve_flow = math.sqrt(shutoff / problem["pump_curve_coefficient"])
    if _residual(0.0, speed, tank_head, demand, problem) <= 0:
        return None
    if _residual(maximum_curve_flow, speed, tank_head, demand, problem) > 0:
        return None

    low, high = 0.0, maximum_curve_flow
    for _ in range(64):
        middle = (low + high) / 2
        if _residual(middle, speed, tank_head, demand, problem) > 0:
            low = middle
        else:
            high = middle
    flow = (low + high) / 2
    head_gain = shutoff - problem["pump_curve_coefficient"] * flow**2
    return flow, head_gain


def _simulate(speeds, problem):
    volume = problem["tank_initial_m3"]
    rows = []
    cost = 0.0

    for demand, tariff, speed in zip(
        problem["demand_m3_h"], problem["tariff_yuan_kwh"], speeds, strict=True
    ):
        tank_head = problem["tank_base_head_m"] + volume / problem["tank_area_m2"]
        state = _pump_state(speed, tank_head, demand, problem)
        if state is None:
            return None
        flow, head_gain = state
        tank_flow = flow - demand
        junction_head = tank_head + problem["tank_pipe_resistance"] * tank_flow * abs(tank_flow)
        pressure = (
            junction_head
            - problem["service_pipe_resistance"] * demand**2
            - problem["service_elevation_m"]
        )
        end_volume = volume + tank_flow * problem["step_h"]
        energy = (
            problem["density_kg_m3"]
            * problem["gravity_m_s2"]
            * (flow / 3600)
            * head_gain
            / problem["wire_to_water_efficiency"]
            / 1000
            * problem["step_h"]
        )
        if (
            end_volume < problem["tank_min_m3"]
            or end_volume > problem["tank_max_m3"]
            or pressure < problem["service_min_pressure_head_m"]
        ):
            return None
        rows.append(
            {
                "pump_flow_m3_h": flow,
                "pump_head_gain_m": head_gain,
                "tank_end_m3": end_volume,
                "service_pressure_head_m": pressure,
                "energy_kwh": energy,
            }
        )
        cost += tariff * energy
        volume = end_volume

    if volume < problem["tank_final_min_m3"]:
        return None
    return {"speeds": list(speeds), "hours": rows, "total_cost_yuan": cost}


def solve(inputs, parameters):
    """Exhaustively find a least-cost feasible schedule in the declared bounds."""
    del parameters
    problem = validate_problem(inputs["problem"])
    total = len(problem["speeds"]) ** len(problem["demand_m3_h"])
    best = None
    feasible_count = 0

    for speeds in product(problem["speeds"], repeat=len(problem["demand_m3_h"])):
        candidate = _simulate(speeds, problem)
        if candidate is None:
            continue
        feasible_count += 1
        if best is None or candidate["total_cost_yuan"] < best["total_cost_yuan"]:
            best = candidate

    if best is None:
        answer = {"status": "infeasible"}
    else:
        answer = {"status": "optimal", **best}
    return {
        "dispatch": {
            "problem": problem,
            "answer": answer,
            "search": {
                "complete": True,
                "candidate_schedule_count": total,
                "feasible_schedule_count": feasible_count,
            },
        }
    }
