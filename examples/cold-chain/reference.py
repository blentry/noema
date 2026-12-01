"""Recalculate the stated conclusions solely from the issued raw inputs."""

from fractions import Fraction


def q(value):
    return Fraction(str(value))


def history(values, parameters):
    files, out = values["materials"], values["output"]
    records, clock, policy = files["raw"], files["anchor"], files["spec"]
    if any(raw["clock_id"] != clock["clock_id"] for raw in records):
        return False
    readings = {row["tick"]: row for row in records}
    expected_ticks = list(
        range(policy["first_tick"], policy["last_tick"] + 1, policy["recording_period_ticks"])
    )
    missing = sorted(set(expected_ticks) - readings.keys())
    if out["missing_ticks"] != missing:
        return False
    if [row["tick"] for row in out["samples"]] != [row["tick"] for row in records]:
        return False
    safe_ticks = []
    for reported in out["samples"]:
        raw = readings[reported["tick"]]
        offset = {"Cel": 0, "K": q("273.15")}[raw["unit"]]
        temp_c = q(raw["temperature"]) - offset
        bound = q(policy["hard_error_c"])
        lower, upper = temp_c - bound, temp_c + bound
        limit = q(policy["threshold_c"])
        state = "unknown" if lower <= limit < upper else ("above" if lower > limit else "within")
        if state == "within" and policy["first_tick"] <= raw["tick"] <= policy["last_tick"]:
            safe_ticks.append(raw["tick"])
        seconds = q(clock["utc_seconds"]) + (reported["tick"] - clock["base_ticks"]) * q(
            clock["seconds_per_tick"]
        )
        if not (
            q(reported["utc_s"]) == seconds
            and reported["threshold_status"] == state
            and q(reported["temperature_k"]) == temp_c + q("273.15")
            and q(reported["low_k"]) == lower + q("273.15")
            and q(reported["high_k"]) == upper + q("273.15")
        ):
            return False
    ticks = [policy["first_tick"], *sorted(safe_ticks), policy["last_tick"]]
    tick_seconds = q(clock["seconds_per_tick"])
    duration = q(policy["event_duration_s"])
    possible = any((b - a) * tick_seconds > duration for a, b in zip(ticks, ticks[1:]))
    if not safe_ticks:
        possible = (ticks[-1] - ticks[0]) * tick_seconds >= duration
    expected = "unknown" if possible else "refuted"
    return out["continuous_excursion"] == expected


def configuration(values, parameters):
    policy, out = values["materials"]["spec"], values["output"]
    period = parameters["parameters"]["design"]["period_ticks"]
    if out["period_ticks"] != period:
        return False
    bounds = (
        "maximum_tick_s",
        "maximum_consecutive_drops",
        "alarm_latency_s",
        "event_duration_s",
        "alarm_deadline_s",
        "hard_error_c",
        "event_threshold_c",
        "threshold_c",
    )
    if not policy.get("covers_event_ends") or any(policy.get(k) is None for k in bounds):
        if out.get("assurance") != "unknown":
            return False
        return {
            "verdict": "unknown",
            "reason": "A bound needed for the alarm guarantee is missing.",
        }
    opportunities = policy["maximum_consecutive_drops"] + 1
    spacing = opportunities * q(policy["maximum_tick_s"]) * period
    latest = spacing + policy["alarm_latency_s"]
    if (
        spacing >= policy["event_duration_s"]
        or latest > policy["alarm_deadline_s"]
        or q(policy["threshold_c"]) + 2 * q(policy["hard_error_c"]) > q(policy["event_threshold_c"])
    ):
        return False
    if not (
        q(out["worst_gap_s"]) == spacing
        and q(out["latest_alarm_s"]) == latest
        and out["assurance"] == "conditional"
    ):
        return False
    return {
        "verdict": "conditional",
        "reason": "Bounded sampling, loss, sensor error, latency and coverage.",
    }


def heldout(configuration, timeline, policy):
    """An unseen event starts just after a sample; the next sample is lost."""
    period = configuration["period_ticks"]
    if type(period) is not int or period <= 0 or q(timeline["tick_seconds"]) <= 0:
        raise ValueError("The submitted period and reference clock must be positive.")
    spacing = period * q(timeline["tick_seconds"])
    start, end = q(timeline["event_start_s"]), q(timeline["event_end_s"])
    if end - start < policy["event_duration_s"] or q(timeline["temperature_c"]) <= q(
        policy["event_threshold_c"]
    ):
        raise ValueError("Timeline must exercise a qualifying event")
    now = q(timeline["first_sample_s"])
    sample = 0
    while now <= end:
        if start <= now and sample not in timeline["drop_sample_numbers"]:
            measured = q(timeline["temperature_c"]) + q(timeline["sensor_bias_c"])
            if measured - q(policy["hard_error_c"]) > q(policy["threshold_c"]):
                delay = now + q(timeline["alarm_latency_s"]) - start
                return {"passed": delay <= policy["alarm_deadline_s"], "delay_s": str(delay)}
        now += spacing
        sample += 1
    return {"passed": False, "delay_s": None}


def check_heldout(values, parameters):
    result = heldout(values["output"], parameters["reference"], values["materials"]["spec"])
    return {
        "verdict": "supported" if result["passed"] else "refuted",
        "reason": (
            f"The independent timeline raised the alarm after {result['delay_s']} seconds."
            if result["passed"]
            else "The independent event did not produce an alarm by its deadline."
        ),
    }
