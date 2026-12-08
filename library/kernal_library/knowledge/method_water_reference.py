"""Bind an independent enumeration to the shift reviewed by this workflow."""

from hashlib import sha256
import json

from . import enumeration_oracle


def _digest(value):
    raw = json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def check(values, parameters):
    """Accept an archived reference or a new enumeration carrying its input problem."""
    problem = values["problem"]
    reference = values["reference"]
    if not isinstance(reference, dict):
        return False
    if "enumeration" in reference:
        if "problem" not in reference or _digest(reference["problem"]) != _digest(problem):
            return False
        reference = reference["enumeration"]
        if not isinstance(reference, dict):
            return False
    elif _digest(reference) not in parameters["archivedReferences"]:
        return False
    pinned_problem = parameters["archivedReferences"].get(_digest(reference))
    if pinned_problem is not None and pinned_problem != _digest(problem):
        return False
    if not isinstance(reference.get("source"), str) or not reference["source"].strip():
        return False
    for name in ("candidate_schedule_count", "feasible_schedule_count"):
        if type(reference.get(name)) is not int or reference[name] < 0:
            return False
    if type(reference.get("total_cost_yuan")) not in (int, float):
        return False
    answer = enumeration_oracle.check(
        {"dispatch": values["dispatch"]},
        {"inputs": {"problem": problem}, "reference": reference, "scope": parameters["scope"]},
    )
    return answer["scope"] == parameters["scope"] and answer["passed"] is True
