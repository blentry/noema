"""A plain Python solution with the same issued inputs, leaf functions, checks and candidates."""

import json
from pathlib import Path
from time import monotonic

from kernal_library.value_conversion.convert import celsius_point_to_kelvin, device_ticks_to_utc


def load_source(path):
    from runpy import run_path

    return run_path(str(path))


def read(directory, filename):
    return json.loads((directory / filename).read_bytes())


def solve(directory):
    directory = Path(directory)
    started = monotonic()
    project = read(directory, "task.json")
    files = {key: read(directory, spec) for key, spec in project["materials"].items()}
    functions = load_source(directory / "analysis.py")
    gap_function = load_source(directory / "missing.py")["run"]
    checks = load_source(directory / "reference.py")
    reference = read(directory, "reference.json")
    raw, policy = files["raw"], files["spec"]
    acquisition = {name: project[name] for name in ("probe_id", "clock_id")}
    prepared = functions["prepare"]({"records": raw, "anchor": files["anchor"]}, acquisition)
    kelvin = [celsius_point_to_kelvin({"value": row}, {})["result"] for row in prepared["celsius"]]
    times = [
        device_ticks_to_utc({"ticks": t, "clock_anchor": files["anchor"]}, {})["result"]
        for t in prepared["ticks"]
    ]
    missing = gap_function({"records": raw, "policy": policy}, {})["missing"]
    history = functions["history"](
        {"records": raw, "policy": policy, "missing": missing, "kelvin": kelvin, "utc": times,
         "anchor": files["anchor"]}, {}
    )["history"]
    if not checks["history"]({"output": history, "materials": files}, {"reference": reference}):
        raise ValueError("Direct calculation failed the historical reference")
    domain = project["period_ticks"]
    candidates = []
    for period, cost in zip(domain["choices"], domain["costs"], strict=True):
        params = {"period_ticks": period}
        product = functions["configure"]({"policy": policy}, params)["configuration"]
        evidence = checks["configuration"](
            {"output": product, "materials": files},
            {"parameters": {"design": params}, "reference": reference},
        )
        candidates.append(
            {
                "cost": cost,
                "period_ticks": period,
                "output": product,
                "verdict": evidence.get("verdict")
                if isinstance(evidence, dict)
                else ("supported" if evidence else "refuted"),
            }
        )
    feasible = [c for c in candidates if c["verdict"] in {"conditional", "supported"}]
    choice = min(feasible, key=lambda c: c["cost"]) if feasible else None
    return {
        "outputs": {"history": history, "configuration": choice["output"] if choice else None},
        "candidates": candidates,
        "elapsed_s": monotonic() - started,
    }
