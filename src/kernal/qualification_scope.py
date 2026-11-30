"""Qualification domains are conjunctions over named input materials."""

import json
import re
from decimal import Decimal
from fractions import Fraction

from .contracts import validate as validate_contract
from .semantics import _pointer
from .store import Problem
from .vocabulary import Context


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
    referenced = {name for dimension in scope.values() for name in dimension}
    if extra := referenced - set(names):
        raise Problem("invalid_request", f"Unknown qualification input: {', '.join(sorted(extra))}")
    for name, pointer, interval in _ranges(scope):
        lo, hi = _bounds(interval)
        if lo > hi:
            raise Problem("invalid_request", f"Reversed qualification range on {name}{pointer}")
    for name, ref in scope.get("inputs", {}).items():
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
    fixed = inner.get("inputs", {})
    if any(fixed.get(name) != ref for name, ref in outer.get("inputs", {}).items()):
        return False
    for name in outer.get("subjects", {}).keys() | outer.get("ranges", {}).keys():
        if name in fixed:
            if not _satisfies(store, fixed[name], name, outer):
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
    result = {}
    for axis in ("inputs", "subjects"):
        constraints = dict(left.get(axis, {}))
        for name, term in right.get(axis, {}).items():
            if constraints.setdefault(name, term) != term:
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
    for name, ref in result.get("inputs", {}).items():
        if not _satisfies(store, ref, name, result):
            return None
    return result
