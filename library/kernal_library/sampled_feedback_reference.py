from math import degrees, isfinite

from .reference import matches


def check(outputs, parameters):
    ref = parameters["reference"]
    if not matches(outputs, ref["expected"]):
        return False
    name = ref["name"]
    if name.endswith(("_rollout_nominal", "_summary_nominal")):
        trace = outputs["trace"] if "trace" in outputs else parameters["inputs"]["trace"]
        states = trace["states"]
        initial = ref["initial"]
        if (
            len(states) != 251
            or states[0] != initial
            or any(len(s) != len(initial) or not all(map(isfinite, s)) for s in states)
        ):
            return False
        travel = max(abs(s[0]) for s in states)
        if ref["subject"] == "cartpole":
            parameter, maximum = "late_peak_deg", 0.5
            late = max(abs(degrees(s[2])) for s in states[150:])
            max_travel = 0.20
        else:
            parameter, maximum = "late_peak_m", 0.005
            late = max(abs(s[0]) for s in states[150:])
            max_travel = 0.07
        if travel > max_travel or late > maximum:
            return False
        return "report" not in outputs or matches(
            outputs["report"], {"samples": 251, parameter: late, "peak_travel_m": travel}
        )
    if name == "cartpole":
        report = outputs["report"]
        return 0 <= report["late_peak_deg"] <= 0.5 and 0 <= report["peak_travel_m"] <= 0.20
    if name == "line_follower":
        report = outputs["report"]
        return 0 <= report["late_peak_m"] <= 0.005 and 0 <= report["peak_travel_m"] <= 0.07
    return True
