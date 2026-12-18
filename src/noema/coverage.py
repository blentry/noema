"""Preserve individual responsibilities in an explicitly selected joint call.

Coverage is a list of pinned members, each with component, revision, inputs,
outputs, checks and claims. Port mappings are ordinary model.select expressions.
The implementation supplies its checks and member claims explicitly.

check performs static validation. prepare returns a copy with frozen checker
responsibilities for runtime. Neither function searches for implementations.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .model import Component, ContractError, canonical, digest, select
from .semantics import UNSET, source_identity, validate_binding


def _issue(field: str, message: str, **detail: Any) -> dict:
    return {"field": field, "message": message, **detail}


def _same(left: Any, right: Any) -> bool:
    return canonical(left) == canonical(right)


def _steps(process):
    for step in process:
        yield step
        for field in ("body", "default"):
            yield from _steps(step.get(field, []))
        for field in ("cases", "branches"):
            for branch in step.get(field, {}).values():
                yield from _steps(branch)


def _members(original):
    if isinstance(original, Component):
        return [original]
    return list(original)


def _entries(mapping):
    return mapping.get("members", []) if isinstance(mapping, dict) else mapping


EFFECT_LEVELS = {"pure": 0, "read": 1, "external": 2}


def effect(component):
    """Return the strongest effect of the declared component and its steps."""
    effects = [component.definition.get("effect", "pure")]
    effects.extend(step.get("effect", "external") for step in _steps(
        component.definition.get("process", [])) if step.get("op") in {"run", "call", "ask"})
    return max((EFFECT_LEVELS.get(effect, 3) for effect in effects), default=0)


def _append(binding, path):
    result = deepcopy(binding)
    if not isinstance(result, dict):
        raise ValueError("A coverage mapping requires explicit selectors")
    if path:
        if "literal" in result:
            from .model import pointer
            return {"literal": pointer(result["literal"], path)}
        result["pointer"] = result.get("pointer", "") + path
    return result


def _projections(binding, path=""):
    """Enumerate exact selectors explicitly assembled into a public output."""
    yield binding, path
    if isinstance(binding, dict) and "object" in binding:
        for name, child in binding["object"].items():
            suffix = "/" + name.replace("~", "~0").replace("/", "~1")
            yield from _projections(child, path + suffix)
    elif isinstance(binding, dict) and "array" in binding:
        for index, child in enumerate(binding["array"]):
            yield from _projections(child, path + "/" + str(index))


def _translate(binding, member, entry):
    if isinstance(binding, list):
        return [_translate(item, member, entry) for item in binding]
    if not isinstance(binding, dict) or "literal" in binding:
        return deepcopy(binding)
    for field, direction in (("input", "inputs"), ("output", "outputs")):
        if field in binding:
            return _append(entry[direction][binding[field]], binding.get("pointer", ""))
    options = []
    for name, contract in member.outputs.items():
        for source, public_path in _projections(contract.get("binding", {})):
            if _same(source, binding):
                options.append((len(public_path), name, public_path))
            elif isinstance(source, dict):
                for kind in ("step", "environment"):
                    if kind not in binding or source.get(kind) != binding[kind]:
                        continue
                    prefix, path = source.get("pointer", ""), binding.get("pointer", "")
                    if path == prefix or path.startswith(prefix + "/"):
                        options.append((len(prefix), name, public_path + path[len(prefix):]))
    if options:
        _, name, suffix = max(options)
        return _append(entry["outputs"][name], suffix)
    if "step" in binding or "environment" in binding:
        raise ValueError("A member check uses an unmapped private result")
    return {key: _translate(item, member, entry) for key, item in binding.items()}


def _contract(component, binding):
    if not isinstance(binding, dict):
        return None
    if set(binding) == {"input"}:
        return component.inputs.get(binding["input"])
    if set(binding) == {"output"}:
        return component.outputs.get(binding["output"])
    for contract in component.outputs.values():
        if _same(binding, contract.get("binding")):
            return contract
    if "step" in binding:
        step = next((s for s in _steps(component.definition.get("process", []))
                     if s.get("id") == binding["step"]), {})
        if step:
            from .compiler import result_contract
            from .semantics import fields
            result = result_contract(step)
            if not binding.get("pointer"):
                return result
            if result is not None:
                return fields(result).get(binding["pointer"])
    return None


def _program(component, step):
    result = {key: deepcopy(step[key]) for key in ("op", "driver", "parameters", "independent")
              if key in step}
    driver = result.get("driver", {})
    for field in ("source", "main"):
        if isinstance(driver.get(field), str):
            path = driver[field]
            driver[field] = {"asset": component.assets[path]} if path in component.assets else path
    for field in ("resources", "modules"):
        if field in driver:
            driver[field] = {name: {"asset": component.assets[path]}
                             if isinstance(path, str) and path in component.assets else path
                             for name, path in driver[field].items()}
    result["effect"] = step.get("effect", "external")
    for field in ("component", "conditions", "premises", "fresh"):
        if field in step:
            result[field] = deepcopy(step[field])
    return result


def _claim(claim, member, entry, checks, claims=None):
    result = {key: _translate(value, member, entry) for key, value in claim.items()
              if key not in {"id", "title", "description", "checks", "premises"}}
    result["checks"] = [checks.get(name, name) for name in claim.get("checks", [])]
    if "premises" in claim:
        result["premises"] = []
        for premise in claim["premises"]:
            if isinstance(premise, str):
                result["premises"].append((claims or {}).get(premise, premise))
            else:
                value = _translate(premise, member, entry)
                if "claim" in value:
                    value["claim"] = (claims or {}).get(value["claim"], value["claim"])
                result["premises"].append(value)
    return result


def _plain_claim(claim):
    return {key: deepcopy(value) for key, value in claim.items()
            if key not in {"id", "title", "description"}}


def _build(original, implementation, coverage_map):
    issues, prepared = [], []
    if not isinstance(implementation, Component):
        return [_issue("implementation", "A pinned Component is required")], []
    try:
        members, entries = _members(original), _entries(coverage_map)
    except TypeError:
        return [_issue("coverage", "Coverage requires pinned members and a mapping array")], []
    if not members or any(not isinstance(member, Component) for member in members):
        return [_issue("members", "Coverage requires pinned member Components")], []
    if not isinstance(entries, (list, tuple)) or any(not isinstance(e, dict) for e in entries):
        return [_issue("coverage", "Coverage must be a mapping array")], []
    pins = {(member.id, member.revision): member for member in members}
    seen = set()
    if len(pins) != len(members):
        issues.append(_issue("members", "Member revisions must be distinct"))
    implementation_steps = {step["id"]: step for step in _steps(
        implementation.definition.get("process", []))}
    implementation_claims = {claim["id"]: claim for claim in implementation.definition.get("claims", [])}
    if effect(implementation) != max(effect(member) for member in members):
        issues.append(_issue("effect", "Joint implementation changes the member effect boundary"))
    for entry in entries:
        pin = entry.get("component"), entry.get("revision")
        if pin not in pins or pin in seen:
            issues.append(_issue("member", "Coverage requires each exact member revision once",
                                 component=pin[0], revision=pin[1]))
            continue
        seen.add(pin)
        member = pins[pin]
        start = len(issues)
        for direction in ("inputs", "outputs"):
            ports, mapping = getattr(member, direction), entry.get(direction, {})
            if not isinstance(mapping, dict) or set(mapping) != set(ports):
                issues.append(_issue(direction, "Every member port needs an explicit mapping",
                                     component=member.id))
                continue
            for name, binding in mapping.items():
                offered = _contract(implementation, binding)
                if offered is None:
                    issues.append(_issue(direction, "Mapped value has no explicit contract",
                                         component=member.id, port=name))
                    continue
                expected = deepcopy(ports[name])
                # Interface relations remain part of the contract under explicit renaming.
                for field in ("sameSourceAs", "differentFromPort", "projectFrom"):
                    target = expected.get("semantics", {}).get(field)
                    if isinstance(target, str) and target in mapping:
                        peer = mapping[target]
                        if isinstance(peer, dict) and direction[:-1] in peer:
                            expected["semantics"][field] = peer[direction[:-1]]
                errors = validate_binding(offered, expected, UNSET,
                                          witnesses=entry.get("witnesses", ()),
                                          bindings=entry.get("bindings", {}))
                errors.extend(validate_binding(expected, offered, UNSET,
                                               witnesses=entry.get("witnesses", ()),
                                               bindings=entry.get("bindings", {})))
                issues.extend({**error, "component": member.id, "port": name} for error in errors)
        if len(issues) != start:
            continue
        selected_checks = entry.get("checks", [])
        selected_claims = entry.get("claims", [])
        if (not isinstance(selected_checks, list) or len(set(selected_checks)) != len(selected_checks)
                or not isinstance(selected_claims, list)
                or len(set(selected_claims)) != len(selected_claims)):
            issues.append(_issue("checks", "Member checks and claims require distinct step and claim IDs"))
            continue
        if set(selected_checks) - implementation_steps.keys():
            issues.append(_issue("checks", "Coverage names a missing implementation check"))
            continue
        if set(selected_claims) - implementation_claims.keys():
            issues.append(_issue("claims", "Coverage names a missing implementation claim"))
            continue
        member_steps = {step["id"]: step for step in _steps(member.definition.get("process", []))}
        member_claims = member.definition.get("claims", [])
        mandatory = set(member.definition.get("required_checks", []))
        mandatory.update(check for claim in member_claims for check in claim.get("checks", []))
        responsibilities, check_map = [], {}
        for check_id in sorted(mandatory):
            original_check = member_steps.get(check_id)
            if original_check is None:
                issues.append(_issue("checks", "Original mandatory check is undefined", check=check_id))
                continue
            try:
                tested = _translate(original_check.get("inputs", {}), member, entry)
            except (KeyError, ValueError) as error:
                issues.append(_issue("checks", str(error), component=member.id, check=check_id))
                continue
            matches = [name for name in selected_checks if
                       _same(_program(member, original_check),
                             _program(implementation, implementation_steps[name])) and
                       _same(tested, implementation_steps[name].get("inputs", {}))]
            if len(matches) != 1:
                issues.append(_issue("checks", "Original check program and tested bindings must remain",
                                     component=member.id, check=check_id))
                continue
            name = matches[0]
            check_map[check_id] = name
            responsibilities.append({"step": name, "original_step": check_id, "inputs": tested,
                                     "program": digest(_program(member, original_check)),
                                     "independent": original_check.get("independent", False)})
        claim_map = {}
        for claim in member_claims:
            try:
                expected = _claim(claim, member, entry, check_map)
            except (KeyError, ValueError) as error:
                issues.append(_issue("claims", str(error), component=member.id))
                continue
            matches = [name for name in selected_claims if name not in claim_map.values() and
                       _same({k: v for k, v in expected.items() if k != "premises"},
                             {k: v for k, v in _plain_claim(implementation_claims[name]).items()
                              if k != "premises"})]
            if len(matches) == 1:
                claim_map[claim["id"]] = matches[0]
            else:
                issues.append(_issue("claims", "Member claim responsibility must be preserved exactly",
                                     component=member.id, claim=claim["id"]))
        for claim in member_claims:
            if claim["id"] in claim_map:
                expected = _claim(claim, member, entry, check_map, claim_map)
                if not _same(expected, _plain_claim(implementation_claims[claim_map[claim["id"]]])):
                    issues.append(_issue("premises", "Member claim premises changed", claim=claim["id"]))
        for field in ("premises", "conditions"):
            supplied = implementation.definition.get(field, [])
            for premise in member.definition.get(field, []):
                if not any(_same(premise, value) for value in supplied):
                    issues.append(_issue(field, "Joint implementation removes a member prerequisite",
                                         component=member.id))
        prepared.append({**deepcopy(entry), "responsibilities": responsibilities,
                         "contracts": {"inputs": deepcopy(member.inputs),
                                       "outputs": deepcopy(member.outputs)},
                         "claim_map": claim_map,
                         "implementation": {"component": implementation.id,
                                            "revision": implementation.revision}})
    if seen != set(pins):
        issues.append(_issue("members", "Coverage omits an original member revision"))
    return issues, prepared


def check(original, implementation: Component, coverage_map) -> list[dict]:
    """Check pinned interfaces, explicit mappings, original checks and prerequisites."""
    try:
        return _build(original, implementation, coverage_map)[0]
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return [_issue("coverage", "Malformed coverage declaration", detail=str(error))]


def prepare(original, implementation: Component, coverage_map) -> list[dict]:
    """Freeze the runtime responsibilities after static validation, without mutation."""
    issues = check(original, implementation, coverage_map)
    if issues:
        raise ContractError("Invalid joint implementation coverage", issues=issues)
    return _build(original, implementation, coverage_map)[1]


def checker_identity(component: Component, step: dict) -> str:
    """Fingerprint the checker actually selected by the executor."""
    return digest(_program(component, step))


def _source_projection(source, suffix):
    """Follow recorded structure before extending an occurrence's pointer."""
    if isinstance(source, dict) and "source" in source and not any(
        key in source for key in ("ports", "object", "array")
    ):
        return _source_projection(source["source"], suffix)
    if not isinstance(suffix, str) or (suffix and not suffix.startswith("/")):
        raise ValueError("Source selectors require absolute JSON Pointers")
    if suffix and isinstance(source, dict):
        raw, separator, rest = suffix[1:].partition("/")
        name = raw.replace("~1", "/").replace("~0", "~")
        tail = "/" + rest if separator else ""
        if "ports" in source:
            ports = source["ports"]
            if not isinstance(ports, dict) or name not in ports:
                raise ValueError("Missing actual source for the selected call output")
            return _source_projection(ports[name], tail)
        if "object" in source:
            fields = source["object"]
            if not isinstance(fields, dict) or name not in fields:
                raise ValueError("Missing source for the selected object field")
            return _source_projection(fields[name], tail)
        if "array" in source:
            rows = source["array"]
            if (not isinstance(rows, list) or not name.isdigit()
                    or (len(name) > 1 and name[0] == "0") or int(name) >= len(rows)):
                raise ValueError("Missing source for the selected array item")
            return _source_projection(rows[int(name)], tail)
    if not suffix and isinstance(source, dict):
        if "object" in source:
            return {"object": {name: _source_projection(child, "")
                               for name, child in source["object"].items()}}
        if "array" in source:
            return {"array": [_source_projection(child, "") for child in source["array"]]}
        if "literal" in source:
            return deepcopy(source)
    identity = source_identity(source)
    if identity is None:
        # Fixed literals are values rather than occurrence identities. Their
        # projections preserve the original fixed expression and selected path.
        if isinstance(source, dict) and "literal" in source:
            return {**deepcopy(source), "pointer": source.get("pointer", "") + suffix}
        raise ValueError("Missing occurrence identity for a tested binding")
    if suffix:
        if not isinstance(identity, dict):
            identity = {"id": identity}
        identity["pointer"] = identity.get("pointer", "") + suffix
    return identity


