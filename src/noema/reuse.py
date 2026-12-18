"""Explicit process extraction and structural method replacement contracts."""

from __future__ import annotations

from copy import deepcopy
from typing import Iterable

from .model import (Component, ContractError, canonical, digest, normalize_mapping,
                    translate_binding, translate_contract)


def _steps(process: list) -> Iterable[dict]:
    for step in process:
        yield step
        for field in ("body", "default"):
            yield from _steps(step.get(field, []))
        for field in ("cases", "branches"):
            for branch in step.get(field, {}).values():
                yield from _steps(branch)


def extract(definition: dict | Component, *, open_inputs: Iterable[str] = (),
            open_methods: Iterable[str] = (), title: str | None = None) -> dict:
    """Copy a process and open only the named inputs and explicitly selected methods.

    Input defaults are retained unless named in open_inputs. A method position keeps
    the original operation and its evidence obligations in slot.contract. Selecting
    a replacement remains an explicit compiler operation.
    """
    source = definition.definition if isinstance(definition, Component) else definition
    if not isinstance(source, dict):
        raise ContractError("Extraction requires a component definition")
    result = deepcopy(source)
    result.pop("revision", None)
    result.pop("assets", None)
    inputs = list(open_inputs)
    if len(set(inputs)) != len(inputs) or any(name not in result.get("inputs", {}) for name in inputs):
        raise ContractError("Open inputs must name distinct declared inputs")
    for name in inputs:
        result["inputs"][name].pop("default", None)
        result["inputs"][name].pop("default_source", None)
    steps = list(_steps(result.get("process", [])))
    methods = list(open_methods)
    selected = []
    for choice in methods:
        if isinstance(choice, str) and choice:
            matches = [item for item in steps if item.get("id") == choice]
            if len(matches) != 1:
                raise ContractError(f"Expected one method named {choice}")
            step = matches[0]
        else:
            raise ContractError("Open methods must be unique declared step names")
        if step in selected:
            raise ContractError(f"Repeated open method {choice}")
        if step.get("op") not in {"call", "run"}:
            raise ContractError(f"Step {step.get('id')} is not a replaceable method call")
        selected.append(step)
    for step in selected:
        original = deepcopy(step)
        obligations = [deepcopy(claim) for claim in result.get("claims", [])
                       if step["id"] in claim.get("checks", [])]
        contract = deepcopy(step.get("method_contract", {}))
        contract.update(effect=step.get("effect", "external"), original=original,
                        obligations=obligations)
        for direction in ("inputs", "outputs", "claims"):
            if direction in step.get("method_contract", {}):
                contract[direction] = deepcopy(step["method_contract"][direction])
        keep = {key: deepcopy(value) for key, value in step.items()
                if key in {"id", "inputs", "effect", "parameters", "conditions", "checks"}}
        step.clear()
        step.update(keep, op="call", slot={"contract": contract})
    wrapped = {step["id"] for step in selected
               if step["slot"]["contract"]["original"].get("op") == "run"
               and "outputs" in step["slot"]["contract"]}

    def rebind(value):
        if isinstance(value, list):
            for item in value:
                rebind(item)
        elif isinstance(value, dict):
            if "literal" in value:
                return
            if value.get("step") in wrapped:
                value["pointer"] = "/result" + value.get("pointer", "")
            for field, item in value.items():
                if field not in {"slot", "driver", "method_contract", "components", "schema", "semantics"}:
                    rebind(item)

    rebind(result)
    if title is not None:
        if not isinstance(title, str) or not title.strip():
            raise ContractError("An extraction title must be nonempty")
        result["title"] = title
    result["extraction"] = {"source": digest(source), "open_inputs": inputs,
                            "open_methods": [step["id"] for step in selected]}
    return result


def _port(contract: dict) -> dict:
    return {"concept": contract.get("concept"), "schema": contract.get("schema", {}),
            "semantics": contract.get("semantics", {}),
            **{key: deepcopy(value) for key, value in contract.items()
               if key not in {"concept", "schema", "semantics", "binding", "title", "description"}}}


def _effect(definition: dict) -> str:
    rank = {"pure": 0, "read": 1, "external": 2}
    effects = [step.get("effect", "external") for step in _steps(definition.get("process", []))]
    declared = definition.get("effect")
    if declared is not None:
        effects.append(declared)
    return max(effects, key=lambda value: rank.get(value, 3), default="pure")


def _claim(claim: dict, mapping: dict) -> dict:
    return translate_binding({key: value for key, value in claim.items()
                              if key not in {"id", "checks"}}, mapping)


