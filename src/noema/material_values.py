"""Check a concrete material against a pinned RDF port descriptor."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from math import isfinite
import re


class MaterialMismatch(ValueError):
    """An actual value does not satisfy the port at the indicated JSON Pointer."""

    def __init__(self, message, *, issues=()):
        super().__init__(message)
        self.issues = list(issues)


_JSON_TYPES = {
    "number": (int, float, Decimal),
    "integer": (int,),
    "object": (dict,),
    "string": (str,),
    "boolean": (bool,),
    "array": (list,),
    "null": (type(None),),
}


def at(value, pointer):
    if not pointer:
        return value
    if not pointer.startswith("/"):
        raise ValueError("Expected a JSON Pointer")
    for token in pointer[1:].split("/"):
        if re.search(r"~(?![01])", token):
            raise ValueError("Invalid JSON Pointer escape")
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            index = int(key)
            if index < len(value):
                value = value[index]
                continue
        elif isinstance(value, dict) and key in value:
            value = value[key]
            continue
        raise MaterialMismatch(f"Missing field {pointer}")
    return value


def number(value):
    if isinstance(value, bool):
        raise ValueError("Expected finite numeric coordinate")
    return Fraction(str(value))


def point_port(port, constraints, raw):
    """Validate all declared fields and return the exact bounds witnessed by the value."""
    from . import usage

    for descriptor in (port,) if constraints is port else (port, constraints):
        if failures := usage.issues(descriptor, raw):
            first = failures[0]
            raise MaterialMismatch(
                f"{descriptor.name}{first['pointer']}: {first['message']}",
                issues=[{**descriptor.witness(), **issue} for issue in failures],
            )
    facets = {}
    for path, declared in port.facets.items():
        fields = dict(declared)
        value = at(raw, path)
        encoding = fields.get("encoding")
        if encoding is not None and encoding.value != (
            "bytes" if isinstance(value, bytes) else "json"
        ):
            raise MaterialMismatch(f"{path or '/'} requires {encoding.value} encoding")
        expected_type = fields.get("valueType")
        if expected_type is not None:
            kind = expected_type.value
            if kind not in _JSON_TYPES:
                raise ValueError(f"Unknown valueType {kind} on {port.node}")
            if type(value) not in _JSON_TYPES[kind]:
                raise MaterialMismatch(f"{path or '/'} requires a JSON {kind}")
            if type(value) is float and not isfinite(value):
                raise MaterialMismatch(f"{path or '/'} requires a finite number")
        if {"min", "max"} & (fields.keys() | constraints.facets.get(path, {}).keys()):
            try:
                point = number(value)
            except (ValueError, ZeroDivisionError) as exc:
                raise MaterialMismatch(f"{path or '/'} requires a finite numeric value") from exc
            if point < fields.get("min", point) or point > fields.get("max", point):
                raise MaterialMismatch(f"{path or '/'} lies outside the material's bounds")
            fields.update(min=point, max=point)
        facets[path] = fields
    return replace(port, facets=facets)
