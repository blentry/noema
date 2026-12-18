"""Durable execution of explicit processes with scoped reuse and questions."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import traceback
from typing import Any

from . import coverage, drivers, evidence, semantics
from .compiler import call_mapping, coverage_for, key, result_contract, select_method, validate_value
from .model import (Component, ContractError, Program, canonical, digest, map_inputs,
                    map_outputs, pointer, select, translate_contract)


DEFAULT_LIMITS = {"depth": 64, "steps": 10000, "calls": 1000, "timeout": 900}


@dataclass(frozen=True)
class _Unknown:
    path: str

    def __getitem__(self, name):
        return _Unknown(self.path + "/" + str(name).replace("~", "~0").replace("/", "~1"))


def _unknowns(value):
    if isinstance(value, _Unknown):
        return [value.path]
    if isinstance(value, dict):
        return sorted({path for child in value.values() for path in _unknowns(child)})
    if isinstance(value, (list, tuple)):
        return sorted({path for child in value for path in _unknowns(child)})
    return []


def _preview_value(value):
    if isinstance(value, _Unknown):
        return {"deferred": value.path}
    if isinstance(value, dict):
        return {name: _preview_value(child) for name, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_preview_value(child) for child in value]
    return value


def _unique(values):
    return list({canonical(value): deepcopy(value) for value in values}.values())


def _contains_any(value, identities):
    if isinstance(value, str):
        return value in identities
    if isinstance(value, dict):
        return any(key in identities or _contains_any(item, identities)
                   for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return any(_contains_any(item, identities) for item in value)
    return False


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
        for kind in ("input", "step", "environment", "output", "item"):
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
                 sources: dict | None = None, libraries=(), pin=None, preview=False,
                 frames=None, answers=None):
        self.ledger, self.program, self.run = ledger, program, run
        self.previewing = preview
        self.unresolved, self.deferred = [], []
        self._event_count = 0
        self.limits = {**DEFAULT_LIMITS, **(limits or {})}
        if any(type(value) is not int or value <= 0 for value in self.limits.values()):
            raise ContractError("Execution limits must be positive finite integers")
        self.frames = deepcopy(frames or {}) if preview else ledger.frames(run["id"])
        self.preview_answers = answers or {}
        self.sources = sources or {}
        self.counts = self.frames.get("$counts", {"steps": 0, "calls": 0})
        self.work, self.reused = [], []
        self.identities = {}
        self.libraries, self.pin = libraries, pin
        self.withdrawn = set()
        if ledger is not None and not preview:
            from .withdrawals import active

            self.withdrawn = set(active(ledger))
        self.method_origins = self.frames.get("$methods", {})
        self.method_selections = {} if preview else ledger.method_choices(program.bindings, self.method_origins)

    def _event(self, kind: str, detail: dict) -> dict:
        if self.previewing:
            self._event_count += 1
            return {"id": f"preview:{self._event_count}", "kind": kind, "detail": detail}
        return self.ledger.event(self.run["id"], kind, detail)

    def _digest(self, value):
        return digest(_preview_value(value) if self.previewing else value)

    def _defer(self, kind, path, value=None):
        row = {"kind": kind, "step": path, "depends_on": _unknowns(value)}
        if row not in self.deferred:
            self.deferred.append(row)
        return _Unknown(path)

    def _validate(self, contract, value, *, name):
        if self.previewing and _unknowns(value):
            return
        validate_value(contract, value, name=name)

    def _save(self, path: str, frame: dict) -> None:
        self.frames[path] = deepcopy(frame)
        if self.previewing:
            return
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
        if self.previewing:
            if path in self.preview_answers:
                answer = self.preview_answers[path]
                if "value" in answer:
                    validate_value(step.get("answer", {}), answer["value"], name=path)
                    return deepcopy(answer)
                self.unresolved.append({"kind": kind, "step": path, "unable": answer["unable"],
                                        "needs_revision": True})
                return {"value": _Unknown(path), "source": "preview:" + path, "conditions": []}
            if _unknowns(context):
                value = self._defer("question", path, context)
            else:
                row = {"kind": kind, "step": path,
                       "question": step.get("question", "Select a method"),
                       "purpose": step.get("purpose", "fact"), "context": _preview_value(context),
                       "contract": step.get("answer", step.get("slot", {}).get("contract", {}))}
                if "input" in context:
                    row["name"] = context["input"]
                if row not in self.unresolved:
                    self.unresolved.append(row)
                value = _Unknown(path)
            return {"value": value, "source": "preview:" + path, "conditions": []}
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
        for kind, name, _ in _selectors(expr):
            if kind == "input":
                self._input(name, inputs, frame)
        return select(expr, inputs, frame["steps"], item=item,
                      environments=frame["environments"])

    def _input(self, name, inputs, frame, *, check=True):
        """Resolve a declared input at its first actual consumer."""
        component = self.program.components[frame["component"]]
        contract = component.inputs[name]
        owner = frame["owner_path"]
        metadata = frame.setdefault("input_sources", {})
        saved = self.frames.get(owner, {})
        if name not in metadata and name in saved.get("input_sources", {}):
            metadata[name] = deepcopy(saved["input_sources"][name])
        if name not in inputs:
            if "default" in contract:
                inputs[name] = deepcopy(contract["default"])
                if "default_source" in contract:
                    expected = contract["default_source"]
                    if name in metadata and metadata[name] != expected:
                        raise ContractError(f"A different source requires a new value for {name}")
                    metadata[name] = deepcopy(expected)
                    if metadata[name].get("simulation") and not self.run["simulation"]:
                        raise ContractError(f"A simulated default cannot supply a physical run: {name}")
            else:
                self._save_inputs(inputs, frame)
                answer = self._question(owner + "/input/" + name, {
                    "question": contract.get("description", f"Supply {name}"),
                    "answer": contract, "purpose": "fact",
                }, {"component": component.id, "input": name}, kind="input")
                inputs[name] = answer["value"]
                metadata[name] = {"source": {"id": answer["source"]}, "contract": contract,
                    "conditions": _unique([*answer.get("conditions", []),
                                           "answer:" + owner + "/input/" + name])}
        source = metadata.setdefault(name, {})
        source.setdefault("contract", deepcopy(contract))
        if "source" not in source:
            source.update(source={"run": self.run["id"], "input": owner + "/" + name},
                          generated_source=True)
        self._validate(contract, inputs[name], name=owner + "/" + name)
        if not self.previewing:
            self._physical_value(contract, inputs[name])
        if check:
            facets = {**contract, **contract.get("semantics", {})}
            for field in ("sameSourceAs", "differentFromPort", "projectFrom"):
                peer = facets.get(field)
                if peer is not None and peer != name:
                    self._input(peer, inputs, frame, check=False)
            peers = {port: info["source"] for port, info in metadata.items()
                     if port in component.inputs and "source" in info}
            peers["$subjects"] = frame.setdefault("subjects", {})
            offered = {**source["contract"], "source": source["source"]}
            if self.previewing and _unknowns(inputs[name]):
                schema = offered.get("schema", {})
                if isinstance(schema, dict) and any(contract.get("schema") in schema.get(kind, [])
                                                    for kind in ("oneOf", "anyOf")):
                    offered["schema"] = contract["schema"]
            issues = semantics.validate_binding(offered,
                contract, semantics.UNSET if self.previewing and _unknowns(inputs[name]) else inputs[name],
                witnesses=component.definition.get("witnesses", []),
                bindings=peers)
            if issues:
                raise ContractError(f"Invalid connection on {owner}/{name}", issues=issues)
        self._save_inputs(inputs, frame)
        return inputs[name]

    def _save_inputs(self, inputs, frame):
        frame["inputs"] = deepcopy(inputs)
        owner = frame["owner_path"]
        current = self.frames.get(frame.get("path", owner), {})
        if (current.get("inputs") == inputs
                and current.get("input_sources") == frame.get("input_sources")
                and all(frame.get("sources", {}).get("input:" + name) == metadata.get("source")
                        for name, metadata in frame.get("input_sources", {}).items())):
            return
        if frame.get("path", owner) != owner:
            parent = deepcopy(self.frames[owner])
            parent["inputs"] = deepcopy(inputs)
            parent.setdefault("input_sources", {}).update(deepcopy(frame.get("input_sources", {})))
            parent.setdefault("sources", {}).update({"input:" + name: deepcopy(info["source"])
                for name, info in frame.get("input_sources", {}).items() if "source" in info})
            self._save(owner, parent)
        frame.setdefault("sources", {}).update({"input:" + name: deepcopy(info["source"])
            for name, info in frame.get("input_sources", {}).items() if "source" in info})
        self._save(frame.get("path", owner), frame)

    def _conditions(self, expression: Any, frame: dict) -> list:
        conditions = list(frame.get("control_conditions", []))
        for kind, name, _ in _selectors(expression):
            if kind in {"step", "environment"}:
                conditions.extend(frame["conditions"].get(name, []))
            elif kind != "item":  # The iteration's control conditions include the item source.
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
        frame.setdefault("input_sources", {}).update(deepcopy(sub.get("input_sources", {})))
        frame.setdefault("inputs", {}).update(deepcopy(sub.get("inputs", {})))
        frame.setdefault("sources", {}).update({name: deepcopy(source)
            for name, source in sub.get("sources", {}).items() if name.startswith("input:")})
        frame.setdefault("subjects", {}).update(deepcopy(sub.get("subjects", {})))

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

    def _check_withdrawn(self, value):
        if self.withdrawn and _contains_any(value, self.withdrawn):
            identity = next(item for item in self.withdrawn
                            if _contains_any(value, {item}))
            raise ContractError(f"New work depends on withdrawn identity {identity}")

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
            if self.withdrawn:
                path = started["detail"]["path"]
                owner, _, local = path.rpartition("/")
                frame = self.ledger.frames(record["run"]).get(owner, {})
                observation = next((row for row in frame.get("observations", [])
                                    if row.get("step") == local), {})
                if _contains_any({
                    "component": source["component"],
                    "inputs": source["inputs"],
                    "input_sources": frame.get("input_sources", {}),
                    "sources": frame.get("sources", {}),
                    "action": started["detail"],
                    "observation": observation,
                    "value": record["value"],
                    "environment": record.get("environment", {}),
                }, self.withdrawn):
                    self._event("cache_unavailable", {"key": cache_key,
                        "reason": "memoized result depends on a withdrawn identity"})
                    return None
            self._available_value(record["value"])
            return record
        except (KeyError, StopIteration, ValueError, OSError, TypeError) as error:
            self._event("cache_unavailable", {"key": cache_key, "reason": str(error)})
            return None

    def _run_step(self, component: Component, step: dict, values: dict, frame: dict,
                  path: str, conditions: list) -> tuple[Any, dict, str, bool]:
        driver = step["driver"]
        uses = self._resources(component, step, values, frame)
        self._check_withdrawn({"values": values, "resources": uses, "driver": driver})
        pure = (step.get("effect", "external") == "pure" and not step.get("fresh", False)
                and not uses)
        identity_key = digest([component.directory, driver])
        if identity_key not in self.identities:
            self.identities[identity_key] = drivers.identity(driver,
                directory=Path(component.directory), project_root=self.ledger.root.parent,
                read=self.ledger.get)
        self._check_withdrawn(self.identities[identity_key])
        cache_key = digest({"implementation": self.identities[identity_key], "driver": driver,
                            "simulation": self.run["simulation"],
                            "inputs": values, "conditions": conditions,
                            "source_contracts": self._dependency_sources(
                                {"object": step.get("inputs", {})}, frame)})
        cached = self._cached(cache_key, driver, values) if pure else None
        if cached:
            self._event("reused", {"path": path, "source_event": cached["event"],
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
            if kind == "item":
                result["item" + suffix] = frame["item_dependency"]
            elif kind == "input":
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
                    # A call is a fresh occurrence even when its selected output
                    # still comes from the very same checked producer.
                    metadata["source"] = coverage.bound_sources(
                        {kind: name, "pointer": suffix}, {"sources": frame["sources"]})
                result[kind + ":" + name + suffix] = metadata
        return result

    def _generated_source(self, expression, frame):
        for kind, name, _ in _selectors(expression):
            if kind == "item" and "source" in frame["item_dependency"]:
                return False
            if kind == "input" and not frame.get("input_sources", {}).get(name, {}).get("generated_source"):
                return False
            if kind in {"step", "environment"} and not frame.get("generated_sources", {}).get(name, True):
                return False
        return True

    def _pin_method(self, program, edge, step_path, answer, frame, path):
        with self.ledger.atomic():
            snapshot = self.pin(program)
            self.ledger.save_frame(self.run["id"], "$program", snapshot)
            event = self._event("method_selected", {"path": step_path, "answer": answer, "edge": edge,
                "component": program.bindings[edge], "fingerprint": program.fingerprint,
                "record": self.ledger.put(canonical(snapshot))})
            self.method_origins[edge] = {"event": event["id"], "run": self.run["id"]}
            self.ledger.save_frame(self.run["id"], "$methods", self.method_origins)
            self._save(path, frame)

    def _sequence(self, component: Component, steps: list, inputs: dict, path: str,
                  depth: int, *, initial: dict | None = None, item: Any = None) -> dict:
        frame = deepcopy(self.frames.get(path, initial or {
            "pc": 0, "steps": {}, "conditions": {}, "environments": {},
            "observations": [], "events": {}, "contracts": {},
        }))
        frame.update(lexical_steps=deepcopy(steps), path=path)
        frame.setdefault("sources", {})
        frame.setdefault("generated_sources", {})
        self._save(path, frame)
        while frame["pc"] < len(steps):
            self._check_limit(depth)
            step = steps[frame["pc"]]
            name, operation = step["id"], step["op"]
            step_path = path + "/" + name
            self._check_withdrawn({"component": component.id, "revision": component.revision})
            values = {local: self._bind(binding, inputs, frame, item=item)
                      for local, binding in step.get("inputs", {}).items()}
            if self.withdrawn:
                dependencies = self._dependency_sources({"object": step.get("inputs", {})}, frame)
                self._check_withdrawn({"values": values, "sources": dependencies})
            conditions = _unique([*step.get("conditions", []),
                                  *self._conditions({"object": step.get("inputs", {})}, frame)])
            environment, event_id, reused, source = {}, None, False, None
            contract = deepcopy(result_contract(step) or {})
            child = None
            if operation == "run":
                if self.previewing:
                    value = self._defer("action", step_path, values)
                    environment = _Unknown(step_path + "/environment")
                    event_id = self._event("action_deferred", {"path": step_path})["id"]
                else:
                    value, environment, event_id, reused = self._run_step(
                        component, step, values, frame, step_path, conditions)
            elif operation == "call":
                selected = step.get("component")
                method_edge = key(component) + ":$method:" + name
                selection = self.method_selections.get(method_edge)
                if not selected and method_edge not in self.program.bindings:
                    answer = self._question(step_path, step, values, kind="method")
                    selected = answer["value"]
                    if self.previewing and isinstance(selected, _Unknown):
                        frame["steps"][name] = selected
                        frame["conditions"][name] = conditions
                        frame["environments"][name] = {}
                        frame["contracts"][name] = {"$ports": step["slot"]["contract"].get("outputs", {})}
                        frame["sources"]["step:" + name] = {"id": "preview:" + step_path}
                        frame["pc"] += 1
                        self.counts["steps"] += 1
                        self._save(path, frame)
                        continue
                    mapping = selected.get("mapping") if isinstance(selected, dict) else None
                    reference = selected.get("component", selected) if isinstance(selected, dict) else selected
                    program = select_method(self.program, component, step, reference,
                                            mapping=mapping, libraries=self.libraries)
                    if self.previewing:
                        self.program = program
                        selection = answer
                        self.method_selections[method_edge] = answer
                    elif self.pin is None:
                        raise ContractError("Dynamic method selection requires a durable program store")
                    else:
                        self._pin_method(program, method_edge, step_path, answer, frame, path)
                        self.method_selections[method_edge] = selection = answer
                    self.program = program
                if not self.previewing and method_edge in self.program.bindings and not selection:
                    raise ContractError("A selected method requires its original answer")
                if selection:
                    conditions = _unique([*conditions, *selection.get("conditions", [])])
                target_key = self.program.bindings.get(method_edge) or self.program.bindings[key(component) + ":" + selected]
                child = self.program.components[target_key]
                mapping = call_mapping(self.program, component, step)
                child_values = map_inputs(values, mapping)
                self._check_withdrawn({"component": child.id, "revision": child.revision,
                                       "assets": child.assets})
                invocation = frame.setdefault("invocations", {}).get(name)
                if not invocation:
                    invocation = self._event("invocation_started", {
                        "path": step_path, "component": child.id, "revision": child.revision,
                        "inputs": self._digest(child_values), "parent": path,
                    })["id"]
                    frame["invocations"][name] = invocation
                    self._save(path, frame)
                child_sources = {mapping["inputs"][local]: {
                    "dependencies": self._dependency_sources(binding, frame),
                    "conditions": self._conditions(binding, frame),
                    "source": self._binding_source(binding, inputs, frame),
                    "contract": translate_contract(self._binding_contract(binding, component, frame), mapping) or
                                deepcopy(child.inputs.get(mapping["inputs"][local], {})),
                    "generated_source": self._generated_source(binding, frame),
                } for local, binding in step.get("inputs", {}).items()}
                child_outputs, child_findings, child_conditions = self._component(
                    child, child_values, step_path, depth + 1, sources=child_sources,
                    control_conditions=conditions)
                value = map_outputs(child_outputs, mapping)
                conditions = _unique([*conditions, *child_conditions])
                event_id = invocation
                frame.setdefault("children", {})[name] = child_findings
                inverse = {direction: {target: local for local, target in names.items()}
                           for direction, names in mapping.items()}
                contract = {"$ports": {local: translate_contract(child.outputs[target], inverse)
                                       for local, target in mapping["outputs"].items()}}
                source = {"event": invocation, "port": "result",
                          "ports": map_outputs(self.frames[step_path].get("output_sources", {}), mapping)}
                self._event("invocation_completed", {"path": step_path, "invocation": invocation,
                                                      "outputs": self._digest(child_outputs)})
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
                if self.previewing and _unknowns(selector):
                    value = self._defer("branch", step_path, selector)
                else:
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
                        "output_digest": self._digest(value), "conditions": conditions})["id"]
            elif operation == "repeat":
                rows, row_sources = [], []
                generated_rows = self._generated_source(step.get("items", {}), frame)
                iterable = self._bind(step["items"], inputs, frame, item=item) if "items" in step else None
                if self.previewing and _unknowns(iterable):
                    frame["steps"][name] = self._defer("iterations", step_path, iterable)
                    frame["conditions"][name] = conditions
                    frame["environments"][name] = {}
                    frame["contracts"][name] = contract
                    frame["sources"]["step:" + name] = {"id": "preview:" + step_path}
                    frame["pc"] += 1
                    self.counts["steps"] += 1
                    self._save(path, frame)
                    continue
                if iterable is not None and not isinstance(iterable, list):
                    raise ContractError("A repeated item source must be an array")
                controls = self._conditions(step.get("items", {}), frame)
                for index in range(step["max_iterations"]):
                    if iterable is not None and index >= len(iterable):
                        break
                    initial = self._branch(frame, controls=controls)
                    item_source = coverage.iteration_source(step, index, self._namespace(inputs, frame))
                    initial["sources"]["item"] = item_source
                    binding = step.get("items", {})
                    dependency = {"index": index, "inputs": self._dependency_sources(binding, frame)}
                    if not self._generated_source(binding, frame):
                        dependency["source"] = item_source
                    initial["item_dependency"] = dependency
                    sub = self._sequence(component, step.get("body", []), inputs,
                                         step_path + "/" + str(index), depth,
                                         initial=initial,
                                         item=iterable[index] if iterable is not None else index)
                    result_binding = step.get("result", {"literal": None})
                    rows.append(self._bind(result_binding, inputs, sub,
                                           item=iterable[index] if iterable is not None else index))
                    row_sources.append(self._binding_source(result_binding, inputs, sub))
                    generated_rows = generated_rows and self._generated_source(result_binding, sub)
                    controls = _unique([*controls, *self._conditions(step.get("until", {}), sub)])
                    conditions = _unique([*conditions, *controls, *self._conditions(result_binding, sub)])
                    self._children(frame, sub, name + "/" + str(index))
                    if "until" in step:
                        stop = self._bind(step["until"], inputs, sub)
                        if self.previewing and _unknowns(stop):
                            rows = self._defer("iterations", step_path, stop)
                            break
                        if stop:
                            break
                else:
                    if (iterable is not None and len(iterable) > step["max_iterations"]) or "until" in step:
                        raise Pause("limit", {"reason": "max_iterations", "step": step_path})
                value = rows
                event_id = self._event("control_completed", {"path": step_path,
                    "iterations": None if isinstance(rows, _Unknown) else len(rows),
                    "result": value, "output_digest": self._digest(value), "conditions": conditions})["id"]
                source = ({"array": row_sources} if isinstance(rows, list)
                          else {"event": event_id, "port": "result"})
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
                    "result": value, "output_digest": self._digest(value), "conditions": conditions})["id"]
            else:
                raise ContractError(f"Unsupported operation {operation}")
            if self.previewing and event_id is None:
                event_id = self._event("step_deferred", {"path": step_path})["id"]
            if contract and "$ports" not in contract:
                self._validate(contract, value, name=step_path)
            frame["steps"][name] = value
            frame.get("pending", {}).pop(name, None)
            frame["conditions"][name] = conditions
            frame["environments"][name] = environment
            frame["contracts"][name] = contract
            frame["generated_sources"][name] = (
                (step.get("effect", "external") == "pure"
                 and self._generated_source({"object": step.get("inputs", {})}, frame)) if operation == "run"
                else (child is not None and coverage.effect(child) == 0
                      and self._generated_source({"object": step.get("inputs", {})}, frame)) if operation == "call"
                else generated_rows if operation == "repeat"
                else False if operation == "ask" else self._generated_source(
                    step.get("value", {"literal": None}), frame))
            if event_id:
                frame["events"][name] = event_id
                frame["sources"]["step:" + name] = source or {"event": event_id, "port": "result"}
                frame["sources"]["environment:" + name] = {"event": event_id, "port": "environment"}
                if not self.previewing:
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
        actual = deepcopy(self.frames.get(path, {}).get("inputs", inputs))
        actual_sources = deepcopy(sources if sources is not None else self.sources)
        actual_sources.update(deepcopy(self.frames.get(path, {}).get("input_sources", {})))
        unexpected = set(actual) - component.inputs.keys()
        if unexpected and not component.definition.get("allow_extra_inputs", False):
            raise ContractError(f"Undeclared inputs on {component.id}: {sorted(unexpected)}")
        for name, value in actual.items():
            if name not in component.inputs:
                continue
            contract = component.inputs[name]
            self._validate(contract, value, name=path + "/" + name)
            metadata = actual_sources.setdefault(name, {})
            metadata.setdefault("contract", deepcopy(contract))
            if "source" not in metadata:
                metadata.update(source={"run": self.run["id"], "input": path + "/" + name},
                                generated_source=True)
        initial = {"pc": 0, "steps": {}, "conditions": {}, "environments": {},
                   "observations": [], "events": {}, "contracts": {},
                   "component": key(component), "inputs": actual, "owner_path": path,
                   "control_conditions": _unique([*component.definition.get("conditions", []),
                                                    *control_conditions]),
                   "sources": {"input:" + name: metadata["source"] for name, metadata in actual_sources.items()
                               if "source" in metadata},
                   "input_sources": actual_sources}
        frame = self._sequence(component, component.definition.get("process", []), actual, path, depth,
                               initial=initial)
        outputs, conditions = {}, []
        for name, contract in component.outputs.items():
            outputs[name] = self._bind(contract["binding"], actual, frame)
            self._validate(contract, outputs[name], name=path + "/output/" + name)
            if not self.previewing:
                self._physical_value(contract, outputs[name])
            conditions = _unique([*conditions, *self._conditions(contract["binding"], frame)])
        output_sources = {name: self._binding_source(contract["binding"], actual, frame)
                          for name, contract in component.outputs.items()}
        for name, contract in component.outputs.items():
            offered = {**contract, "source": output_sources[name]}
            issues = semantics.validate_binding(offered, contract,
                semantics.UNSET if self.previewing and _unknowns(outputs[name]) else outputs[name],
                witnesses=component.definition.get("witnesses", []), bindings=output_sources)
            if issues:
                raise ContractError(f"Invalid returned binding on {path}/{name}", issues=issues)
        for claim in component.definition.get("claims", []):
            if claim.get("required", True):
                for binding in claim.get("arguments", {}).values():
                    self._bind(binding, actual, frame)
        prepared = coverage_for(self.program, component)
        if prepared and not self.previewing:
            namespace = {**self._namespace(actual, frame), "outputs": outputs}
            namespace["sources"] = {**namespace["sources"], **{
                "output:" + name: self._binding_source(contract["binding"], actual, frame)
                for name, contract in component.outputs.items()}}
            issues = coverage.runtime(prepared, namespace, frame["observations"])
            if issues:
                raise ContractError("The joint call did not discharge its member responsibilities", issues=issues)
        own_judgments = [] if self.previewing else evidence.evaluate(component.definition.get("claims", []),
                                         frame["observations"], actual, frame["steps"])
        judgments = []
        for judgment in own_judgments:
            judgment = {**judgment, "component": component.id, "revision": component.revision,
                        "invocation": path}
            self.ledger.finding(self.run["id"], judgment)
            judgments.append(judgment)
        for children in frame.get("children", {}).values():
            judgments.extend(children)
        frame.update(inputs=deepcopy(actual), outputs=deepcopy(outputs), output_sources=output_sources,
                     judgments=deepcopy(judgments), completed=True)
        self._save(path, frame)
        return outputs, judgments, conditions

    def preview(self, inputs: dict) -> dict:
        """Traverse the actual control semantics with scientific results left unknown."""
        try:
            self._component(self.program.root, inputs, "root", 0)
        except Pause as pause:
            self.deferred.append({"kind": pause.status, **_preview_value(pause.detail)})
        return {"status": "preview", "component": self.program.root.id,
                "revision": self.program.root.revision, "inputs": inputs,
                "unresolved": self.unresolved, "deferred": self.deferred,
                "calls": self.program.bindings, "executed": False}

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