def replacement(original: Component, offered: Component, mapping: dict | None = None, *,
                original_program=None, offered_program=None) -> list[dict]:
    """Check exact named contracts and proof responsibilities for an explicit replacement.

    mapping is {inputs: {old: new}, outputs: {old: new}}. No schema
    implication, unit conversion or provider search is performed.
    """
    try:
        mapping = normalize_mapping(mapping, original.inputs, original.outputs,
                                    offered_inputs=offered.inputs, offered_outputs=offered.outputs)
    except ContractError as error:
        return [{"field": "mapping", **issue} for issue in error.issues]
    issues = []
    for direction in ("inputs", "outputs"):
        before, after = getattr(original, direction), getattr(offered, direction)
        pairs = mapping[direction]
        for name, target in pairs.items():
            try:
                expected = translate_contract(_port(before[name]), mapping)
            except ContractError as error:
                issues.extend(error.issues)
                continue
            supplied = _port(after[target])
            if canonical(expected) != canonical(supplied):
                issues.append({"field": direction, "port": name, "offered_port": target,
                               "message": "Port schema or semantic contract differs",
                               "required": expected, "supplied": supplied})
    if _effect(original.definition) != _effect(offered.definition):
        issues.append({"field": "effect", "message": "Replacement changes the effect contract",
                       "required": _effect(original.definition), "supplied": _effect(offered.definition)})
    before_claims = original.definition.get("claims", [])
    after_claims = offered.definition.get("claims", [])
    identity = {"inputs": {}, "outputs": {}}
    expected_claims = sorted((_claim(claim, mapping) for claim in before_claims), key=canonical)
    supplied_claims = sorted((_claim(claim, identity) for claim in after_claims), key=canonical)
    if canonical(expected_claims) != canonical(supplied_claims):
        issues.append({"field": "claims", "message": "Replacement changes a proof obligation",
                       "required": expected_claims, "supplied": supplied_claims})
    offered_steps = {step.get("id"): step for step in _steps(offered.definition.get("process", []))}
    original_steps = {step.get("id"): step for step in _steps(original.definition.get("process", []))}
    for claim in before_claims:
        matching = [item for item in after_claims
                    if canonical(_claim(claim, mapping)) == canonical(_claim(item, identity))]
        if claim.get("checks") and not any(item.get("checks") for item in matching):
            issues.append({"field": "claims", "claim": claim.get("id"),
                           "message": "Replacement removes required checks"})
        for item in matching:
            if any(check not in offered_steps for check in item.get("checks", [])):
                issues.append({"field": "claims", "claim": item.get("id"),
                               "message": "Replacement names a missing check"})
        if claim.get("relation"):
            continue
        for check in claim.get("checks", []):
            expected = original_steps.get(check)
            actual = offered_steps.get(check)
            if expected is None or canonical(translate_binding(expected, mapping)) != canonical(actual):
                issues.append({"field": "checks", "check": check,
                               "message": "An unformalized check must retain its program and binding"})
                continue
            if original.assets != offered.assets:
                issues.append({"field": "checks", "check": check,
                               "message": "An unformalized check must retain its fixed materials"})
    for check in original.definition.get("required_checks", []):
        expected, actual = original_steps.get(check), offered_steps.get(check)
        if (check not in offered.definition.get("required_checks", []) or expected is None
                or canonical(translate_binding(expected, mapping)) != canonical(actual)
                or original.assets != offered.assets):
            issues.append({"field": "checks", "check": check,
                           "message": "Replacement changes a mandatory check responsibility"})
    if any(step.get("op") == "call" for step in _steps(original.definition.get("process", []))):
        from . import compiler

        try:
            original_program = original_program or compiler.compile_component(original)
            if compiler._descendant_proof(original_program, original):
                offered_program = offered_program or compiler.compile_component(
                    offered, pinned=original_program.components)
                issues.extend(compiler._preserve_descendants(original_program, original, offered_program, mapping))
        except (ContractError, KeyError) as error:
            issues.append({"field": "checks", "message": "Missing pinned descendant proof responsibilities",
                           "detail": str(error)})
    return issues


def append(definition: dict, fragment: dict) -> dict:
    """Extend a first experiment with ordinary, previously undeclared process elements."""
    named = {"inputs", "outputs", "materials", "dependencies", "delivery"}
    ordered = {"process", "claims", "cases"}
    if not isinstance(fragment, dict) or not fragment or set(fragment) - named - ordered:
        raise ContractError("Append requires named ports, materials, dependencies, steps, claims or cases")
    result = deepcopy(definition)
    for field, values in fragment.items():
        if field in named:
            if not isinstance(values, dict) or set(values).intersection(result.get(field, {})):
                raise ContractError(f"Append cannot replace an existing {field} declaration")
            result.setdefault(field, {}).update(deepcopy(values))
        else:
            if not isinstance(values, list):
                raise ContractError(f"Append requires an array of {field}")
            result.setdefault(field, []).extend(deepcopy(values))
    return result
