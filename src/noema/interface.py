"""Current operation contracts shared by the application and MCP inspection."""

from copy import deepcopy

from jsonschema import Draft202012Validator

from .model import ContractError, canonical


_TEXT = {"type": "string", "minLength": 1, "pattern": r"\S"}
_STRINGS = {"type": "array", "items": _TEXT, "uniqueItems": True}
_REF = {"oneOf": [_TEXT, {"type": "object", "properties": {"id": _TEXT, "revision": _TEXT},
                         "required": ["id", "revision"], "additionalProperties": False}]}
_LIMITS = {"type": "object", "properties": {
    name: {"type": "integer", "minimum": 1} for name in ("depth", "steps", "calls", "timeout")},
    "additionalProperties": False}
_ANSWER = {"type": "object", "properties": {"question": _TEXT, "source": _TEXT, "basis": _TEXT,
    "conditions": {"type": "array", "items": _TEXT}, "value": {}, "unable": _TEXT},
    "required": ["question", "source", "basis"], "additionalProperties": False,
    "oneOf": [{"required": ["value"], "not": {"required": ["unable"]}},
              {"required": ["unable"], "not": {"required": ["value"]}}]}
_FIELDS = {
    "open_project": ({"enabled": {"type": "boolean"}, "libraries": _STRINGS, "workspace": _TEXT}, []),
    "discover": ({"query": _TEXT, "concept": _TEXT, "relation": _TEXT, "libraries": _STRINGS,
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, []),
    "advance": ({"request": _TEXT, "action": {"enum": ["start", "resume", "revise"]},
        "component": _REF, "definition": {"type": "object"}, "inputs": {"type": "object"},
        "sources": {"type": "object", "additionalProperties": {"type": "object", "properties": {
            "conditions": {"type": "array", "items": _TEXT}}}},
        "run": _TEXT, "base": _TEXT, "change": {"type": "object"},
        "answers": {"type": "array", "items": _ANSWER}, "limits": _LIMITS,
        "mode": {"enum": ["run", "preview"]}, "libraries": _STRINGS,
        "simulation": {"type": "boolean"}, "detail": {"type": "boolean"}}, ["request"]),
    "inspect": ({"run": _TEXT, "component": _REF, "libraries": _STRINGS,
        "current": {"type": "boolean"}, "pointer": {"type": "string"},
        "offset": {"type": "integer", "minimum": 0}, "limit": {"type": "integer", "minimum": 1},
        "operation": _TEXT}, []),
    "define": ({"definition": {"type": "object"}}, ["definition"]),
    "qualify": ({"component": _REF, "libraries": _STRINGS}, ["component"]),
    "publish": ({"component": _TEXT, "library": _TEXT}, ["component", "library"]),
    "configure_runtime": ({"profile": _TEXT, "python": _TEXT}, ["profile", "python"]),
    "deliver": ({"component": _REF, "destination": _TEXT, "group": _TEXT}, ["component", "destination"]),
    "extract": ({"run": _TEXT, "invocation": _TEXT, "open_inputs": _STRINGS,
        "open_methods": _STRINGS,
        "title": _TEXT, "destination": _TEXT}, ["run"]),
    "material": ({"ref": _TEXT, "encoding": {"enum": ["json", "base64"]}}, ["ref"]),
    "export_bundle": ({"items": {"type": "array", "items": _REF}, "destination": _TEXT,
                       "libraries": _STRINGS, "runs": _STRINGS}, ["destination"]),
    "import_bundle": ({"bundle": _TEXT, "library_path": _TEXT}, ["bundle"]),
    "inspect_lead": ({"id": _TEXT}, ["id"]),
    "select_lead": ({"id": _TEXT, "purpose": {"enum": ["reference", "method", "evidence"]},
                     "reason": _TEXT}, ["id", "purpose", "reason"]),
    "impact": ({"identity": _TEXT, "projects": _STRINGS,
                "offset": {"type": "integer", "minimum": 0},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, ["identity"]),
    "withdraw": ({"identity": _TEXT, "reason": _TEXT}, ["identity", "reason"]),
    "restore": ({"withdrawal_id": _TEXT, "reason": _TEXT}, ["withdrawal_id", "reason"]),
    "withdrawals": ({"active_only": {"type": "boolean"}}, []),
    "delivery_records": ({}, []),
    "recheck": ({"run": _TEXT, "additional": {"type": "array", "items": {
        "type": "object", "properties": {"run": _TEXT, "support": _TEXT},
        "required": ["run", "support"], "additionalProperties": False}},
        "withdrawn": _STRINGS}, ["run"]),
}


def describe(name):
    if name not in _FIELDS:
        raise ContractError(f"Unknown operation {name}")
    properties, required = deepcopy(_FIELDS[name])
    return {"operation": name, "schema": {"type": "object", "properties": properties,
            "required": required, "additionalProperties": False}}


def validate(name, arguments):
    if not isinstance(arguments, dict):
        raise ContractError("Operation arguments must be an object")
    try:
        canonical(arguments)
    except (ValueError, TypeError) as error:
        raise ContractError(f"Arguments must be finite JSON: {error}") from error
    schema = describe(name)["schema"]
    values = {key: value for key, value in arguments.items() if value is not None}
    errors = sorted(Draft202012Validator(schema).iter_errors(values),
                    key=lambda error: list(map(str, error.absolute_path)))
    if errors:
        raise ContractError(f"Invalid {name} arguments", issues=[{
            "pointer": "/" + "/".join(map(str, error.absolute_path)),
            "keyword": error.validator, "message": error.message} for error in errors])
