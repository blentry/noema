"""Independent comparisons against pinned analytic fixtures and published NIST values."""

from hashlib import sha256
from math import isclose


def matches(actual, expected):
    if isinstance(actual, bytes):
        return isinstance(expected, dict) and sha256(actual).hexdigest() == expected.get("sha256")
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and matches(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return type(actual) in (int, float) and isclose(
            actual, expected, rel_tol=1e-8, abs_tol=1e-10
        )
    return actual == expected


def check(outputs, parameters):
    return matches(outputs, parameters["reference"]["expected"])
