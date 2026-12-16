"""Compile explicit calls, scoped selectors and pinned proof responsibilities."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from . import coverage, semantics
from .model import Component, ContractError, EFFECTS, FORMAT, OPERATIONS, Program, canonical, digest, pointer


def key(component: Component) -> str:
    return component.id + "@" + component.revision


def _require(name, issues):
    if issues:
        raise ContractError(f"Invalid {name}: {issues[0]['message']}",
                            issues=[{**issue, "name": name} for issue in issues])


def validate_value(contract: dict, value: Any, *, name: str = "value") -> None:
    """Validate the value itself. Peer identities are checked on the connection."""
    _require(name, semantics.validate_binding(contract, {}, value))


def contract_match(offered: dict, required: dict, *, witnesses=(), bindings=None) -> list[dict]:
    return semantics.validate_binding(offered, required, semantics.UNSET,
                                      witnesses=witnesses, bindings=bindings)


def _name(value, context):
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{context} requires a nonempty name")
    return value


def _object(value, context):
    if not isinstance(value, dict):
        raise ContractError(f"{context} must be a named object")
    return value


def _names(value, context):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ContractError(f"{context} requires an array of names")
    if len(set(value)) != len(value):
        raise ContractError(f"{context} requires distinct names")
    return value


def _contract(contract, name):
    _object(contract, name)
    _require(name, semantics.validate_binding(contract, {}, semantics.UNSET))
    if "default" in contract:
        validate_value(contract, contract["default"], name=name)
    if "default_source" in contract:
        source = _object(contract["default_source"], name + " default source")
        if "default" not in contract or not isinstance(source.get("simulation", False), bool):
            raise ContractError(f"Invalid default source for {name}")
        _names(source.get("conditions", []), name + " conditions")


def _validate_contracts(definition):
    all_ports = set(definition.get("inputs", {})) | set(definition.get("outputs", {}))
    for direction in ("inputs", "outputs"):
        ports = _object(definition.get(direction, {}), direction)
        for name, contract in ports.items():
            _name(name, direction)
            _contract(contract, name)
            _name(contract.get("concept"), f"Concept on {name}")
            if direction == "outputs" and "binding" not in contract:
                raise ContractError(f"Output {name} has no explicit binding")
            for field in ("sameSourceAs", "differentFromPort", "projectFrom"):
                peer = contract.get("semantics", {}).get(field, contract.get(field))
                if peer is not None and (peer not in all_ports or peer == name):
                    raise ContractError(f"Invalid {field} peer on {name}")


@dataclass(frozen=True)
class _Result:
    """Type of a step value, including the named outputs of an explicit call."""

    operation: str
    contract: dict | None = None
    ports: dict | None = None


@dataclass(frozen=True)
class _StepIR:
    """One typed process step, kept separate even when calls share a target."""

    path: str
    operation: str
    inputs: dict
    output: dict | None
    output_ports: dict | None
    effect: str
    driver: dict | None
    target: str | None
    target_revision: str | None
    slot: dict | None
    claims: tuple[str, ...]


def _field(contract, suffix):
    if contract is None or not suffix:
        return contract
    return semantics.fields(contract).get(suffix)


def result_contract(step: dict) -> dict | None:
    """Unify a run's whole-value output_contract and pointer-selected outputs.

    outputs is a named object of contracts. binding={pointer: '/...'} selects a
    field of the run result; without binding the field name supplies that pointer.
    Both forms are checked here and by validate_value at runtime. An overlapping
    field must have the same declared contract.
    """
    whole = deepcopy(step.get("output_contract"))
    if whole is not None:
        _contract(whole, f"{step['id']}.output_contract")
    ports = _object(step.get("outputs", {}), f"{step['id']}.outputs")
    if not ports:
        return whole
    combined = semantics.fields(whole or {})
    for name, declaration in ports.items():
        _name(name, "run output")
        _contract(declaration, name)
        binding = declaration.get("binding", {"pointer": "/" + name.replace("~", "~0").replace("/", "~1")})
        path = binding.get("pointer") if isinstance(binding, dict) else None
        if (not isinstance(binding, dict) or set(binding) != {"pointer"}
                or not isinstance(path, str) or not path.startswith("/")
                or re.search(r"~(?![01])", path)):
            raise ContractError(f"Run output {name} requires a result field pointer")
        value = {k: v for k, v in declaration.items() if k != "binding"}
        if path in combined and canonical(combined[path]) != canonical(value):
            raise ContractError(f"Run output {name} conflicts with output_contract")
        combined[path] = value
    result = whole or {}
    result["fields"] = combined
    result.get("semantics", {}).pop("fields", None)
    return result


def _selector(binding, inputs, known, *, item=False, outputs=None):
    """Check selectors in the same lexical scope used by model.select."""
    if not isinstance(binding, dict):
        return None
    selectors = {"input", "step", "output", "environment", "literal", "item", "object", "array"}
    kinds = selectors.intersection(binding)
    if not kinds:
        if "pointer" in binding:
            raise ContractError("A pointer needs an explicit selector")
        for value in binding.values():
            _selector(value, inputs, known, item=item, outputs=outputs)
        return None
    if len(kinds) != 1 or set(binding) - kinds - {"pointer"}:
        raise ContractError("Ambiguous selector or unknown selector field")
    kind = next(iter(kinds))
    name, suffix = binding[kind], binding.get("pointer", "")
    if not isinstance(suffix, str) or (suffix and not suffix.startswith("/")) or re.search(r"~(?![01])", suffix):
        raise ContractError(f"Invalid JSON Pointer {suffix!r}")
    if kind in {"object", "array"}:
        if suffix or not isinstance(name, dict if kind == "object" else list):
            raise ContractError(f"Invalid {kind} binding")
        for value in name.values() if kind == "object" else name:
            _selector(value, inputs, known, item=item, outputs=outputs)
        return None
    if kind == "literal":
        try:
            pointer(name, suffix)
        except (TypeError, KeyError, IndexError, ValueError) as error:
            raise ContractError(f"Invalid literal selector {suffix}") from error
        return None
    if kind == "item":
        if not item or name is not True:
            raise ContractError("An item selector requires a repeat body")
        return None
    _name(name, kind)
    if kind in {"input", "output"}:
        ports = inputs if kind == "input" else outputs or {}
        if name not in ports:
            raise ContractError(f"Unknown {kind} {name}")
        return _field(ports[name], suffix)
    if name not in known:
        raise ContractError(f"Unknown {kind} {name}")
    if kind == "environment":
        return None
    result = known[name]
    if result.ports is not None and suffix:
        token = suffix[1:].partition("/")[0]
        port = token.replace("~1", "/").replace("~0", "~")
        if port not in result.ports:
            raise ContractError(f"Unknown output {port} on {name}")
        return _field(result.ports[port], suffix[len(token) + 1:])
    return _field(result.contract, suffix)


def _connect(name, expression, offered, required, witnesses, bindings):
    if offered is not None:
        presented = {**offered, "source": bindings[name]}
        # A selected union alternative is still checked against the receiving
        # port's full schema at execution. Its nominal concept remains unchanged.
        schema = offered.get("schema")
        if isinstance(schema, dict) and any(required.get("schema") in schema.get(kind, [])
                                            for kind in ("oneOf", "anyOf")):
            presented["schema"] = required["schema"]
        _require(name, contract_match(presented, required, witnesses=witnesses, bindings=bindings))
    elif not isinstance(expression, dict) or "literal" in expression:
        value = pointer(expression["literal"], expression.get("pointer", "")) \
            if isinstance(expression, dict) else expression
        validate_value(required, value, name=name)


def _source(binding):
    if isinstance(binding, dict):
        for field in ("input", "step", "environment", "item"):
            if field in binding:
                return {"id": f"{field}:{binding[field]}", "pointer": binding.get("pointer", "")}
    return None


def _call(step, offered, target, witnesses):
    name = step["id"]
    slot = step.get("slot", {}).get("contract", {})
    ports = target.inputs if target else slot.get("inputs")
    if ports is not None:
        extra = set(offered) - ports.keys()
        if extra and not (target and target.definition.get("allow_extra_inputs")):
            raise ContractError(f"Undeclared inputs on {name}: {sorted(extra)}")
        missing = [port for port, declaration in ports.items()
                   if port not in offered and "default" not in declaration]
        if missing:
            raise ContractError(f"Unbound inputs on {name}: {missing}")
        bindings = {port: _source(expr) for port, expr in step.get("inputs", {}).items()}
        for port, declaration in ports.items():
            if port in offered:
                _connect(port, step["inputs"][port], offered[port], declaration, witnesses, bindings)
    if target:
        if "effect" in step and coverage.effect(target) > coverage.EFFECT_LEVELS[step["effect"]]:
            raise ContractError(f"Call {name} understates the selected effect")
        for direction in ("inputs", "outputs"):
            if direction not in slot:
                continue
            before, after = slot[direction], getattr(target, direction)
            if before.keys() != after.keys():
                raise ContractError(f"Method {name} changes {direction}")
            for port, contract in before.items():
                _require(port, contract_match(after[port], contract, witnesses=witnesses))
                _require(port, contract_match(contract, after[port], witnesses=witnesses))
        if "effect" in slot and coverage.effect(target) != coverage.EFFECT_LEVELS.get(slot["effect"]):
            raise ContractError(f"Method {name} changes the required effect")
        if "claims" in slot:
            def obligations(rows):
                return sorted(({
                    k: v for k, v in claim.items()
                    if k not in {"id", "checks", "title", "description"}
                } for claim in rows), key=canonical)
            if obligations(slot["claims"]) != obligations(target.definition.get("claims", [])):
                raise ContractError(f"Method {name} changes the required claims")
            if any(claim.get("checks") for claim in slot["claims"]) and any(
                not claim.get("checks") for claim in target.definition.get("claims", [])
            ):
                raise ContractError(f"Method {name} removes a required check")
    return _Result("call", ports=target.outputs if target else slot.get("outputs"))


def _steps(steps, definition, known, unresolved, *, resolve=None, path="process", item=False,
           typed=None, methods=None):
    if not isinstance(steps, list):
        raise ContractError(f"{path} must be an ordered step array")
    inputs = definition.get("inputs", {})
    for step in steps:
        _object(step, path)
        name, operation = _name(step.get("id"), path), step.get("op")
        if name in known or "/" in name:
            raise ContractError(f"Repeated or invalid step id {name}")
        if operation not in OPERATIONS:
            raise ContractError(f"Unknown operation {operation} on {name}")
        if step.get("effect", "external") not in EFFECTS:
            raise ContractError(f"Invalid effect on {name}")
        if "witnesses" in step and not isinstance(step["witnesses"], list):
            raise ContractError(f"Witnesses on {name} require a finite array")
        local = f"{path}/{name}"
        supplied = _object(step.get("inputs", {}), local)
        offered = {port: _selector(binding, inputs, known, item=item)
                   for port, binding in supplied.items()}
        result = _Result(operation, result_contract(step))
        target = None
        slot = step.get("slot", {}).get("contract", {})
        if result.contract is not None:
            _contract(result.contract, local)
        if operation == "run":
            if _object(step.get("driver", {}), local).get("kind") not in {"python", "command", "cwl"}:
                raise ContractError(f"Step {name} requires an execution driver")
        elif operation == "call":
            reference = step.get("component")
            slot = _object(step.get("slot", {}), local)
            if "slot" in step:
                contract = _object(slot.get("contract"), local)
                if not contract:
                    raise ContractError(f"Empty method contract on {name}")
                if "effect" in contract and contract["effect"] not in EFFECTS:
                    raise ContractError(f"Invalid method effect on {name}")
                for direction in ("inputs", "outputs"):
                    for port, declaration in _object(contract.get(direction, {}), direction).items():
                        _contract(declaration, port)
                for obligation in contract.get("obligations", []):
                    if obligation not in definition.get("claims", []):
                        raise ContractError(f"Slot {name} loses a required claim")
            if reference is None:
                if not slot:
                    raise ContractError(f"Call {name} needs a component or a typed method position")
                if name not in (methods or {}):
                    unresolved.append({"kind": "method", "step": name, "path": local,
                                       "component": definition["id"], "contract": slot["contract"]})
            else:
                _name(reference, local)
            target = resolve(reference) if reference and resolve else (methods or {}).get(name)
            witnesses = [*definition.get("witnesses", []), *step.get("witnesses", [])]
            result = _call(step, offered, target, witnesses)
        elif operation == "ask":
            _name(step.get("question"), f"Question {name}")
            if step.get("purpose", "fact") not in {"fact", "choice", "assumption", "evidence"}:
                raise ContractError(f"Invalid question purpose on {name}")
            _contract(step.get("answer", {}), name)
            result = _Result(operation, step.get("answer"))
        elif operation in {"switch", "parallel"}:
            field = "cases" if operation == "switch" else "branches"
            branches = _object(step.get(field), local)
            if operation == "switch":
                if "value" not in step:
                    raise ContractError(f"Switch {name} needs a selector")
                _selector(step["value"], inputs, known, item=item)
            elif not branches:
                raise ContractError(f"Parallel {name} requires named branches")
            results = _object(step.get("results", {}), local)
            if set(results) - branches.keys():
                raise ContractError(f"Unknown result branch on {name}")
            for label, branch in branches.items():
                if "/" in _name(label, local):
                    raise ContractError(f"Invalid branch label on {name}")
                inner = _steps(branch, definition, dict(known), unresolved, resolve=resolve,
                               path=f"{local}/{label}", item=item, typed=typed, methods=methods)
                _selector(results.get(label, step.get("result")), inputs, inner, item=item)
            if "default" in step:
                inner = _steps(step["default"], definition, dict(known), unresolved, resolve=resolve,
                               path=f"{local}/default", item=item, typed=typed, methods=methods)
                _selector(step.get("result"), inputs, inner, item=item)
        elif operation == "repeat":
            if type(step.get("max_iterations")) is not int or step["max_iterations"] < 0:
                raise ContractError(f"Repeat {name} requires a finite iteration bound")
            _selector(step.get("items"), inputs, known, item=item)
            inner = _steps(step.get("body", []), definition, dict(known), unresolved,
                           resolve=resolve, path=local, item=True, typed=typed, methods=methods)
            for field in ("result", "until"):
                _selector(step.get(field), inputs, inner, item=True)
        if typed is not None:
            claims = tuple(claim["id"] for claim in definition.get("claims", [])
                           if name in claim.get("checks", []))
            typed.append(_StepIR(
                local, operation,
                {port: {"binding": deepcopy(binding),
                        "contract": deepcopy(offered.get(port)),
                        **({"required": deepcopy(target.inputs[port])}
                           if target is not None and port in target.inputs else {})}
                 for port, binding in supplied.items()},
                deepcopy(result.contract) if result.contract is not None else None,
                deepcopy(result.ports) if result.ports is not None else None,
                step.get("effect", "external"), deepcopy(step.get("driver")),
                target.id if target else None, target.revision if target else None,
                deepcopy(slot) if slot else None, claims,
            ))
        known[name] = result
    return known


def _validate(definition, *, resolve=None, unresolved=None, typed=None, methods=None):
    if not isinstance(definition, dict) or definition.get("format") != FORMAT:
        raise ContractError(f"Expected {FORMAT}")
    for field in ("id", "version", "title", "scope"):
        _name(definition.get(field), field)
    if "effect" in definition and definition["effect"] not in EFFECTS:
        raise ContractError("Invalid component effect")
    if "witnesses" in definition and not isinstance(definition["witnesses"], list):
        raise ContractError("Witnesses require a finite array")
    _validate_contracts(definition)
    inputs, outputs = definition.get("inputs", {}), definition.get("outputs", {})
    known = _steps(definition.get("process", []), definition, {},
                   unresolved if unresolved is not None else [], resolve=resolve, typed=typed,
                   methods=methods)
    all_steps = list(_walk(definition.get("process", [])))
    for step in all_steps:
        if "conditions" in step:
            _names(step["conditions"], step["id"] + " conditions")
        if step.get("slot") and sum(other["id"] == step["id"] for other in all_steps) != 1:
            raise ContractError(f"Method position {step['id']} requires a unique component-local id")
    bindings = {name: _source(contract["binding"]) for name, contract in outputs.items()}
    for name, contract in outputs.items():
        expression = contract["binding"]
        offered = _selector(expression, inputs, known)
        _connect(name, expression, offered, contract, definition.get("witnesses", []), bindings)
    claims = definition.get("claims", [])
    if not isinstance(claims, list):
        raise ContractError("Claims must be an array")
    identities = _names([_object(c, "claim").get("id") for c in claims], "Claims")
    for claim in claims:
        name = claim["id"]
        checks = _names(claim.get("checks", []), name)
        if any(check not in known or known[check].operation not in {"run", "call", "ask"}
               for check in checks):
            raise ContractError(f"Claim {name} names an unknown check")
        if set(_names(claim.get("premises", []), name)) - set(identities):
            raise ContractError(f"Claim {name} names an unknown premise")
        if claim.get("expected", "pass") not in {"pass", "fail", "any"}:
            raise ContractError(f"Claim {name} has an invalid expectation")
        for argument in _object(claim.get("arguments", {}), name).values():
            _selector(argument, inputs, known)
        _selector(claim.get("result"), inputs, known)
    if set(_names(definition.get("required_checks", []), "required_checks")) - known.keys():
        raise ContractError("Unknown mandatory check")
    for case in definition.get("cases", []):
        _selector(case.get("checker_inputs"), inputs, {}, outputs=outputs)
    return known


def validate_definition(definition: dict) -> None:
    try:
        _validate(definition)
    except (KeyError, TypeError, AttributeError) as error:
        raise ContractError(f"Malformed process definition: {error}") from error


def _coverage_entries(component):
    value = component.definition.get("coverage", [])
    entries = value.get("members") if isinstance(value, dict) else value
    if not isinstance(entries, list):
        raise ContractError("Coverage requires an array of pinned member mappings")
    return entries


def coverage_for(program: Program, component: Component) -> list[dict]:
    """Rebuild runtime responsibilities solely from the pinned program snapshot."""
    entries = _coverage_entries(component)
    if not entries:
        return []
    try:
        originals = []
        normalized = []
        owner = key(component)
        for row in entries:
            alias = row["component"]
            if row.get("revision"):
                identity = alias + "@" + row["revision"]
            else:
                identity = program.bindings[owner + ":" + alias]
            originals.append(program.components[identity])
            normalized.append({**row, "component": program.components[identity].id,
                               "revision": program.components[identity].revision})
    except (KeyError, TypeError) as error:
        raise ContractError("Missing pinned coverage member") from error
    return coverage.prepare(originals, component, normalized)


def typed_ir(program: Program) -> dict:
    """Return the serializable typed process IR reconstructed from pinned JSON.

    Call-site records remain distinct by path; target identity always includes the
    resolved immutable revision. The IR is derived from the durable component JSON
    and bindings, so the SQLite snapshot needs no second source of truth.
    """
    result = {"format": "noema.process-ir/1", "root": key(program.root), "components": {}}
    for identity, component in sorted(program.components.items()):
        typed_calls = []

        def resolve(alias):
            target = program.bindings.get(identity + ":" + str(alias))
            return program.components[target] if target else None

        selections = {step["id"]: program.bindings[identity + ":$method:" + step["id"]]
                      for step in _walk(component.definition.get("process", []))
                      if identity + ":$method:" + step["id"] in program.bindings}
        _validate(component.definition, resolve=resolve, typed=typed_calls,
                  methods={name: program.components[target] for name, target in selections.items()})
        result["components"][identity] = {
            "id": component.id, "revision": component.revision,
            "assets": deepcopy(component.assets),
            "inputs": deepcopy(component.inputs), "outputs": deepcopy(component.outputs),
            "steps": [{"path": row.path, "op": row.operation, "inputs": row.inputs,
                       "output": row.output, "output_ports": row.output_ports,
                       "effect": row.effect, "driver": row.driver,
                       "component": row.target, "revision": row.target_revision,
                       "slot": row.slot, "claims": list(row.claims)} for row in typed_calls],
            "coverage": coverage_for(program, component),
            "selected_methods": selections,
        }
    return result


def _walk(steps):
    for step in steps:
        yield step
        for field in ("body", "default"):
            yield from _walk(step.get(field, []))
        for field in ("cases", "branches"):
            for branch in step.get(field, {}).values():
                yield from _walk(branch)


def _original_method(program, owner, original):
    if not isinstance(original, (str, dict)):
        return None
    if isinstance(original, str):
        identity = program.bindings.get(key(owner) + ":" + original)
    elif "id" in original and "revision" in original:
        identity = original["id"] + "@" + original["revision"]
    elif "component" in original:
        if "revision" in original:
            identity = original["component"] + "@" + original["revision"]
        else:
            alias = original["component"]
            identity = key(owner) if alias == "self" else program.bindings.get(key(owner) + ":" + alias)
    else:
        return None
    if identity not in program.components:
        raise ContractError("The original method revision is not pinned in this Program")
    return program.components[identity]


def _same_names(mapping, inputs, outputs):
    if mapping is None or mapping == {}:
        return
    _object(mapping, "method mapping")
    if set(mapping).issubset({"inputs", "outputs"}):
        for direction, names in (("inputs", inputs), ("outputs", outputs)):
            _object(mapping.get(direction, {}), direction)
            for before, after in mapping.get(direction, {}).items():
                if before not in names or before != after:
                    raise ContractError("Method selection currently requires same-name port mapping")
    elif any(before not in set(inputs) | set(outputs) or before != after
             for before, after in mapping.items()):
        raise ContractError("Method selection currently requires same-name port mapping")


def _exact_run_method(owner, original, selected):
    """Check a fixed run wrapped as one component with unchanged named inputs."""
    steps = selected.definition.get("process", [])
    if len(steps) != 1 or steps[0].get("op") != "run":
        raise ContractError("An unformalized run requires its exact original program")
    actual = steps[0]
    if coverage.checker_identity(owner, original) != coverage.checker_identity(selected, actual):
        raise ContractError("An unformalized run changes its fixed program or materials")
    expected_names = set(original.get("inputs", {}))
    if expected_names != set(selected.inputs):
        raise ContractError("An exact run wrapper must preserve its named inputs")
    if any(actual.get("inputs", {}).get(name) != {"input": name} for name in expected_names):
        raise ContractError("An exact run wrapper changes its input bindings")
    if set(actual.get("inputs", {})) != expected_names:
        raise ContractError("An exact run wrapper changes its input bindings")
    if len(selected.outputs) != 1:
        raise ContractError("An exact run wrapper must expose its unchanged whole result")
    output = next(iter(selected.outputs.values()))
    if output.get("binding") != {"step": actual["id"]}:
        raise ContractError("An exact run wrapper cannot project or reshape the original result")
    if selected.definition.get("claims"):
        raise ContractError("An exact run wrapper cannot add proof to an unformalized result")


def method_issues(program: Program, owner: Component, step: dict, component: Component, *,
                  mapping=None) -> list[dict]:
    """Check one explicitly selected slot candidate against its pinned obligations."""
    from . import reuse

    try:
        if key(owner) not in program.components or program.components[key(owner)] != owner:
            raise ContractError("A method owner must be pinned in this Program")
        matches = [declared for declared in _walk(owner.definition.get("process", []))
                   if declared.get("id") == step.get("id")]
        if len(matches) != 1 or canonical(matches[0]) != canonical(step):
            raise ContractError("A method position must identify one unchanged declared step")
        if step.get("op") != "call" or not isinstance(step.get("slot", {}).get("contract"), dict):
            raise ContractError("Method selection requires an explicit typed slot")
        contract = step["slot"]["contract"]
        _same_names(mapping, component.inputs, component.outputs)

        def resolve(alias):
            target = program.bindings.get(key(owner) + ":" + alias)
            return program.components[target] if target else None

        selected = {record["id"]: program.components[program.bindings[
                        key(owner) + ":$method:" + record["id"]]]
                    for record in _walk(owner.definition.get("process", []))
                    if key(owner) + ":$method:" + record["id"] in program.bindings}
        _validate(owner.definition, resolve=resolve, methods={**selected, step["id"]: component})
        for obligation in contract.get("obligations", []):
            if obligation not in owner.definition.get("claims", []):
                raise ContractError("Method selection loses a parent slot obligation")
        source = contract.get("original")
        original = _original_method(program, owner, source)
        if original is not None:
            return reuse.replacement(original, component, mapping)
        if isinstance(source, dict) and source.get("op") == "run":
            formal = {"inputs", "outputs", "claims"}.issubset(contract)
            if not formal:
                _exact_run_method(owner, source, component)
            elif not contract["claims"]:
                _exact_run_method(owner, source, component)
            else:
                template = {"id": owner.id + "/method/" + step["id"],
                            "inputs": contract["inputs"], "outputs": contract["outputs"],
                            "claims": contract["claims"], "effect": contract.get("effect", "external"),
                            "process": contract.get("process", [source])}
                original = Component(template["id"], digest(template), template,
                                     owner.directory, owner.assets)
                return reuse.replacement(original, component, mapping)
        elif source is None:
            if not {"inputs", "outputs", "claims", "effect"}.issubset(contract):
                raise ContractError("An open method requires explicit interfaces, claims and effect")
        else:
            raise ContractError("The original method has no pinned replacement contract")
        return []
    except ContractError as error:
        return error.issues
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return [{"field": "method", "message": "Malformed method selection", "detail": str(error)}]


def select_method(program: Program, owner: Component, step: dict, component, *,
                  mapping=None, libraries=()) -> Program:
    """Pin one explicitly selected method and its closure without altering the root.

    The durable edge is key(owner)+':$method:'+step['id']. Repeating an identical
    choice is idempotent; changing an already pinned choice requires revision.
    Port mappings preserve names.
    """
    from . import components

    selected = component if isinstance(component, Component) else components.resolve(component, libraries)
    child = compile_component(selected, libraries)
    selected = child.root
    _require(step.get("id", "method"), method_issues(program, owner, step, selected, mapping=mapping))
    edge = key(owner) + ":$method:" + step["id"]
    selected_key = key(selected)
    if edge in program.bindings:
        if program.bindings[edge] != selected_key:
            raise ContractError("This method position is already pinned to a different revision")
        return program
    found, bindings = dict(program.components), dict(program.bindings)
    for identity, candidate in child.components.items():
        if identity in found and found[identity] != candidate:
            before, after = found[identity], candidate
            if before.definition != after.definition or before.assets != after.assets:
                raise ContractError("Conflicting immutable component revision in method closure")
        else:
            found[identity] = candidate
    for alias, identity in child.bindings.items():
        if alias in bindings and bindings[alias] != identity:
            raise ContractError("Selected method conflicts with an existing pinned call")
        bindings[alias] = identity
    bindings[edge] = selected_key
    unresolved = [record for record in program.unresolved
                  if not (record.get("component") == owner.id and record.get("step") == step["id"])]
    for record in child.unresolved:
        if record not in unresolved:
            unresolved.append(record)
    fingerprint = digest({"components": sorted(found), "bindings": bindings, "compiler": 1})
    result = Program(program.root, found, fingerprint, tuple(unresolved), bindings)
    typed_ir(result)
    return result


def compile_component(component: Component | dict, libraries: list | None = None,
                      *, directory: str | Path | None = None, pinned=None) -> Program:
    """Pin only explicitly selected revisions. Recursive edges reuse the same node."""
    from . import components

    found, bindings, unresolved = {}, {}, []
    available = dict(pinned or {})

    def visit(current):
        owner = key(current)
        if owner in found:
            return
        found[owner] = current
        siblings = current.definition.get("components", {})

        def resolve(reference):
            if reference in ("self", current.id):
                return current
            if isinstance(reference, dict) and "local" in reference:
                reference = "#" + _name(reference["local"], "Local component")
            if isinstance(reference, str) and reference.startswith("#"):
                identity = reference[1:]
                if identity == current.id:
                    return current
                if identity not in siblings or siblings[identity].get("id") != identity:
                    raise ContractError(f"Unknown local component {reference}")
                return components.freeze({**siblings[identity], "components": siblings}, current.directory)
            if isinstance(reference, str):
                path = Path(current.directory) / reference
                if path.exists():
                    reference = str(path)
            elif isinstance(reference, dict) and {"id", "revision"} <= reference.keys():
                bound = available.get(reference["id"] + "@" + reference["revision"])
                if bound is not None:
                    return bound
            return components.resolve(reference, libraries or [])

        def bind(alias):
            edge = owner + ":" + alias
            if edge not in bindings:
                child = resolve(current.definition.get("dependencies", {}).get(alias, alias))
                bindings[edge] = key(child)
                visit(child)
            return found[bindings[edge]]

        for alias in _object(current.definition.get("dependencies", {}), "dependencies"):
            if (_name(alias, "dependency") == "self" or alias.startswith(("#", "$method:"))):
                raise ContractError(f"Reserved dependency alias {alias}")
            bind(alias)
        for step in _walk(current.definition.get("process", [])):
            original = step.get("slot", {}).get("contract", {}).get("original")
            if isinstance(original, str):
                bind(original)
            elif isinstance(original, dict) and original.get("op") == "call":
                bind(original["component"])
            elif isinstance(original, dict) and {"id", "revision"}.issubset(original):
                visit(resolve(original))
        _validate(current.definition, resolve=bind, unresolved=unresolved)
        declared_effect = current.definition.get("effect")
        if (declared_effect is not None
                and coverage.effect(current) > coverage.EFFECT_LEVELS[declared_effect]):
            raise ContractError(f"Component {current.id} understates its effect")
        for entry in _coverage_entries(current):
            identity, revision = entry["component"], entry.get("revision")
            if revision is None:
                child = bind(identity)
            else:
                child_key = identity + "@" + revision
                child = found.get(child_key)
                if child is None:
                    child = resolve({"id": identity, "revision": revision})
                    visit(child)

    try:
        if isinstance(component, dict):
            component = components.freeze(deepcopy(component), directory or ".")
        component = components.pin_files(component, available)
        visit(component)
        fingerprint = digest({"components": sorted(found), "bindings": bindings, "compiler": 1})
        program = Program(component, found, fingerprint, tuple(unresolved), bindings)
        for current in found.values():
            coverage_for(program, current)
            for step in _walk(current.definition.get("process", [])):
                if step.get("slot") and step.get("component"):
                    selected = program.components[program.bindings[key(current) + ":" + step["component"]]]
                    _require(step["id"], method_issues(program, current, step, selected))
        typed_ir(program)
        return program
    except (KeyError, TypeError, AttributeError) as error:
        raise ContractError(f"Malformed component or selector: {error}") from error