def bound_sources(expression, values: dict):
    """Resolve source identities alongside model.select, retaining every pointer.

    values has inputs, steps, optional outputs and sources. sources is indexed by
    'input:name', 'step:name', 'output:name', 'environment:name' or 'item'. Calls
    may include ports={output_name: actual_source}. An object/array source follows
    its fields/items before appending the remaining pointer to an occurrence.
    Content hashes alone cannot serve as sources.
    """
    if not isinstance(expression, dict):
        return {"literal": digest(expression)}
    if "literal" in expression:
        return {"literal": digest(_value(expression, values))}
    for kind in ("input", "step", "output", "environment", "item"):
        if kind not in expression:
            continue
        key = "item" if kind == "item" else kind + ":" + expression[kind]
        return _source_projection(values.get("sources", {}).get(key), expression.get("pointer", ""))
    if "object" in expression:
        return {"object": {key: bound_sources(binding, values)
                           for key, binding in expression["object"].items()}}
    if "array" in expression:
        return {"array": [bound_sources(binding, values) for binding in expression["array"]]}
    return {key: bound_sources(binding, values) for key, binding in expression.items()}


def iteration_source(step, index, namespace):
    """Project a repetition onto the input occurrence that supplied this element."""
    if "items" not in step:
        return {"literal": digest(index)}
    return _source_projection(bound_sources(step["items"], namespace), "/" + str(index))


