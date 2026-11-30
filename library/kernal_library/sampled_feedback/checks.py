from math import isfinite


def direction(outputs, parameters):
    sign = outputs["sensor"]["sign"]
    return type(sign) is int and sign in (-1, 1)


def trajectory(outputs, parameters):
    trace = outputs["trace"]
    dimensions = {"cartpole": 4, "line_follower": 2}
    width = dimensions[trace["subject"]]
    return (
        trace["period_s"] == 0.020
        and len(trace["states"]) == 251
        and all(len(state) == width and all(map(isfinite, state)) for state in trace["states"])
    )


def _report(report, subject):
    return report["subject"] == subject and report["samples"] == 251 and report["period_s"] == 0.020


def cartpole(outputs, parameters):
    r = outputs["report"]
    return _report(r, "cartpole") and r["late_peak_deg"] <= 0.5 and r["peak_travel_m"] <= 0.20


def line_follower(outputs, parameters):
    r = outputs["report"]
    return _report(r, "line_follower") and r["late_peak_m"] <= 0.005 and r["peak_travel_m"] <= 0.070
