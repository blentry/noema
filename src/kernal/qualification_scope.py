"""Qualification domains are conjunctions over named input materials."""

import json
import re
from decimal import Decimal
from fractions import Fraction

from .contracts import validate as validate_contract
from .semantics import _pointer
from .store import Problem
from .vocabulary import Context


def same_value(store, left, right):
    """Compare decoded JSON under the same pinned interface, preserving JSON scalar types."""
    if left == right:
        return True
    a, b = (store.get(ref) for ref in (left, right))
    if any(a.get(key) != b.get(key) for key in ("port", "vocabulary_refs", "media_type", "acquisition_id", "partition")):
        return False
    if Context(store, None, a["vocabulary_refs"]).encoding(a["port"]["type"]) != "json":
        return False

    def unique_fields(pairs):
        if len(pairs) != len(dict(pairs)):
            raise ValueError("Repeated JSON key")
        return dict(pairs)

    def equal(x, y):
        if type(x) in (int, Decimal) and type(y) in (int, Decimal):
            return x == y
        if type(x) is not type(y):
            return False
        if isinstance(x, dict):
            return x.keys() == y.keys() and all(equal(x[k], y[k]) for k in x)
        if isinstance(x, list):
            return len(x) == len(y) and all(equal(u, v) for u, v in zip(x, y))
        return x == y

    try:
        return equal(
            *(
                json.loads(
                    store.read(v["blob_ref"]), parse_float=Decimal, object_pairs_hook=unique_fields
                )
                for v in (a, b)
            )
        )
    except (ValueError, ArithmeticError):
        return False


def _bounds(interval):
    return Fraction(interval["min"]), Fraction(interval["max"])


def _ranges(scope):
    for name, fields in scope.get("ranges", {}).items():
        for pointer, interval in fields.items():
            yield name, pointer, interval


def _satisfies(store, ref, name, scope):
    """Evaluate field constraints using original JSON bytes, including exact JSON decimals."""
    subject = scope.get("subjects", {}).get(name)
    fields = scope.get("ranges", {}).get(name)
    if not subject and not fields:
        return True
    material = store.get(ref)
    port = material["port"]
    if subject and port.get("subject", {}).get("instance") != subject:
        return False
    if not fields:
        return True
    context = Context(store, None, material["vocabulary_refs"])
    if context.encoding(port["type"]) != "json":
        return False
    value = json.loads(store.read(material["blob_ref"]), parse_float=Decimal)
    for pointer, interval in fields.items():
        try:
            raw = _pointer(value, pointer)
            if isinstance(raw, str):
                if not re.fullmatch(r"-?(0|[1-9][0-9]*)(\.[0-9]+|/[1-9][0-9]*)?", raw):
                    return False
            elif type(raw) not in (Decimal, int):
                return False
            number = Fraction(raw)
            lo, hi = _bounds(interval)
            if not lo <= number <= hi:
                return False
        except (ValueError, OverflowError, TypeError, IndexError, KeyError):
            return False
    return True


def validate_scope(store, scope, names):
    validate_contract("package", scope, "qualification_scope")
    names = set(names)
    for point in scope.get("finite_inputs", []):
        if set(point) != names:
            raise Problem("invalid_request", "Enumerated points must specify all input ports")
        validate_scope(store, {"inputs": point}, names)
    referenced = {
        name for axis, dimension in scope.items() if axis != "finite_inputs" for name in dimension
    }
    if extra := referenced - set(names):
        raise Problem("invalid_request", f"Unknown qualification input: {', '.join(sorted(extra))}")
    for name in scope.get("inputs", {}).keys() & scope.get("values", {}).keys():
        if not same_value(store, scope["inputs"][name], scope["values"][name]):
            raise Problem("invalid_request", "Conflicting material value and byte identity")
    for point in scope.get("finite_inputs", []):
        if not contains(
            store, {k: v for k, v in scope.items() if k != "finite_inputs"}, {"inputs": point}
        ):
            raise Problem(
                "invalid_request", "An enumerated point conflicts with the declared conditions"
            )
    for name, pointer, interval in _ranges(scope):
        lo, hi = _bounds(interval)
        if lo > hi:
            raise Problem("invalid_request", f"Reversed qualification range on {name}{pointer}")
    for name, ref in (scope.get("inputs", {}) | scope.get("values", {})).items():
        material = store.get(ref)
        if not isinstance(material, dict) or material.get("kind") != "material":
            raise Problem(
                "invalid_request", "Qualification scopes require typed material references"
            )
        if material["port"]["name"] != name:
            raise Problem("interface_mismatch", f"Scope material has a different port than {name}")
        if not _satisfies(store, ref, name, scope):
            raise Problem("invalid_request", f"Fixed material conflicts with scope for {name}")


def contains(store, outer, inner):
    """Every input in the inner scope must meet every condition in the outer scope."""
    if "finite_inputs" in inner:
        points = inner["finite_inputs"]
        conditions = {k: v for k, v in inner.items() if k != "finite_inputs"}
        return all(
            contains(store, outer, {"inputs": point})
            for point in points
            if contains(store, conditions, {"inputs": point})
        )
    if "finite_inputs" in outer:
        if inner.get("inputs") not in outer["finite_inputs"]:
            return False
    fixed = inner.get("inputs", {})
    values = inner.get("values", {}) | fixed
    for name, ref in outer.get("values", {}).items():
        if name not in values or not same_value(store, ref, values[name]):
            return False
    if any(fixed.get(name) != ref for name, ref in outer.get("inputs", {}).items()):
        return False
    for name in outer.get("subjects", {}).keys() | outer.get("ranges", {}).keys():
        if name in values:
            if not _satisfies(store, values[name], name, outer):
                return False
            continue
        subject = outer.get("subjects", {}).get(name)
        if subject and inner.get("subjects", {}).get(name) != subject:
            return False
        for pointer, interval in outer.get("ranges", {}).get(name, {}).items():
            narrower = inner.get("ranges", {}).get(name, {}).get(pointer)
            if narrower is None:
                return False
            lo, hi = _bounds(interval)
            inner_lo, inner_hi = _bounds(narrower)
            if inner_lo < lo or inner_hi > hi:
                return False
    return True


def intersection(store, left, right):
    """Return shared conditions, or None on proved disjointness. Unknown relations may overlap."""
    if "finite_inputs" in left or "finite_inputs" in right:
        points = left.get("finite_inputs", right.get("finite_inputs"))
        common = [
            point
            for point in points
            if contains(store, left, {"inputs": point})
            and contains(store, right, {"inputs": point})
        ]
        return {"finite_inputs": common} if common else None
    result = {}
    for axis in ("inputs", "subjects", "values"):
        constraints = dict(left.get(axis, {}))
        for name, term in right.get(axis, {}).items():
            prior = constraints.setdefault(name, term)
            if prior != term and (axis != "values" or not same_value(store, prior, term)):
                return None
        if constraints:
            result[axis] = constraints
    for scope in (left, right):
        for name, pointer, interval in _ranges(scope):
            fields = result.setdefault("ranges", {}).setdefault(name, {})
            lo, hi = _bounds(interval)
            if pointer in fields:
                old_lo, old_hi = _bounds(fields[pointer])
                lo, hi = max(lo, old_lo), min(hi, old_hi)
            if lo > hi:
                return None
            fields[pointer] = {"min": str(lo), "max": str(hi)}
    for name, ref in (result.get("values", {}) | result.get("inputs", {})).items():
        if name in result.get("values", {}) and not same_value(store, ref, result["values"][name]):
            return None
        if not _satisfies(store, ref, name, result):
            return None
    return result
