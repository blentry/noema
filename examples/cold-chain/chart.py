"""Entry points of the digest-pinned cold-chain workflow."""

from . import analysis, convert, reference


def solve(values, params):
    raw, clock, policy = values["raw"], values["anchor"], values["spec"]
    prepared = analysis.prepare({"records": raw, "anchor": clock}, params)
    kelvin = [
        convert.celsius_point_to_kelvin({"value": v}, {})["result"] for v in prepared["celsius"]
    ]
    utc = [
        convert.device_ticks_to_utc({"ticks": v, "clock_anchor": clock}, {})["result"]
        for v in prepared["ticks"]
    ]
    history = analysis.history(
        {
            "records": raw,
            "anchor": clock,
            "policy": policy,
            "missing": values["missing"],
            "kelvin": kelvin,
            "utc": utc,
        },
        {},
    )["history"]
    feasible = []
    for period, cost in zip(params["choices"], params["costs"], strict=True):
        config = analysis.configure({"policy": policy}, {"period_ticks": period})["configuration"]
        if config["assurance"] == "conditional":
            feasible.append((cost, period, config))
    return {"history": history, "configuration": min(feasible)[2] if feasible else None}


def verify(values, params):
    config = values["configuration"]
    if config is None:
        return None
    evidence = reference.configuration(
        {"output": config, "materials": values},
        {"parameters": {"design": {"period_ticks": config["period_ticks"]}}},
    )
    return (
        reference.history({"output": values["history"], "materials": values}, {})
        and isinstance(evidence, dict)
        and evidence["verdict"] == "conditional"
        and reference.heldout(config, values["heldout"], values["spec"])["passed"]
    )
