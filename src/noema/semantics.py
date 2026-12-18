"""Validate explicitly connected contracts without inference or value conversion.

Contracts retain ``concept``, ``type``, ``schema`` and ``semantics``. Field
semantics use a pointer-indexed object or an array of contracts with ``pointer``.
Nominal type differences need
finite witnesses with source, target, relation, id and adopted=True. Witnesses
are declarations supplied by the caller, never discovered here.

``source`` identifies an occurrence, such as {event, port, pointer}, independently
of its content digest. ``bindings`` maps peer port names to source descriptors
and holds subject variable assignments under ``$subjects``. Assignments are
committed only when validation succeeds. UNSET requests declaration-only checks.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from functools import lru_cache
import math
import json
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from .model import canonical, pointer


UNSET = object()
_JSON_TYPES = {"null", "boolean", "integer", "number", "string", "array", "object"}
_RELATIONS = {"subclass", "subClassOf", "equivalent", "equivalentClass", "type", "instanceOf"}
_FACETS = {
    "unitCode", "hasUnit", "quantityKind", "role", "protocol", "subject", "subjectType",
    "subjectInstance", "subjectResource", "frame", "clock", "positiveDirection", "property",
    "environment", "geometry", "samplingPeriod", "encoding", "resource", "resourceState",
    "tolerance", "sourcePointer", "sameSourceAs", "differentFromPort", "projectFrom", "pointer",
    "subjectVariable", "min", "max", "valueType",
}


def _issue(field: str, message: str, *, path: str = "", **detail: Any) -> dict:
    return {"field": field, "pointer": path, "message": message, **detail}


def _same(left: Any, right: Any) -> bool:
    try:
        return canonical(left) == canonical(right)
    except (TypeError, ValueError):
        return False


def _finite(value: Any) -> bool:
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _finite(v) for k, v in value.items())
    if isinstance(value, list):
        return all(_finite(v) for v in value)
    return value is None or type(value) in (str, bool, int)


def _number(value: Any) -> bool:
    return type(value) in (int, float) and (not isinstance(value, float) or math.isfinite(value))


def _has_type(value: Any, name: str) -> bool:
    return {
        "null": lambda: value is None,
        "boolean": lambda: type(value) is bool,
        "integer": lambda: type(value) is int,
        "number": lambda: _number(value),
        "string": lambda: isinstance(value, str),
        "array": lambda: isinstance(value, list),
        "object": lambda: isinstance(value, dict),
    }[name]()


def _witnessed(actual: Any, required: Any, witnesses: Any) -> bool:
    if not isinstance(actual, str) or not isinstance(required, str):
        return False
    edges = {}
    for witness in witnesses:
        if not isinstance(witness, dict) or witness.get("adopted") is not True:
            continue
        source, target, relation = (witness.get(k) for k in ("source", "target", "relation"))
        if (not all(isinstance(v, str) and v for v in (source, target, witness.get("id")))
                or relation not in _RELATIONS):
            continue
        edges.setdefault(source, []).append((target, relation))
        if relation in {"equivalent", "equivalentClass"}:
            edges.setdefault(target, []).append((source, relation))
    pending, seen = deque([(actual, False)]), set()
    while pending:
        node, started = pending.popleft()
        if node == required:
            return True
        if (node, started) in seen:
            continue
        seen.add((node, started))
        for target, relation in edges.get(node, ()):
            if not started or relation not in {"type", "instanceOf"}:
                pending.append((target, True))
    return False


def source_identity(source: Any) -> Any:
    """Return occurrence identity, excluding content hashes and descriptive metadata."""
    if isinstance(source, str):
        return source if source and not source.startswith("sha256:") else None
    if not isinstance(source, dict):
        return None
    if "source" in source and isinstance(source["source"], (str, dict)):
        return source_identity(source["source"])
    if isinstance(source.get("object_id"), str) and source["object_id"]:
        return {key: deepcopy(source[key]) for key in ("object_id", "state") if key in source}
    if isinstance(source.get("event"), str) and source["event"]:
        return {key: deepcopy(source[key]) for key in ("run", "event", "port", "pointer")
                if key in source}
    if isinstance(source.get("id"), str) and source["id"]:
        return {key: deepcopy(source[key]) for key in ("id", "state", "pointer") if key in source}
    if (isinstance(source.get("input"), str) and source["input"]
            and isinstance(source.get("run"), str) and source["run"]):
        return {key: deepcopy(source[key]) for key in ("run", "input", "pointer") if key in source}
    return None


def _schema_issues(schema: Any, value: Any, path: str) -> list[dict]:
    issues = []

    def local_refs(node):
        if isinstance(node, dict):
            for key, item in node.items():
                if key in {"$ref", "$dynamicRef"} and (
                    not isinstance(item, str) or not item.startswith("#")
                ):
                    issues.append(_issue("schema", "Schema references must be local", path=path))
                local_refs(item)
        elif isinstance(node, list):
            for item in node:
                local_refs(item)

    local_refs(schema)
    if issues:
        return issues
    try:
        validator = _schema_validator(canonical(schema).decode("utf-8"))
        if value is not UNSET:
            for error in validator.iter_errors(value):
                suffix = "".join("/" + str(part).replace("~", "~0").replace("/", "~1")
                                 for part in error.absolute_path)
                issues.append(_issue("schema", error.message, path=path + suffix,
                                     keyword=error.validator))
    except SchemaError as error:
        issues.append(_issue("schema", error.message, path=path, keyword="schema"))
    except Exception as error:
        # References have already been restricted to the in-memory schema.
        issues.append(_issue("schema", str(error), path=path, keyword="reference"))
    return issues


@lru_cache(maxsize=512)
def _schema_validator(encoded: str):
    schema = json.loads(encoded)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _facets(contract: dict) -> dict:
    return {**{k: v for k, v in contract.items() if k in _FACETS},
            **contract.get("semantics", {})}


def fields(contract: dict) -> dict:
    """Index each explicitly typed JSON field by its declared pointer."""
    result = {}
    for group in (contract.get("fields", {}), contract.get("semantics", {}).get("fields", {})):
        if isinstance(group, list):
            rows = ((item.get("pointer"), {k: v for k, v in item.items() if k != "pointer"})
                    for item in group)
        elif isinstance(group, dict):
            rows = group.items()
        else:
            raise ValueError("Field declarations require pointers and contracts")
        for selector, item in rows:
            if (not isinstance(selector, str) or not selector.startswith("/")
                    or selector in result or not isinstance(item, dict)):
                raise ValueError("Each field needs a distinct absolute pointer and a contract")
            result[selector] = item
    return result


def _project(identity: Any, suffix: str) -> Any:
    if not isinstance(identity, dict):
        return None
    return {**identity, "pointer": identity.get("pointer", "") + suffix}


def _validate(offered: dict, required: dict, value: Any, witnesses: tuple, bindings: dict,
              path: str) -> list[dict]:
    issues = []
    if "source" in required:
        actual_source, expected_source = (source_identity(c.get("source"))
                                          for c in (offered, required))
        if expected_source is None or actual_source is None or not _same(actual_source, expected_source):
            issues.append(_issue("source", "Source occurrence identity differs", path=path))
    for field in ("concept", "type"):
        actual, expected = offered.get(field), required.get(field)
        if expected is not None and not _same(actual, expected):
            numeric = field == "type" and actual == "integer" and expected == "number"
            if not numeric and not _witnessed(actual, expected, witnesses):
                issues.append(_issue(field, "Different types require an adopted witness", path=path,
                                     required=expected, supplied=actual))
        if field == "type" and value is not UNSET:
            for name in (actual, expected):
                if isinstance(name, str) and name in _JSON_TYPES and not _has_type(value, name):
                    issues.append(_issue("type", "Value has a different JSON type", path=path,
                                         required=name))
    for schema in (offered.get("schema"), required.get("schema")):
        if schema is not None:
            issues.extend(_schema_issues(schema, value, path))
    if value is UNSET and required.get("schema", {}) not in ({}, True):
        if not _same(offered.get("schema", {}), required["schema"]):
            issues.append(_issue("schema", "Declaration-only binding requires matching schemas",
                                 path=path))
    actual, expected = _facets(offered), _facets(required)
    for facet in (actual, expected):
        if len({k for k in ("subject", "subjectInstance", "subjectResource") if k in facet}) > 1:
            issues.append(_issue("subject", "A subject needs one unambiguous identity", path=path))
        for bound in ("min", "max"):
            if bound in facet and not _number(facet[bound]):
                issues.append(_issue(bound, "Bounds must be finite numbers", path=path))
        if (_number(facet.get("min")) and _number(facet.get("max"))
                and facet["min"] > facet["max"]):
            issues.append(_issue("min", "Range is reversed", path=path))
    for field, expectation in expected.items():
        supplied = actual.get(field)
        if field in {"fields", "preferGiven"}:
            continue
        if field in {"min", "max"}:
            if not _number(expectation):
                continue
            if value is not UNSET:
                valid = _number(value) and (value >= expectation if field == "min"
                                           else value <= expectation)
            else:
                valid = _number(supplied) and (supplied >= expectation if field == "min"
                                              else supplied <= expectation)
            if not valid:
                issues.append(_issue(field, "Binding is outside the required range", path=path,
                                     required=expectation, supplied=supplied))
        elif field == "valueType":
            valid = supplied == expectation or (supplied == "integer" and expectation == "number")
            if not valid:
                issues.append(_issue(field, "Value types differ", path=path,
                                     required=expectation, supplied=supplied))
        elif field == "subjectVariable":
            if value is UNSET and supplied == expectation:
                continue
            subject = {k: actual[k] for k in ("subject", "subjectInstance", "subjectResource")
                       if k in actual}
            subjects = bindings.setdefault("$subjects", {})
            if (not isinstance(expectation, str) or len(subject) != 1
                    or (expectation in subjects and not _same(subjects[expectation], subject))):
                issues.append(_issue(field, "Subject variable needs one consistent identity", path=path))
            else:
                subjects[expectation] = subject
        elif field in {"sameSourceAs", "differentFromPort", "projectFrom"}:
            if (value is UNSET and "source" not in offered and not bindings
                    and _same(supplied, expectation)):
                continue
            left = source_identity(offered.get("source"))
            right = source_identity(bindings.get(expectation)) if isinstance(expectation, str) else None
            if field == "projectFrom":
                right = _project(right, expected.get("pointer", ""))
            valid = left is not None and right is not None
            valid = valid and (_same(left, right) if field != "differentFromPort"
                               else not _same(left, right))
            if not valid:
                issues.append(_issue(field, "Required source identity is not established", path=path,
                                     required=expectation, supplied=left))
        elif field == "pointer" and "projectFrom" in expected:
            continue
        elif not _same(supplied, expectation):
            issues.append(_issue(field, "Semantic contracts differ", path=path,
                                 required=expectation, supplied=supplied))
    if value is not UNSET:
        for facet in (actual, expected):
            kind = facet.get("valueType")
            if kind in _JSON_TYPES and not _has_type(value, kind):
                issues.append(_issue("valueType", "Value has a different JSON type", path=path,
                                     required=kind))
            for bound in ("min", "max"):
                if _number(facet.get(bound)) and (not _number(value) or (
                    value < facet[bound] if bound == "min" else value > facet[bound]
                )):
                    issues.append(_issue(bound, "Value violates its declared range", path=path))
    required_fields, offered_fields = fields(required), fields(offered)
    for field_path in dict.fromkeys([*required_fields, *offered_fields]):
        field_contract = required_fields.get(field_path, {})
        if not isinstance(field_path, str) or not field_path.startswith("/"):
            issues.append(_issue("fields", "Field contracts require absolute JSON Pointers", path=path))
            continue
        field_value = UNSET
        if value is not UNSET:
            try:
                field_value = pointer(value, field_path)
            except (KeyError, IndexError, TypeError, ValueError):
                issues.append(_issue("fields", "Required field is missing", path=path + field_path))
                continue
        issues.extend(_validate(offered_fields.get(field_path, {}), field_contract,
                                field_value, witnesses, bindings, path + field_path))
    return issues


def validate_binding(offered_contract: dict, required_contract: dict, value: Any, *,
                     witnesses=(), bindings: dict | None = None) -> list[dict]:
    """Validate declarations and finite JSON values without changing either value.

    UNSET conservatively requires identical nonempty schemas. Runtime values are
    checked against both schemas. Integer-to-number is JSON numeric subtyping.
    Nominal witness edges never change units, quantity kinds or other facets.
    """
    if not isinstance(offered_contract, dict) or not isinstance(required_contract, dict):
        return [_issue("contract", "Binding contracts must be objects")]
    if not isinstance(witnesses, (list, tuple)):
        return [_issue("witnesses", "Witnesses must be a finite list or tuple")]
    if value is not UNSET and not _finite(value):
        return [_issue("value", "Values must be finite JSON data")]
    state = deepcopy(bindings) if bindings is not None else {}
    try:
        issues = _validate(offered_contract, required_contract, value, tuple(witnesses), state, "")
        for contract in (offered_contract, required_contract):
            if "resource" in contract:
                try:
                    _resource_declarations(contract)
                    if value is not UNSET:
                        resource_uses(contract, value)
                except ValueError as error:
                    issues.append(_issue("resource", str(error)))
    except (TypeError, AttributeError, ValueError) as error:
        return [_issue("contract", "Malformed semantic contract", detail=str(error))]
    if not issues and bindings is not None:
        bindings.update(state)
    unique = {canonical(issue): issue for issue in issues}
    return list(unique.values())


def _resource_declarations(contract):
    declarations = contract.get("resource", [])
    if isinstance(declarations, dict):
        declarations = [declarations]
    if not isinstance(declarations, list):
        raise ValueError("Resource declarations must be objects")
    for declaration in declarations:
        if (not isinstance(declaration, dict)
                or set(declaration) - {"object_id", "state", "mode"}
                or declaration.get("mode") not in {"read", "consumable", "exclusive"}):
            raise ValueError("Invalid resource mode or declaration")
        for field in ("object_id", "state"):
            if field not in declaration:
                continue
            selector = declaration[field]
            if isinstance(selector, dict):
                path = selector.get("pointer")
                if set(selector) != {"pointer"} or not isinstance(path, str) or not path.startswith("/"):
                    raise ValueError("Resource selectors require absolute JSON Pointers")
            elif not isinstance(selector, str) or not selector:
                raise ValueError("Resource identities must be nonempty strings")
    return declarations


def resource_uses(contract: dict, value: Any) -> list[dict]:
    """Read only explicit resource declarations and typed object/state identities.

    resource is an object or array of objects with mode and optional object_id,
    state selectors. A selector is a literal or {pointer: '/...'} relative to the
    value. Omitted selectors read value.object_id (or value.object) and value.state.
    Unannotated values never reserve or consume a resource.
    """
    declarations = _resource_declarations(contract)
    uses = []
    for declaration in declarations:
        mode = declaration.get("mode")
        identity = {}
        for name in ("object_id", "state"):
            fallback = value.get(name, value.get("object") if name == "object_id" else None) \
                if isinstance(value, dict) else None
            selector = declaration.get(name, fallback)
            try:
                item = pointer(value, selector["pointer"]) if isinstance(selector, dict) else selector
            except (KeyError, IndexError, ValueError, TypeError) as error:
                raise ValueError("Resource identity selector is unresolved") from error
            if not isinstance(item, str) or not item:
                raise ValueError("Resources require explicit object and state identities")
            if name in declaration and not isinstance(selector, dict) and fallback is not None:
                if not _same(fallback, item):
                    raise ValueError("Typed resource identity differs from its fixed declaration")
            identity[name] = item
        uses.append({**identity, "mode": mode})
    return uses
