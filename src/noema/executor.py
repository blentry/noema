"""Durable execution of explicit processes with scoped reuse and questions."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import traceback
from typing import Any

from . import coverage, drivers, evidence, semantics
from .compiler import coverage_for, key, result_contract, select_method, validate_value
from .model import Component, ContractError, Program, canonical, digest, pointer, select


DEFAULT_LIMITS = {"depth": 64, "steps": 10000, "calls": 1000, "timeout": 900}


def _unique(values):
    return list({canonical(value): deepcopy(value) for value in values}.values())


def _selectors(expression):
    if isinstance(expression, list):
        for item in expression:
            yield from _selectors(item)
    elif isinstance(expression, dict) and "literal" not in expression:
        if "object" in expression:
            for value in expression["object"].values():
                yield from _selectors(value)
            return
        if "array" in expression:
            for value in expression["array"]:
                yield from _selectors(value)
            return
        for kind in ("input", "step", "environment", "output"):
            if kind in expression:
                yield kind, expression[kind], expression.get("pointer", "")
                return
        for value in expression.values():
            yield from _selectors(value)


class Pause(Exception):
    def __init__(self, status: str, detail: dict):
        self.status, self.detail = status, detail


class Execution:
    def __init__(self, ledger, program: Program, run: dict, *, limits: dict | None = None,
                 sources: dict | None = None, libraries=(), pin=None):
        self.ledger, self.program, self.run = ledger, program, run
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        if any(type(value) is not int or value <= 0 for value in self.limits.values()):
            raise ContractError("Execution limits must be positive finite integers")
        self.frames = ledger.frames(run["id"])
        self.sources = sources or {}
        self.counts = self.frames.get("$counts", {"steps": 0, "calls": 0})
        self.work, self.reused = [], []
        self.identities = {}
        self.libraries, self.pin = libraries, pin
        self.method_origins = self.frames.get("$methods", {})
        self.method_selections = ledger.method_choices(program.bindings, self.method_origins)

    def _event(self, kind: str, detail: dict) -> dict:
        return self.ledger.event(self.run["id"], kind, detail)

    def _save(self, path: str, frame: dict) -> None:
        self.frames[path] = deepcopy(frame)
        with self.ledger.atomic():
            self.ledger.save_frame(self.run["id"], path, frame)
            self.ledger.save_frame(self.run["id"], "$counts", self.counts)

    def _check_limit(self, depth: int) -> None:
        reason = next((name for name in ("steps",)
                       if self.counts[name] >= self.limits[name]), None)
        if depth > self.limits["depth"]:
            reason = "depth"
        if reason:
            raise Pause("limit", {"reason": reason, "counts": self.counts, "limits": self.limits})

    def _question(self, path: str, step: dict, context: dict, *, kind: str = "answer") -> Any:
        question = self.ledger.question(self.run["id"], path, {
            "step": path, "kind": kind, "question": step.get("question", "Select a method"),
            "purpose": step.get("purpose", "fact"), "context": context,
            "contract": step.get("answer", step.get("slot", {}).get("contract", {})),
            "basis": step.get("basis", "State the source and applicability of the answer"),
        })
        answer = question.get("answer")
        if answer is None:
            raise Pause("waiting", {"question": question})
        if "unable" in answer:
            raise Pause("waiting", {"question": question, "unable": answer["unable"],
                                    "needs_revision": True})
        validate_value(step.get("answer", {}), answer["value"], name=path)
        return answer

    def _bind(self, expr: Any, inputs: dict, frame: dict, *, item: Any = None) -> Any:
        return select(expr, inputs, frame["steps"], item=item,
                      environments=frame["environments"])

    def _conditions(self, expression: Any, frame: dict) -> list:
        conditions = list(frame.get("control_conditions", []))
        for kind, name, _ in _selectors(expression):
            if kind in {"step", "environment"}:
                conditions.extend(frame["conditions"].get(name, []))
            else:
                conditions.extend(frame.get("input_sources", self.sources).get(name, {}).get("conditions", []))
        return _unique(conditions)

    def _namespace(self, inputs, frame):
        return {"inputs": inputs, "steps": frame["steps"],
                "environments": frame["environments"], "sources": frame.get("sources", {}),
                "invocation": frame.get("owner_path")}

    def _binding_source(self, expression, inputs, frame):
        return coverage.bound_sources(expression, self._namespace(inputs, frame))

    def _binding_contract(self, expression, component, frame):
        if not isinstance(expression, dict):
            return {}
        suffix = expression.get("pointer", "")
        if "input" in expression:
            contract = component.inputs.get(expression["input"], {})
        elif "step" in expression:
            contract = frame.get("contracts", {}).get(expression["step"], {})
            if "$ports" in contract:
                if not suffix:
                    return {}
                local, _, rest = suffix[1:].partition("/")
                contract = contract["$ports"].get(local.replace("~1", "/").replace("~0", "~"), {})
                suffix = "/" + rest if rest else ""
        else:
            contract = {}
        if suffix:
            contract = semantics.fields(contract).get(suffix, {})
        if not contract:
            contract = next((port for port in component.outputs.values()
                             if port.get("binding") == expression), {})
        return deepcopy(contract)

    def _branch(self, frame, *, controls=()):
        return {**deepcopy(frame), "pc": 0, "observations": [], "children": {},
                "invocations": {}, "pending": {},
                "control_conditions": _unique([*frame.get("control_conditions", []), *controls])}

    def _children(self, frame, sub, prefix):
        for name, findings in sub.get("children", {}).items():
            frame.setdefault("children", {})[prefix + "/" + name] = findings

    def _resources(self, component, step, values, frame):
        uses = []
        for name, expression in step.get("inputs", {}).items():
            contract = self._binding_contract(expression, component, frame)
            uses.extend(semantics.resource_uses(contract, values[name]))
        grouped = {}
        for use in uses:
            identity = use["object_id"]
            if identity in grouped and grouped[identity] != use:
                raise ContractError("One action assigns incompatible roles to the same physical object")
            grouped[identity] = use
        return list(grouped.values())

    def _physical_value(self, contract, value):
        for use in semantics.resource_uses(contract, value):
            current = self.ledger.resource_state(use["object_id"], simulation=self.run["simulation"])
            if current and (current["consumed"] or current["state"] != use["state"]):
                raise ContractError("The selected physical object state has ended", issues=[{
                    "object_id": use["object_id"], "requested_state": use["state"], "current": current}])

    def _release_resources(self, component, step, value, event, uses):
        returned = []
        if step.get("output_contract"):
            returned.extend(semantics.resource_uses(step["output_contract"], value))
        for contract in step.get("outputs", {}).values():
            expression = contract.get("binding", {})
            returned.extend(semantics.resource_uses(contract, pointer(value, expression.get("pointer", ""))))
        for use in uses:
            successors = {record["state"] for record in returned if record["object_id"] == use["object_id"]}
            if len(successors) > 1:
                raise ContractError("An action returns incompatible successor states for one object")
            successor = next(iter(successors), None)
            if successor == use["state"] and use["mode"] != "read":
                successor = None
            self.ledger.release(self.run["id"], event, use["object_id"], successor_state=successor)

    def _available_value(self, value):
        if isinstance(value, dict):
            if set(value) == {"artifact"}:
                self.ledger.get(value["artifact"])
            else:
                for child in value.values():
                    self._available_value(child)
        elif isinstance(value, list):
            for child in value:
                self._available_value(child)

    def _cached(self, cache_key, driver, values):
        try:
            record = self.ledger.cache_get(cache_key)
            if record is None:
                return None
            source = self.ledger.run(record["run"])
            if source["status"] != "completed" and source["id"] != self.run["id"]:
                return None
            events = self.ledger.events(record["run"])
            started = next(event for event in events if event["id"] == record["event"])
            completed = next(event for event in events if event["kind"] == "action_completed"
                             and event["detail"].get("event") == record["event"])
            valid = (started["kind"] == "action_started"
                     and started["detail"]["driver"] == driver
                     and started["detail"]["input_digest"] == digest(values)
                     and completed["detail"]["output_digest"] == digest(record["value"])
                     and completed["detail"]["environment"] == record.get("environment", {})
                     and source["simulation"] == self.run["simulation"])
            if not valid:
                raise ContractError("A memoized value differs from its recorded action")
            self._available_value(record["value"])
            return record
        except (KeyError, StopIteration, ValueError, OSError, TypeError) as error:
            self._event("cache_unavailable", {"key": cache_key, "reason": str(error)})
            return None

    def _run_step(self, component: Component, step: dict, values: dict, frame: dict,
                  path: str, conditions: list) -> tuple[Any, dict, str, bool]:
        driver = step["driver"]
        uses = self._resources(component, step, values, frame)
        pure = (step.get("effect", "external") == "pure" and not step.get("fresh", False)
                and not uses)
        identity_key = digest([component.directory, driver])
        if identity_key not in self.identities:
            self.identities[identity_key] = drivers.identity(driver,
                directory=Path(component.directory), project_root=self.ledger.root.parent,
                read=self.ledger.get)
        cache_key = digest({"implementation": self.identities[identity_key], "driver":driver,
                            "simulation": self.run["simulation"],
                            "inputs": values, "conditions": conditions,
                            "source_contracts": self._dependency_sources({"object": step.get("inputs", {})}, frame)})
        cached = self._cached(cache_key, driver, values) if pure else None
        if cached:
            event = self._event("reused", {"path": path, "source_event": cached["event"],
                                           "source_run": cached["run"], "key": cache_key})
            self.reused.append({"step": path, "event": cached["event"], "run": cached["run"]})
            return cached["value"], cached.get("environment", {}), cached["event"], True
        pending = frame.get("pending", {}).get(step["id"])
        if pending and not pure:
            completed = next((row for row in self.ledger.events(self.run["id"])
                              if row["kind"] == "action_completed" and row["detail"].get("event") == pending), None)
            if completed:
                result = completed["detail"]
                return result["value"], result.get("environment", {}), pending, False
            answer = self._question(path + "/observation", {
                "question": "The action started without a recorded result. Supply its observed outcome.",
                "purpose": "evidence", "answer": result_contract(step) or
                    self._binding_contract({"step": step["id"]}, component, frame),
            }, {"action": pending, "inputs": values}, kind="action_outcome")
            conditions[:] = _unique([*conditions, *answer.get("conditions", []),
                                      "answer:" + path + "/observation"])
            event = self._event("action_observed", {"path": path, "action": pending,
                                                      "answer": answer})
            self._release_resources(component, step, answer["value"], pending, uses)
            return answer["value"], {}, event["id"], False
        if self.counts["calls"] >= self.limits["calls"]:
            raise Pause("limit", {"reason": "calls", "counts": self.counts, "limits": self.limits})
        with self.ledger.atomic():
            event = self._event("action_started", {"path": path, "driver": driver,
                "input_digest": digest(values), "effect": step.get("effect", "external")})
            for use in uses:
                self.ledger.reserve(self.run["id"], event["id"], **use)
            self.counts["calls"] += 1
            frame.setdefault("pending", {})[step["id"]] = event["id"]
            self._save(path.rsplit("/", 1)[0], frame)
        result = drivers.execute(driver, values, directory=Path(component.directory),
                                 project_root=self.ledger.root.parent,
                                 read=self.ledger.get, write=self.ledger.put,
                                 timeout=self.limits["timeout"])
        result["value"] = self._persist(result["value"])
        recorded = {"path": path, "event": event["id"], "output_digest": digest(result["value"]),
                    "value": result["value"],
                    "environment": result.get("environment", {})}
        for name, ref in result.get("artifacts", {}).items():
            self.ledger.record_artifact(self.run["id"], "output", path + "/" + name, ref)
        for name in ("stdout", "stderr"):
            if result.get(name):
                ref = self.ledger.put(result[name].encode(), "text/plain")
                self.ledger.record_artifact(self.run["id"], "log", path + "/" + name, ref)
        with self.ledger.atomic():
            self._event("action_completed", recorded)
            self._release_resources(component, step, result["value"], event["id"], uses)
            if pure:
                self.ledger.cache_put(cache_key, {"value": result["value"], "event": event["id"],
                                                "environment": result.get("environment", {}),
                                                "run": self.run["id"]})
        self.work.append({"step": path, "event": event["id"]})
        return result["value"], result.get("environment", {}), event["id"], False

    def _persist(self, value):
        if isinstance(value, bytes):
            return {"artifact": self.ledger.put(value)}
        if isinstance(value, dict):
            return {name: self._persist(item) for name, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._persist(item) for item in value]
        return value

    def _dependency_sources(self, expression: Any, frame: dict) -> dict:
        result = {}
        for kind, name, suffix in _selectors(expression):
            if kind == "input":
                metadata = deepcopy(frame.get("input_sources", self.sources).get(name, {}))
                contract = metadata.get("contract", {})
                facets = {**contract, **contract.get("semantics", {})}
                sensitive = any(field in facets for field in ("sameSourceAs", "differentFromPort", "projectFrom"))
                if metadata.pop("generated_source", False) and not sensitive:
                    metadata.pop("source", None)
                result[kind + ":" + name + suffix] = metadata
            else:
                contract = frame.get("contracts", {}).get(name, {})
                metadata = {"conditions": frame["conditions"].get(name, []), "contract": contract}
                facets = contract.get("semantics", {})
                if (not frame.get("generated_sources", {}).get(name, True)
                        or any(field in facets for field in ("sameSourceAs", "differentFromPort", "projectFrom",
                                                            "subjectVariable", "resource"))):
                    metadata["source"] = frame.get("sources", {}).get("step:" + name)
                result[kind + ":" + name + suffix] = metadata
        return result

    def _generated_source(self, expression, frame):
        for kind, name, _ in _selectors(expression):
            if kind == "input" and not frame.get("input_sources", {}).get(name, {}).get("generated_source"):
                return False
            if kind in {"step", "environment"} and not frame.get("generated_sources", {}).get(name, True):
                return False
        return True

    def _sequence(self, component: Component, steps: list, inputs: dict, path: str,
                  depth: int, *, initial: dict | None = None, item: Any = None) -> dict:
        frame = deepcopy(self.frames.get(path, initial or {
            "pc": 0, "steps": {}, "conditions": {}, "environments": {},
            "observations": [], "events": {}, "contracts": {},
        }))
        frame.update(lexical_steps=deepcopy(steps))
        frame.setdefault("sources", {})
        frame.setdefault("generated_sources", {})
        self._save(path, frame)
        while frame["pc"] < len(steps):
            self._check_limit(depth)
            step = steps[frame["pc"]]
            name, operation = step["id"], step["op"]
            step_path = path + "/" + name
            values = {local: self._bind(binding, inputs, frame, item=item)
                      for local, binding in step.get("inputs", {}).items()}
            conditions = _unique([*step.get("conditions", []),
                                  *self._conditions({"object": step.get("inputs", {})}, frame)])
            environment, event_id, reused, source = {}, None, False, None
            contract = deepcopy(result_contract(step) or {})
            if operation == "run":
                value, environment, event_id, reused = self._run_step(
                    component, step, values, frame, step_path, conditions)
            elif operation == "call":
                selected = step.get("component")
                method_edge = key(component) + ":$method:" + name
                selection = self.method_selections.get(method_edge)
                if not selected and method_edge not in self.program.bindings:
                    answer = self._question(step_path, step, values, kind="method")
                    selected = answer["value"]
                    mapping = selected.get("mapping") if isinstance(selected, dict) else None
                    reference = selected.get("component", selected) if isinstance(selected, dict) else selected
                    program = select_method(self.program, component, step, reference,
                                            mapping=mapping, libraries=self.libraries)
                    if self.pin is None:
                        raise ContractError("Dynamic method selection requires a durable program store")
                    with self.ledger.atomic():
                        snapshot = self.pin(program)
                        self.ledger.save_frame(self.run["id"], "$program", snapshot)
                        event = self._event("method_selected", {"path": step_path, "answer": answer, "edge": method_edge,
                            "component": program.bindings[method_edge], "fingerprint": program.fingerprint,
                            "record": self.ledger.put(canonical(snapshot))})
                        self.method_origins[method_edge] = {"event": event["id"], "run": self.run["id"]}
                        self.ledger.save_frame(self.run["id"], "$methods", self.method_origins)
                        self.method_selections[method_edge] = selection = answer
                        self._save(path, frame)
                    self.program = program
                if method_edge in self.program.bindings and not selection:
                    raise ContractError("A selected method requires its original answer")
                if selection:
                    conditions = _unique([*conditions, *selection.get("conditions", [])])
                target_key = self.program.bindings.get(method_edge) or self.program.bindings[key(component) + ":" + selected]
                child = self.program.components[target_key]
                invocation = frame.setdefault("invocations", {}).get(name)
                if not invocation:
                    invocation = self._event("invocation_started", {
                        "path": step_path, "component": child.id, "revision": child.revision,
                        "inputs": digest(values), "parent": path,
                    })["id"]
                    frame["invocations"][name] = invocation
                    self._save(path, frame)
                child_sources = {local: {
                    "dependencies": self._dependency_sources(binding, frame),
                    "conditions": self._conditions(binding, frame),
                    "source": self._binding_source(binding, inputs, frame),
                    "contract": self._binding_contract(binding, component, frame) or
                                deepcopy(child.inputs.get(local, {})),
                    "generated_source": self._generated_source(binding, frame),
                } for local, binding in step.get("inputs", {}).items()}
                value, child_findings, child_conditions = self._component(
                    child, values, step_path, depth + 1, sources=child_sources,
                    control_conditions=conditions)
                conditions = _unique([*conditions, *child_conditions])
                event_id = invocation
                frame.setdefault("children", {})[name] = child_findings
                contract = {"$ports": child.outputs}
                source = {"event": invocation, "port": "result",
                          "ports": self.frames[step_path].get("output_sources", {})}
                self._event("invocation_completed", {"path": step_path, "invocation": invocation,
                                                      "outputs": digest(value)})
            elif operation == "ask":
                answer = self._question(step_path, step, values)
                value = answer["value"]
                conditions = _unique([*conditions, *answer.get("conditions", [])])
                if step.get("purpose", "fact") in {"fact", "evidence"}:
                    conditions = _unique([*conditions, "answer:" + step_path])
                if step.get("purpose") == "assumption":
                    conditions = _unique([*conditions, "assumption:" + step_path])
                event_id = self._event("answer_used", {"path": step_path, "answer": answer})["id"]
                contract = deepcopy(step.get("answer", {}))
            elif operation == "switch":
                selector = self._bind(step["value"], inputs, frame, item=item)
                label = str(selector).lower() if isinstance(selector, bool) else str(selector)
                body = step["cases"].get(label, step.get("default"))
                if body is None:
                    raise Pause("waiting", {"reason": "uncovered_branch", "step": step_path,
                                            "value": selector, "needs_revision": True})
                sub = self._sequence(component, body, inputs, step_path + "/" + label, depth,
                                     initial=self._branch(frame, controls=self._conditions(step["value"], frame)), item=item)
                result_binding = step.get("results", {}).get(label, step.get("result", {"literal": label}))
                value = self._bind(result_binding, inputs, sub, item=item)
                conditions = _unique([*conditions, *self._conditions(step["value"], frame),
                                      *self._conditions(result_binding, sub)])
                source = self._binding_source(result_binding, inputs, sub)
                self._children(frame, sub, name + "/" + label)
                event_id = self._event("control_completed", {"path": step_path, "branch": label,
                    "result": value, "binding": result_binding, "source": source,
                    "output_digest": digest(value), "conditions": conditions})["id"]
            elif operation == "repeat":
                rows = []
                iterable = self._bind(step["items"], inputs, frame, item=item) if "items" in step else None
                if iterable is not None and not isinstance(iterable, list):
                    raise ContractError("A repeated item source must be an array")
                controls = self._conditions(step.get("items", {}), frame)
                for index in range(step["max_iterations"]):
                    if iterable is not None and index >= len(iterable):
                        break
                    initial = self._branch(frame, controls=controls)
                    if iterable is not None:
                        expression = {**step["items"], "pointer": step["items"].get("pointer", "") + "/" + str(index)}
                        initial["sources"]["item"] = self._binding_source(expression, inputs, frame)
                    else:
                        initial["sources"]["item"] = {"literal": digest(index)}
                    sub = self._sequence(component, step.get("body", []), inputs,
                                         step_path + "/" + str(index), depth,
                                         initial=initial,
                                         item=iterable[index] if iterable is not None else index)
                    rows.append(self._bind(step.get("result", {"literal": None}), inputs, sub,
                                           item=iterable[index] if iterable is not None else index))
                    result_binding = step.get("result", {"literal": None})
                    controls = _unique([*controls, *self._conditions(step.get("until", {}), sub)])
                    conditions = _unique([*conditions, *controls, *self._conditions(result_binding, sub)])
                    self._children(frame, sub, name + "/" + str(index))
                    if "until" in step and self._bind(step["until"], inputs, sub):
                        break
                else:
                    if (iterable is not None and len(iterable) > step["max_iterations"]) or "until" in step:
                        raise Pause("limit", {"reason": "max_iterations", "step": step_path})
                value = rows
                event_id = self._event("control_completed", {"path": step_path, "iterations": len(rows),
                    "result": value, "output_digest": digest(value), "conditions": conditions})["id"]
                source = {"event": event_id, "port": "result"}
            elif operation == "parallel":
                value, pending = {}, []
                for branch, body in step["branches"].items():
                    try:
                        sub = self._sequence(component, body, inputs, step_path + "/" + branch,
                                             depth, initial=self._branch(frame), item=item)
                    except Pause as pause:
                        pending.append(pause)
                        continue
                    value[branch] = self._bind(step.get("results", {}).get(branch, {"literal": None}),
                                               inputs, sub, item=item)
                    conditions = _unique([*conditions, *self._conditions(
                        step.get("results", {}).get(branch, {"literal": None}), sub)])
                    self._children(frame, sub, name + "/" + branch)
                if pending:
                    raise Pause(pending[0].status, {"branches": [p.detail for p in pending]})
                event_id = self._event("control_completed", {"path": step_path, "branches": list(value),
                    "result": value, "output_digest": digest(value), "conditions": conditions})["id"]
            else:
                raise ContractError(f"Unsupported operation {operation}")
            if contract and "$ports" not in contract:
                validate_value(contract, value, name=step_path)
            frame["steps"][name] = value
            frame.get("pending", {}).pop(name, None)
            frame["conditions"][name] = conditions
            frame["environments"][name] = environment
            frame["contracts"][name] = contract
            frame["generated_sources"][name] = (
                (step.get("effect", "external") == "pure"
                 and self._generated_source({"object": step.get("inputs", {})}, frame)) if operation == "run"
                else (coverage.effect(child) == 0
                      and self._generated_source({"object": step.get("inputs", {})}, frame)) if operation == "call"
                else False if operation == "ask" else self._generated_source(
                    step.get("value", {"literal": None}), frame))
            if event_id:
                frame["events"][name] = event_id
                frame["sources"]["step:" + name] = source or {"event": event_id, "port": "result"}
                frame["sources"]["environment:" + name] = {"event": event_id, "port": "environment"}
                frame["observations"].append({"step": name, "event": event_id, "result": value,
                    "conditions": conditions, "origins": [event_id],
                    "independent": step.get("independent", False), "reused": reused,
                    "values": values, "bindings": {local: self._binding_source(binding, inputs, frame)
                                                   for local, binding in step.get("inputs", {}).items()},
                    "program": coverage.checker_identity(component, step) if operation == "run" else None,
                    "invocation": frame.get("owner_path")})
            frame["pc"] += 1
            self.counts["steps"] += 1
            self._save(path, frame)
        return frame

    def _component(self, component: Component, inputs: dict, path: str, depth: int,
                   *, sources: dict | None = None, control_conditions=()) -> tuple:
        self._check_limit(depth)
        actual = dict(inputs)
        actual_sources = deepcopy(sources if sources is not None else self.sources)
        for name, contract in component.inputs.items():
            if name not in actual:
                if "default" in contract:
                    actual[name] = deepcopy(contract["default"])
                    if "default_source" in contract:
                        if name in actual_sources and actual_sources[name] != contract["default_source"]:
                            raise ContractError(f"A different source requires a new value for {name}")
                        actual_sources[name] = deepcopy(contract["default_source"])
                        if actual_sources[name].get("simulation") and not self.run["simulation"]:
                            raise ContractError(f"A simulated default cannot supply a physical run: {name}")
                else:
                    answer = self._question(path + "/input/" + name, {
                        "question": f"Supply {name}", "answer": contract, "purpose": "fact",
                    }, {}, kind="input")
                    actual[name] = answer["value"]
                    actual_sources[name] = {"source": {"id": answer["source"]},
                        "contract": contract,
                        "conditions": _unique([*answer.get("conditions", []), "answer:" + path + "/input/" + name])}
            validate_value(contract, actual[name], name=path + "/" + name)
            self._physical_value(contract, actual[name])
            metadata = actual_sources.setdefault(name, {})
            metadata.setdefault("contract", deepcopy(contract))
            if "source" not in metadata:
                metadata.update(source={"run": self.run["id"], "input": path + "/" + name},
                                generated_source=True)
        peers = {name: metadata["source"] for name, metadata in actual_sources.items()
                 if name in component.inputs}
        for name, contract in component.inputs.items():
            offered = {**actual_sources[name]["contract"], "source": peers[name]}
            issues = semantics.validate_binding(offered, contract, actual[name],
                witnesses=component.definition.get("witnesses", []), bindings=peers)
            if issues:
                raise ContractError(f"Invalid connection on {path}/{name}", issues=issues)
        unexpected = set(actual) - component.inputs.keys()
        if unexpected and not component.definition.get("allow_extra_inputs", False):
            raise ContractError(f"Undeclared inputs on {component.id}: {sorted(unexpected)}")
        initial = {"pc": 0, "steps": {}, "conditions": {}, "environments": {},
                   "observations": [], "events": {}, "contracts": {},
                   "component": key(component), "inputs": actual, "owner_path": path,
                   "control_conditions": _unique([*component.definition.get("conditions", []),
                                                    *control_conditions]),
                   "sources": {"input:" + name: metadata["source"] for name, metadata in actual_sources.items()},
                   "input_sources": actual_sources}
        frame = self._sequence(component, component.definition.get("process", []), actual, path, depth,
                               initial=initial)
        outputs, conditions = {}, []
        for name, contract in component.outputs.items():
            outputs[name] = self._bind(contract["binding"], actual, frame)
            validate_value(contract, outputs[name], name=path + "/output/" + name)
            self._physical_value(contract, outputs[name])
            conditions = _unique([*conditions, *self._conditions(contract["binding"], frame)])
        output_sources = {name: self._binding_source(contract["binding"], actual, frame)
                          for name, contract in component.outputs.items()}
        for name, contract in component.outputs.items():
            offered = {**contract, "source": output_sources[name]}
            issues = semantics.validate_binding(offered, contract, outputs[name],
                witnesses=component.definition.get("witnesses", []), bindings=output_sources)
            if issues:
                raise ContractError(f"Invalid returned binding on {path}/{name}", issues=issues)
        prepared = coverage_for(self.program, component)
        if prepared:
            namespace = {**self._namespace(actual, frame), "outputs": outputs}
            namespace["sources"] = {**namespace["sources"], **{
                "output:" + name: self._binding_source(contract["binding"], actual, frame)
                for name, contract in component.outputs.items()}}
            issues = coverage.runtime(prepared, namespace, frame["observations"])
            if issues:
                raise ContractError("The joint call did not discharge its member responsibilities", issues=issues)
        own_judgments = evidence.evaluate(component.definition.get("claims", []),
                                         frame["observations"], actual, frame["steps"])
        judgments = []
        for judgment in own_judgments:
            judgment = {**judgment, "component": component.id, "revision": component.revision,
                        "invocation": path}
            self.ledger.finding(self.run["id"], judgment)
            judgments.append(judgment)
        for children in frame.get("children", {}).values():
            judgments.extend(children)
        frame.update(outputs=deepcopy(outputs), output_sources=output_sources,
                     judgments=deepcopy(judgments), completed=True)
        self._save(path, frame)
        return outputs, judgments, conditions

    def drive(self, inputs: dict) -> dict:
        self.ledger.update_run(self.run["id"], "running")
        try:
            outputs, judgments, conditions = self._component(self.program.root, inputs, "root", 0)
            acceptance = evidence.acceptance(judgments)
            result = {"run": self.run["id"], "status": "completed", "outputs": outputs,
                      "judgments": judgments, "conditions": conditions, "acceptance": acceptance,
                      "work": self.work, "reused": self.reused, "counts": self.counts}
            self.ledger.update_run(self.run["id"], "completed", result)
        except Pause as pause:
            result = {"run": self.run["id"], "status": pause.status, "outputs": {},
                      "judgments": self.ledger.findings(self.run["id"]), "pending": pause.detail,
                      "questions": self.ledger.questions(self.run["id"])}
            self.ledger.update_run(self.run["id"], pause.status, result)
        except Exception as error:
            details = {"type": type(error).__name__, "message": str(error)}
            if isinstance(error, ContractError):
                details["issues"] = error.issues
            for name in ("stdout", "stderr", "diagnostics"):
                value = getattr(error, name, None)
                if value:
                    details[name] = self._persist(value)
            details["traceback"] = self.ledger.put(traceback.format_exc().encode(), "text/plain")
            self.ledger.record_artifact(self.run["id"], "log", "execution/traceback", details["traceback"])
            self._event("execution_failed", details)
            result = {"run": self.run["id"], "status": "failed", "error": {
                **details}}
            self.ledger.update_run(self.run["id"], "failed", result)
        return {**result, "work": self.work, "reused": self.reused, "counts": self.counts}
