"""Select a passive LED housing from the supplied steady-state catalog."""

from decimal import Decimal, localcontext
from itertools import product
from math import inf, nextafter


def number(value):
    return Decimal(str(value))


MILLI = Decimal("0.001")
GIGA = Decimal("1e9")


def operating_points(problem, geometry, design, length, width, wall, height,
                     section, perimeter, count, across_flow, fin_k, plate_k):
    loss = number(geometry["loss_base"])
    if design["geometry"] == "integral_pins":
        loss += design["rows"] * number(geometry["loss_per_row"])

    # A candidate must meet the available pressure in every installation.
    pressure = {}
    for name, condition in problem["conditions"].items():
        duct_depth = number(condition["duct_depth_mm"]) * MILLI
        front_depth = number(problem["front_depth_mm"]) * MILLI
        clearance = duct_depth - front_depth - wall
        flow_area = number(condition["opening_fraction"]) * (
            width * clearance - across_flow
        )
        if clearance <= height or flow_area <= 0:
            return None

        speed = number(condition["flow_L_per_s"]) * MILLI / flow_area
        drop = loss * number(problem["air_density_kg_per_m3"]) * speed**2 / 2
        if drop > number(condition["pressure_drop_Pa_max"]):
            return None
        pressure[name] = drop

    plate_area = length * width
    bare_area = plate_area - count * section
    internal_resistance = (
        number(problem["fixed_thermal_resistance_K_per_W"])
        + wall / (plate_k * plate_area)
    )
    points = {}
    for name, condition in problem["conditions"].items():
        h = number(condition["h_W_per_m2_K"])
        fin_conductance = Decimal(0)
        if count and height:
            mh = height * (h * perimeter / (fin_k * section)).sqrt()
            decay = (-2 * mh).exp()
            efficiency = (1 - decay) / ((1 + decay) * mh)
            fin_conductance = h * count * perimeter * height * efficiency
            if design["geometry"] == "bolt_on_fins":
                joint = number(geometry["joint_K_per_W"])
                fin_conductance = 1 / (joint + 1 / fin_conductance)

        resistance = internal_resistance + 1 / (h * bare_area + fin_conductance)
        hotspot = number(condition["ambient_C"]) + number(condition["heat_W"]) * resistance
        points[name] = {
            "thermal_resistance_K_per_W": resistance,
            "hotspot_C": hotspot,
            "pressure_drop_Pa": pressure[name],
        }
    return points


def evaluate(problem, design):
    kind = design["geometry"]
    geometry = problem["geometries"][kind]
    plate = problem["alloys"][design["alloy"]]
    length_mm = design["length_mm"]
    width_mm = design["width_mm"]
    wall_mm = design["wall_mm"]
    height_mm = design.get("height_mm", 0)
    envelope = [
        number(length_mm),
        number(width_mm),
        sum(map(number, (problem["front_depth_mm"], wall_mm, height_mm))),
    ]
    limits = problem["limits"]
    if any(size > number(limit) for size, limit in zip(envelope, limits["envelope_mm"])):
        return None

    length, width, wall, height = (
        number(size) * MILLI for size in (length_mm, width_mm, wall_mm, height_mm)
    )
    inertia = width * wall**3 / 12
    stiffness = 48 * number(plate["E_GPa"]) * GIGA * inertia / length**3 * MILLI
    if stiffness < number(limits["stiffness_N_per_mm_min"]):
        return None

    fin = plate
    section = perimeter = across_flow = Decimal(0)
    count = 0
    if kind == "bolt_on_fins":
        fin = problem["alloys"][geometry["fin_alloy"]]
        thickness = number(geometry["fin_thickness_mm"]) * MILLI
        count = design["fin_count"]
        section = length * thickness
        perimeter = 2 * (length + thickness)
        across_flow = count * thickness * height
    elif kind == "integral_pins":
        side = number(design["pin_side_mm"]) * MILLI
        count = design["rows"] * design["columns"]
        section = side**2
        perimeter = 4 * side
        across_flow = design["columns"] * side * height
    elif kind != "flat_plate":
        raise ValueError(f"Unknown housing geometry {kind!r}")

    mass = (
        number(plate["density_kg_per_m3"]) * length * width * wall
        + number(fin["density_kg_per_m3"]) * count * section * height
        + number(geometry.get("fastener_kg", 0))
    )
    if mass > number(limits["mass_kg"]):
        return None

    points = operating_points(
        problem, geometry, design, length, width, wall, height, section,
        perimeter, count, across_flow, number(fin["k_W_per_m_K"]),
        number(plate["k_W_per_m_K"]),
    )
    if points is None:
        return None
    return {
        "status": "feasible",
        "design": design,
        "envelope_mm": [float(size) for size in envelope],
        "mass_kg": float(mass),
        "stiffness_N_per_mm": float(stiffness),
        "operating_points": points,
    }


def run(inputs, parameters):
    problem = inputs["problem"]
    limit = number(problem["limits"]["hotspot_C_max"])
    minimum_by_condition = {}
    best = None
    best_key = None
    with localcontext() as context:
        context.prec = 45
        for kind, geometry in problem["geometries"].items():
            choices = geometry["choices"]
            for alloy, wall, *options in product(problem["alloys"], problem["wall_mm"], *choices.values()):
                design = {"geometry": kind, "alloy": alloy, "wall_mm": wall, **dict(zip(choices, options))}
                candidate = evaluate(problem, design)
                if candidate is None:
                    continue
                hotspots = {
                    name: point["hotspot_C"]
                    for name, point in candidate["operating_points"].items()
                }
                for name, hotspot in hotspots.items():
                    minimum_by_condition[name] = min(hotspot, minimum_by_condition.get(name, hotspot))

                peak = max(hotspots.values())
                key = (peak, candidate["mass_kg"])
                if peak <= limit and (best_key is None or key < best_key):
                    best, best_key = candidate, key

        if best is not None:
            best["operating_points"] = {
                name: {metric: float(value) for metric, value in point.items()}
                for name, point in best["operating_points"].items()
            }
            return {"answer": best}

        for name, minimum in sorted(minimum_by_condition.items(), key=lambda item: item[1], reverse=True):
            bound = nextafter(float(minimum), -inf)
            if limit < number(bound) <= minimum:
                return {"answer": {
                    "status": "infeasible",
                    "condition": name,
                    "hotspot_lower_bound_C": bound,
                }}

    if not minimum_by_condition:
        raise ValueError("No catalog design meets the envelope, mass, stiffness and all pressure limits. "
                         "The specified hotspot lower bound has no eligible designs.")
    raise ValueError("No catalog design meets every temperature limit, and no single condition "
                     "provides a representable hotspot lower bound above the limit.")
