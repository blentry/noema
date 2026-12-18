"""Immutable process contracts shared by authoring, execution and evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import json
from typing import Any


FORMAT = "noema.component/1"
LIBRARY_FORMAT = "noema.library/1"
EFFECTS = frozenset({"pure", "read", "external"})
OPERATIONS = frozenset({"run", "call", "ask", "switch", "repeat", "parallel"})


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value: Any) -> str:
    return "sha256:" + sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def material_items(value: dict):
    """Visit values and defaults without interpreting port schemas as material values."""
    for key, item in value.items():
        if key == "schema" and isinstance(value.get("concept"), str):
            continue
        yield key, item


def pointer(value: Any, path: str = "") -> Any:
    if not path:
        return value
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("A selector must be an absolute JSON Pointer")
    for part in path[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def select(binding: Any, inputs: dict, steps: dict, *, item: Any = None,
           environments: dict | None = None, outputs: dict | None = None) -> Any:
    """Resolve explicit data references without searching for providers."""
    if not isinstance(binding, dict):
        return binding
    if "literal" in binding:
        value = binding["literal"]
    elif "input" in binding:
        value = inputs[binding["input"]]
    elif "step" in binding:
        value = steps[binding["step"]]
    elif "environment" in binding:
        value = (environments or {})[binding["environment"]]
    elif "output" in binding:
        value = (outputs or {})[binding["output"]]
    elif "item" in binding:
        value = item
    elif "object" in binding:
        return {k: select(v, inputs, steps, item=item, environments=environments,
                          outputs=outputs) for k, v in binding["object"].items()}
    elif "array" in binding:
        return [select(v, inputs, steps, item=item, environments=environments,
                       outputs=outputs) for v in binding["array"]]
    else:
        return {k: select(v, inputs, steps, item=item, environments=environments,
                          outputs=outputs) for k, v in binding.items()}
    return pointer(value, binding.get("pointer", ""))


def references(binding: Any) -> set[tuple[str, str]]:
    if isinstance(binding, dict):
        if "literal" in binding:
            return set()
        if "object" in binding:
            return set().union(*(references(value) for value in binding["object"].values()))
        if "array" in binding:
            return set().union(*(references(value) for value in binding["array"]))
        for kind in ("input", "step"):
            if kind in binding:
                return {(kind, binding[kind])}
        if "environment" in binding:
            return {("step", binding["environment"])}
        return set().union(*(references(value) for value in binding.values()))
    if isinstance(binding, list):
        return set().union(*(references(item) for item in binding))
    return set()


@dataclass(frozen=True)
class Component:
    id: str
    revision: str
    definition: dict
    directory: str
    assets: dict[str, str] = field(default_factory=dict)

    @property
    def inputs(self) -> dict:
        return self.definition.get("inputs", {})

    @property
    def outputs(self) -> dict:
        return self.definition.get("outputs", {})


@dataclass(frozen=True)
class Program:
    root: Component
    components: dict[str, Component]
    fingerprint: str
    unresolved: tuple[dict, ...] = ()
    bindings: dict[str, str] = field(default_factory=dict)
    mappings: dict[str, dict] = field(default_factory=dict)


class ContractError(ValueError):
    def __init__(self, message: str, *, issues: list[dict] | None = None):
        super().__init__(message)
        self.issues = issues or [{"message": message}]


def normalize_mapping(mapping, inputs, outputs, *, offered_inputs=None, offered_outputs=None) -> dict:
    """Complete explicit slot-to-offered port maps with identity correspondences."""
    mapping = {} if mapping is None else mapping
    if not isinstance(mapping, dict) or set(mapping) - {"inputs", "outputs"}:
        raise ContractError("A port mapping requires structured inputs and outputs")
    result = {}
    for direction, required, offered in (("inputs", inputs, offered_inputs),
                                          ("outputs", outputs, offered_outputs)):
        names = mapping.get(direction, {})
        if not isinstance(names, dict) or any(not isinstance(k, str) or not k
                or not isinstance(v, str) or not v for k, v in names.items()):
            raise ContractError(f"Invalid {direction} port mapping")
        if required is None:
            required = set(names) | (set(offered or ()) - set(names.values()))
        if set(names) - set(required):
            raise ContractError(f"Mapping names undeclared original {direction} ports")
        pairs = {name: names.get(name, name) for name in required}
        if (len(set(pairs.values())) != len(pairs)
                or offered is not None and set(pairs.values()) != set(offered)):
            raise ContractError(f"The {direction} port mapping must be a complete bijection")
        result[direction] = pairs
    return result


def map_inputs(values: dict, mapping: dict) -> dict:
    """Translate supplied slot inputs or input metadata to the actual child names."""
    names = mapping["inputs"]
    if set(values) - names.keys():
        raise ContractError("Input values name ports outside the mapping")
    return {names[name]: value for name, value in values.items()}


def map_outputs(values: dict, mapping: dict) -> dict:
    """Rebind actual child outputs or output metadata to their declared slot names."""
    names = {offered: slot for slot, offered in mapping["outputs"].items()}
    if set(values) - names.keys():
        raise ContractError("Output values name ports outside the mapping")
    return {names[name]: value for name, value in values.items()}


def translate_binding(value: Any, mapping: dict) -> Any:
    """Rename explicit input/output selectors without changing literal values."""
    if isinstance(value, list):
        return [translate_binding(item, mapping) for item in value]
    if not isinstance(value, dict) or "literal" in value:
        return value
    if set(value) == {"object"}:
        return {"object": {name: translate_binding(item, mapping)
                           for name, item in value["object"].items()}}
    result = {name: ({key: translate_binding(binding, mapping) for key, binding in item.items()}
                     if name in {"inputs", "arguments"} and isinstance(item, dict)
                     else item if name in {"driver", "parameters", "schema", "semantics"}
                     else translate_binding(item, mapping)) for name, item in value.items()}
    for kind, direction in (("input", "inputs"), ("output", "outputs")):
        if set(value) <= {kind, "pointer"} and isinstance(value.get(kind), str):
            result[kind] = mapping[direction].get(value[kind], value[kind])
    return result


def translate_contract(contract: dict, mapping: dict) -> dict:
    """Translate named peer constraints across both port namespaces."""
    from copy import deepcopy

    result = deepcopy(contract)
    for container in (result, result.get("semantics", {})):
        for facet in ("sameSourceAs", "differentFromPort", "projectFrom"):
            peer = container.get(facet)
            if peer is None:
                continue
            choices = {names[peer] for names in mapping.values() if peer in names}
            if len(choices) > 1:
                raise ContractError(f"Ambiguous mapped peer {peer}")
            if choices:
                container[facet] = next(iter(choices))
        fields = container.get("fields")
        if isinstance(fields, dict):
            container["fields"] = {path: translate_contract(value, mapping)
                                   for path, value in fields.items()}
        elif isinstance(fields, list):
            container["fields"] = [translate_contract(value, mapping) for value in fields]
    return result
