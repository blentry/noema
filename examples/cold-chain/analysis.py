"""History under bounded measurement error and prospective sample-clock design."""

from fractions import Fraction


def q(value):
    return Fraction(str(value))


def prepare(inputs, parameters):
    rows = inputs["records"]
    if inputs["anchor"]["clock_id"] != parameters["clock_id"]:
        raise ValueError("Time anchor comes from another acquisition clock")
    if any(
        row["probe_id"] != parameters["probe_id"] or row["clock_id"] != parameters["clock_id"]
        for row in rows
    ):
        raise ValueError("Acquisition record belongs to another probe or clock")
    if any(row["unit"] not in {"Cel", "K"} for row in rows):
        raise ValueError("Expected Celsius or kelvin temperature points")
    return {
        "celsius": [{"value": row["temperature"]} for row in rows if row["unit"] == "Cel"],
        "ticks": [{"value": row["tick"]} for row in rows],
    }


def history(inputs, parameters):
    policy = inputs["policy"]
    converted = iter(inputs["kelvin"])
    error = q(policy["hard_error_c"])
    threshold = q(policy["threshold_c"]) + q("273.15")
    observed = []
    for row, utc in zip(inputs["records"], inputs["utc"], strict=True):
        kelvin = q(next(converted)["value"] if row["unit"] == "Cel" else row["temperature"])
        low, high = kelvin - error, kelvin + error
        status = "above" if low > threshold else ("within" if high <= threshold else "unknown")
        observed.append(
            {
                "tick": row["tick"],
                "utc_s": utc["value"],
                "temperature_k": str(kelvin),
                "low_k": str(low),
                "high_k": str(high),
                "threshold_status": status,
            }
        )
    if next(converted, None) is not None:
        raise ValueError("Converted rows do not correspond to the supplied records")
    clock = inputs["anchor"]
    tick_s = q(clock["seconds_per_tick"])
    if tick_s <= 0:
        raise ValueError("Acquisition clock must advance with tick count")
    origin = q(clock["utc_seconds"]) - clock["base_ticks"] * tick_s
    start = origin + policy["first_tick"] * tick_s
    end = origin + policy["last_tick"] * tick_s
    safe = sorted(
        q(sample["utc_s"]) for sample in observed
        if sample["threshold_status"] == "within" and start <= q(sample["utc_s"]) <= end
    )
    times = [start, *safe, end]
    duration = q(policy["event_duration_s"])
    if end < start or duration <= 0:
        raise ValueError("Expected an ordered recording window and positive event duration")
    longest = max(right - left for left, right in zip(times, times[1:]))
    # A closed event of exactly this length would include a safe endpoint.
    excluded = longest < duration or (longest == duration and bool(safe))
    return {
        "history": {
            "samples": observed,
            "missing_ticks": inputs["missing"],
            "continuous_excursion": "refuted" if excluded else "unknown",
            "reason": (
                "Every interval of the requested duration contains a confirmed safe sample "
                "or exceeds the recording window." if excluded
                else "The available samples and window allow an unobserved excursion."
            ),
        }
    }


def configure(inputs, parameters):
    p = inputs["policy"]
    period = parameters["period_ticks"]
    needed = (
        "hard_error_c",
        "threshold_c",
        "event_threshold_c",
        "event_duration_s",
        "maximum_tick_s",
        "maximum_consecutive_drops",
        "alarm_latency_s",
        "alarm_deadline_s",
    )
    if not p.get("covers_event_ends") or any(p.get(k) is None for k in needed):
        return {"configuration": {"period_ticks": period, "assurance": "unknown"}}
    gap = q(period) * q(p["maximum_tick_s"]) * (1 + p["maximum_consecutive_drops"])
    alarm = gap + p["alarm_latency_s"]
    temperature_margin = q(p["event_threshold_c"]) - q(p["threshold_c"]) - 2 * q(p["hard_error_c"])
    sufficient = (
        temperature_margin >= 0 and gap < p["event_duration_s"] and alarm <= p["alarm_deadline_s"]
    )
    return {
        "configuration": {
            "period_ticks": period,
            "worst_gap_s": str(gap),
            "latest_alarm_s": str(alarm),
            "assurance": "conditional" if sufficient else "refuted",
        }
    }
