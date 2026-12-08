"""Compare both curated runs with the independently enumerated references."""

from math import isclose


def check(outputs, parameters):
    dispatch = outputs["dispatch"]
    answer = dispatch["answer"]
    expected = parameters["reference"]
    passed = (
        dispatch["problem"] == parameters["inputs"]["problem"]
        and answer["status"] == "optimal"
        and dispatch["search"]["candidate_schedule_count"] == expected["candidate_schedule_count"]
        and dispatch["search"]["feasible_schedule_count"] == expected["feasible_schedule_count"]
        and isclose(answer["total_cost_yuan"], expected["total_cost_yuan"],
                    rel_tol=0, abs_tol=1e-6)
    )
    return {"passed": passed, "scope": parameters["scope"]}
