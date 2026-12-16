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


class ContractError(ValueError):
    def __init__(self, message: str, *, issues: list[dict] | None = None):
        super().__init__(message)
        self.issues = issues or [{"message": message}]