def _value(binding, values):
    return select(binding, values.get("inputs", {}), values.get("steps", {}),
                  item=values.get("item"), environments=values.get("environments", {}),
                  outputs=values.get("outputs", {}))


def _passed(observation):
    result = observation.get("result")
    if isinstance(result, dict):
        result = result.get("verdict") if not result.get("conditions") else None
    return ((result is True or result == "pass") and not observation.get("conditions")
            and observation.get("status") not in {"skipped", "missing", "failed"})


def runtime(mapping, values: dict, observations: list[dict]) -> list[dict]:
    """Require each original check on the actual mapped values and occurrences.

    Pass prepare's result and the current invocation namespace. Each observation
    contains step, event, result, bindings (resolved source identities), values
    (actual checker inputs) and, when declared, independent=True. If values has
    invocation, the observation must name that same invocation. A whole-call check
    cannot replace a missing member check. Separate member execution remains an
    explicit caller decision.
    """
    issues = []
    entries = _entries(mapping)
    if not isinstance(entries, (list, tuple)) or not isinstance(values, dict):
        return [_issue("coverage", "Runtime requires prepared coverage and an invocation namespace")]
    for entry in entries:
        if not isinstance(entry, dict) or "responsibilities" not in entry or "contracts" not in entry:
            issues.append(_issue("coverage", "Runtime requires prepared member responsibilities"))
            continue
        component = entry["component"]
        peer_sources = {}
        for direction in ("inputs", "outputs"):
            for name, binding in entry[direction].items():
                try:
                    peer_sources[name] = bound_sources(binding, values)
                except (KeyError, IndexError, TypeError, ValueError):
                    pass
        for direction in ("inputs", "outputs"):
            for name, binding in entry[direction].items():
                contract = entry["contracts"][direction][name]
                try:
                    value = _value(binding, values)
                    offered = {**contract, "source": peer_sources.get(name)}
                    errors = validate_binding(offered, contract, value, bindings=peer_sources)
                    issues.extend({**error, "component": component, "port": name} for error in errors)
                except (KeyError, IndexError, TypeError, ValueError) as error:
                    issues.append(_issue(direction, "Mapped member value is unavailable",
                                         component=component, port=name, detail=str(error)))
        for responsibility in entry["responsibilities"]:
            name = responsibility["step"]
            records = [observation for observation in observations if observation.get("step") == name]
            if not records:
                issues.append(_issue("checks", "Original member check has no actual observation",
                                     component=component, check=name))
                continue
            try:
                tested = {key: _value(binding, values)
                          for key, binding in responsibility["inputs"].items()}
                sources = {key: bound_sources(binding, values)
                           for key, binding in responsibility["inputs"].items()}
            except (KeyError, IndexError, TypeError, ValueError) as error:
                issues.append(_issue("bindings", str(error), component=component, check=name))
                continue
            for observation in records:
                detail = {"component": component, "check": name, "event": observation.get("event")}
                if not isinstance(observation.get("event"), str) or not observation["event"]:
                    issues.append(_issue("event", "Member proof needs an actual check event", **detail))
                if "invocation" in values and observation.get("invocation") != values["invocation"]:
                    issues.append(_issue("invocation", "Check belongs to a different invocation", **detail))
                if not _passed(observation):
                    issues.append(_issue("checks", "Original member check did not pass unconditionally", **detail))
                if not _same(observation.get("values"), tested):
                    issues.append(_issue("values", "Check tested different member values", **detail))
                if not _same(observation.get("bindings"), sources):
                    issues.append(_issue("bindings", "Check tested different artifact occurrences", **detail))
                if responsibility["independent"] and observation.get("independent") is not True:
                    issues.append(_issue("independent", "Member check requires independent evidence", **detail))
                if observation.get("program") != responsibility["program"]:
                    issues.append(_issue("program", "Observed checker differs from the pinned program", **detail))
    return issues
