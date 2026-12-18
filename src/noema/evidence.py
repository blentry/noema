"""Claim judgments from explicit observations and named argument values."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from .model import (Component, Program, digest, material_items, references, select,
                    map_inputs, map_outputs)


_VERDICTS = {"pass", "fail", "unknown", "conditional", "conflict"}
RULES_VERSION = "noema.evidence/1"


def _unique(values):
    result, seen = [], set()
    for value in values:
        key = digest(value)
        if key not in seen:
            seen.add(key)
            result.append(deepcopy(value))
    return result


def _observation(observation):
    proof = deepcopy(observation)
    result = proof.get("result")
    if result is True:
        verdict, report = "pass", {}
    elif result is False:
        verdict, report = "fail", {}
    elif result is None:
        verdict, report = "unknown", {}
    elif isinstance(result, dict):
        report = result
        verdict = report.get("verdict", "unknown")
    elif isinstance(result, str):
        verdict, report = result, {}
    else:
        verdict, report = "unknown", {}
    if not isinstance(verdict, str) or verdict not in _VERDICTS:
        proof["reason"] = "skipped" if verdict in ("skip", "skipped") else "invalid_result"
        verdict = "unknown"
    conditions = _unique([*proof.get("conditions", []), *report.get("conditions", [])])
    if conditions and verdict in {"pass", "fail"}:
        proof["conclusion"] = verdict
        verdict = "conditional"
    elif verdict == "conditional":
        conclusion = report.get("conclusion")
        proof["conclusion"] = conclusion if conclusion in ("pass", "fail") else None
    proof.update(
        verdict=verdict,
        conditions=conditions,
        origins=deepcopy(proof.get("origins", [])),
        independent=proof.get("independent") is True,
    )
    if proof.get("status") in {"skipped", "missing", "failed", "interrupted", "incomplete"}:
        proof.update(verdict="unknown", reason=proof["status"])
    if "result" not in observation:
        proof["reason"] = "missing_result"
    return proof


def _conditions(proofs):
    return _unique(
        [
            {
                "condition": condition,
                "step": proof.get("step"),
                "event": proof.get("event"),
                "origins": proof.get("origins", []),
                **({"binding": proof["binding"]} if "binding" in proof else {}),
            }
            for proof in proofs
            for condition in proof.get("conditions", [])
        ]
    )


def _combine(proofs):
    if any(proof["verdict"] == "conflict" for proof in proofs):
        return "conflict", None
    conclusions = {proof.get("conclusion", proof["verdict"]) for proof in proofs}
    if {"pass", "fail"} <= conclusions:
        return "conflict", None
    if any(proof["verdict"] == "fail" for proof in proofs):
        return "fail", None
    if not proofs or any(proof["verdict"] == "unknown" for proof in proofs):
        return "unknown", None
    if any(proof["verdict"] == "conditional" for proof in proofs):
        conclusion = next(iter(conclusions)) if len(conclusions) == 1 else None
        return "conditional", conclusion
    return "pass", None


def _proofs_by_event(proofs):
    grouped, anonymous = {}, []
    for proof in proofs:
        event = proof.get("event")
        if event is None:
            anonymous.append(proof)
        else:
            grouped.setdefault(event, []).append(proof)
    result = list(anonymous)
    for event, aliases in grouped.items():
        signatures = {
            digest(
                {
                    key: item.get(key)
                    for key in ("result", "verdict", "conclusion", "conditions", "origins")
                }
            )
            for item in aliases
        }
        if len(signatures) == 1:
            result.append(aliases[0])
        else:
            result.append(
                {
                    "event": event,
                    "verdict": "conflict",
                    "conditions": [],
                    "origins": sorted(
                        {origin for item in aliases for origin in item.get("origins", [])}
                    ),
                    "reason": "conflicting_event_aliases",
                }
            )
    return result


def evaluate(
    claims: list[dict],
    observations: list[dict],
    inputs: dict,
    steps: dict,
    *,
    rules_version: str = RULES_VERSION,
) -> list[dict]:
    """Resolve each claim and preserve proof provenance, uncertainty and conflict.

    A proposition identifies its relation, scope, selected named values, semantics
    and assumptions. Check programs and execution identities remain in evidence.
    Every listed check is required. Premises must meet their own expectations.
    """
    return _evaluate(claims, observations, inputs, steps, rules_version=rules_version)


def _evaluate(claims, observations, inputs, steps, *, review=None, rules_version=RULES_VERSION):
    by_id, by_step, complete, visiting = {}, {}, {}, []
    for claim in claims:
        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or not claim_id or claim_id in by_id:
            raise ValueError("Claims must have distinct nonempty string IDs")
        if claim.get("expected", "pass") not in {"pass", "fail", "any"}:
            raise ValueError(f"Invalid expectation for claim {claim_id}")
        by_id[claim_id] = claim
    for observation in observations:
        by_step.setdefault(observation.get("step"), []).append(_observation(observation))

    forced_conflicts = {}

    def judge(claim_id):
        if claim_id in complete:
            return complete[claim_id]
        claim = by_id[claim_id]
        judgment = {
            "id": claim_id,
            "relation": claim.get("relation"),
            "scope": claim.get("scope"),
            "arguments": {},
            "proposition": None,
            "expected": claim.get("expected", "pass"),
            "required": claim.get("required", True),
            "verdict": "unknown",
            "evidence": [],
            "conditions": [],
            "premises": [],
            "limits": [],
            "rules_version": rules_version,
        }
        if claim_id in visiting:
            judgment["limits"].append(
                {"reason": "cycle", "claims": visiting[visiting.index(claim_id) :] + [claim_id]}
            )
            return judgment
        visiting.append(claim_id)
        try:
            for name, binding in claim.get("arguments", {}).items():
                try:
                    judgment["arguments"][name] = select(binding, inputs, steps)
                except (KeyError, IndexError, TypeError, ValueError) as error:
                    judgment["limits"].append(
                        {
                            "reason": "missing_argument",
                            "argument": name,
                            "binding": deepcopy(binding),
                            "detail": str(error),
                        }
                    )
            if not judgment["limits"]:
                judgment["proposition"] = digest(
                    {
                        "relation": judgment["relation"],
                        "scope": judgment["scope"],
                        "arguments": judgment["arguments"],
                        "semantics": claim.get("semantics", {}),
                        "assumptions": claim.get("assumptions", []),
                        **({"claim": claim_id} if judgment["relation"] is None else {}),
                    }
                )
            proofs = []
            for step in dict.fromkeys(claim.get("checks", [])):
                supplied = deepcopy(by_step.get(step, []))
                if not supplied:
                    judgment["limits"].append({"reason": "missing_check", "step": step})
                    supplied = [
                        {
                            "step": step,
                            "verdict": "unknown",
                            "conditions": [],
                            "origins": [],
                            "reason": "missing_check",
                        }
                    ]
                if claim.get("independent") is True:
                    for proof in supplied:
                        if not proof.get("independent"):
                            proof.update(verdict="unknown", reason="independent_check_required")
                # An unconditional proof can discharge a conditional proof of the same check.
                plain = [proof for proof in supplied if proof["verdict"] in {"pass", "fail"}]
                selected = (
                    plain
                    + [
                        proof
                        for proof in supplied
                        if (
                            proof["verdict"] == "conflict"
                            or (
                                proof["verdict"] == "conditional"
                                and proof.get("conclusion")
                                in ({"pass", "fail"} - {item["verdict"] for item in plain})
                            )
                        )
                    ]
                    if plain
                    else supplied
                )
                proofs.extend(selected)
                judgment["evidence"].extend(supplied)
            prerequisites = []
            for premise_id in claim.get("premises", []):
                if premise_id not in by_id:
                    judgment["limits"].append({"reason": "missing_premise", "claim": premise_id})
                    continue
                premise = judge(premise_id)
                judgment["premises"].append(deepcopy(premise))
                judgment["conditions"].extend(deepcopy(premise["conditions"]))
                if premise["verdict"] == "conditional":
                    if premise.get("conclusion") not in {"pass", "fail"} or (
                        premise["expected"] != "any"
                        and premise["conclusion"] != premise["expected"]
                    ):
                        judgment["limits"].append(
                            {"reason": "unsatisfied_premise", "claim": premise_id}
                        )
                    else:
                        prerequisites.append("conditional")
                elif premise["verdict"] == "conflict":
                    prerequisites.append("conflict")
                elif premise["verdict"] not in {"pass", "fail"} or (
                    premise["expected"] != "any" and premise["verdict"] != premise["expected"]
                ):
                    judgment["limits"].append(
                        {
                            "reason": "cycle"
                            if any(limit["reason"] == "cycle" for limit in premise["limits"])
                            else "unsatisfied_premise",
                            "claim": premise_id,
                        }
                    )
                else:
                    prerequisites.append("pass")
            proofs = _proofs_by_event(proofs)
            if proofs:
                verdict, conclusion = _combine(proofs)
            elif claim.get("premises") and not judgment["limits"]:
                verdict, conclusion = "pass", None
            else:
                verdict, conclusion = "unknown", None
            if "result" in claim:
                if proofs and (
                    verdict == "pass" or (verdict == "conditional" and conclusion == "pass")
                ):
                    try:
                        verified_conditionally = verdict == "conditional"
                        result = select(claim["result"], inputs, steps)
                        binding = claim["result"]
                        source = binding.get("step") if isinstance(binding, dict) else None
                        records = [
                            proof
                            for kind, step in sorted(references(binding))
                            if kind == "step"
                            for proof in by_step.get(step, [])
                        ]
                        outcome = _observation(
                            {
                                "result": result,
                                "binding": binding,
                                "step": source,
                                "origins": _unique(
                                    [origin for record in records for origin in record["origins"]]
                                ),
                                "event": records[-1].get("event") if records else None,
                                "conditions": [],
                            }
                        )
                        verdict, conclusion = outcome["verdict"], outcome.get("conclusion")
                        source_conditions = _conditions(records)
                        if (verified_conditionally or source_conditions) and verdict in {
                            "pass",
                            "fail",
                        }:
                            conclusion, verdict = verdict, "conditional"
                        judgment["result"] = deepcopy(result)
                        judgment["outcome"] = outcome
                        judgment["conditions"].extend(source_conditions + _conditions([outcome]))
                    except (KeyError, IndexError, TypeError, ValueError) as error:
                        verdict, conclusion = "unknown", None
                        judgment["limits"].append(
                            {"reason": "missing_result", "detail": str(error)}
                        )
                else:
                    # A rejected checker establishes no business outcome.
                    judgment["limits"].append({"reason": "unverified_result"})
                    if verdict != "conflict":
                        verdict, conclusion = "unknown", None
            if "conflict" in prerequisites:
                verdict, conclusion = "conflict", None
            elif "conditional" in prerequisites and verdict in {"pass", "fail"}:
                conclusion, verdict = verdict, "conditional"
            if judgment["limits"] and verdict != "conflict":
                verdict, conclusion = "unknown", None
            if not proofs and not claim.get("premises") and not judgment["limits"]:
                judgment["limits"].append({"reason": "missing_proof"})
            judgment.update(verdict=verdict)
            if conclusion is not None:
                judgment["conclusion"] = conclusion
            judgment["conditions"] = _unique(judgment["conditions"] + _conditions(proofs))
            judgment["semantics"] = deepcopy(claim.get("semantics", {}))
            judgment["assumptions"] = deepcopy(claim.get("assumptions", []))
            if review is not None:
                review(claim, judgment)
            if judgment["proposition"] in forced_conflicts:
                judgment.update(
                    verdict="conflict",
                    evidence=_unique(
                        judgment["evidence"] + forced_conflicts[judgment["proposition"]]
                    ),
                )
                judgment.pop("conclusion", None)
            complete[claim_id] = judgment
            return judgment
        finally:
            visiting.pop()

    while True:
        complete.clear()
        results = [deepcopy(judge(claim["id"])) for claim in claims]
        propositions = {}
        for judgment in results:
            if judgment["proposition"] is not None:
                propositions.setdefault(judgment["proposition"], []).append(judgment)
        added = False
        for identity, group in propositions.items():
            outcomes = {item.get("conclusion", item["verdict"]) for item in group}
            if identity not in forced_conflicts and (
                {"pass", "fail"} <= outcomes or any(item["verdict"] == "conflict" for item in group)
            ):
                forced_conflicts[identity] = _unique(
                    [proof for item in group for proof in item["evidence"]]
                )
                added = True
        if not added:
            return results


def acceptance(judgments):
    """Apply required expectations without promoting conditional or absent proof."""
    required = [judgment for judgment in judgments if judgment.get("required", True)]
    groups = {name: [] for name in ("satisfied", "violated", "conditional", "unknown", "conflict")}
    for judgment in required:
        verdict = judgment.get("verdict", "unknown")
        if verdict in {"pass", "fail"}:
            expected = judgment.get("expected", "pass")
            name = "satisfied" if expected == "any" or verdict == expected else "violated"
        else:
            name = verdict if verdict in groups else "unknown"
        groups[name].append(judgment["id"])
    status = next(
        (name for name in ("conflict", "violated", "unknown", "conditional") if groups[name]),
        "satisfied" if required else "unknown",
    )
    return {
        "status": status,
        "accepted": True if status == "satisfied" else (False if status == "violated" else None),
        **groups,
        "conditions": _unique(
            [condition for judgment in required for condition in judgment.get("conditions", [])]
        ),
    }


def support_identity(judgment):
    """Identify a proof across invocation aliases using its original events."""
    events = {proof["event"] for proof in judgment["evidence"] if proof.get("event")}
    if event := judgment.get("outcome", {}).get("event"):
        events.add(event)
    return digest(
        {
            "proposition": judgment["proposition"],
            "events": sorted(events),
            "premises": sorted({support_identity(p) for p in judgment.get("premises", [])}),
            "rules_version": judgment.get("rules_version"),
        }
    )


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _one(items, reason):
    found = list(items)
    _require(len(found) == 1, reason)
    return found[0]


def _matches(actual, expected, reason):
    # JSON booleans and numbers compare equal in Python but have distinct bindings.
    _require(digest(actual) == digest(expected), reason)


_INVALID = (
    KeyError,
    IndexError,
    ValueError,
    TypeError,
    OSError,
    AttributeError,
    RecursionError,
)


class _Review:
    """Read only explicitly reached execution material, once per assessment."""

    def __init__(self, ledger, rules_version, withdrawn):
        self.ledger = ledger
        self.rules = rules_version
        self.withdrawn = withdrawn
        self.runs = {}
        self.loading = set()
        self.verified = set()
        self.visiting = set()
        self.issues = []
        self.validated_components = set()
        self.lexical_paths = {}
        self.declarations = {}
        self.verified_objects = set()
        self.snapshots = {}
        self.file_digests = {}

    def available(self, *identities):
        for identity in identities:
            if isinstance(identity, str) and identity in self.withdrawn:
                raise ValueError(f"withdrawn: {identity}")

    def object(self, reference):
        self.available(reference)
        if not isinstance(reference, str) or reference not in self.verified_objects:
            self.ledger.get(reference)
            self.verified_objects.add(reference)

    def file_digest(self, path):
        path = Path(path)
        if path not in self.file_digests:
            self.file_digests[path] = digest(path.read_bytes())
        return self.file_digests[path]

    def materials(self, value, *, source=False):
        if isinstance(value, dict):
            if set(value) == {"artifact"}:
                self.object(value["artifact"])
            for _, item in material_items(value) if source else value.items():
                self.materials(item, source=source)
        elif isinstance(value, list):
            for item in value:
                self.materials(item, source=source)
        elif source:
            self.available(value)

    def load(self, run_id):
        self.available(run_id)
        if run_id in self.runs:
            return self.runs[run_id]
        _require(run_id not in self.loading, "cyclic_method_origin")
        self.loading.add(run_id)
        try:
            return self._load(run_id)
        finally:
            self.loading.remove(run_id)

    def _load(self, run_id):
        run = self.ledger.run(run_id)
        frames = self.ledger.frames(run_id)
        events = self.ledger.events(run_id)
        pinned = _one((e for e in events if e["kind"] == "program_pinned"), "missing_program_pin")
        pin = pinned["detail"]
        self.available(pinned["id"], pin["record"])
        snapshot = self.snapshot(pin)
        _require(
            snapshot["fingerprint"] == run["fingerprint"],
            "program_fingerprint_mismatch",
        )
        _require(
            snapshot["root"]
            == frames["$program"]["root"]
            == run["component"]["id"] + "@" + run["revision"],
            "root_revision_mismatch",
        )
        record = {
            "id": run_id,
            "status": run["status"],
            "simulation": run["simulation"],
            "inputs": run["inputs"],
            "frames": frames,
            "snapshot": snapshot,
            "pin": pin,
            "events": {e["id"]: e for e in events},
            "questions": {q["key"]: q for q in self.ledger.questions(run_id, False)},
            "artifacts": self.ledger.artifacts(run_id),
            "selections": {},
            "method_edges": {},
        }
        inherited = {edge: target for edge, target in snapshot["bindings"].items()
                     if ":$method:" in edge}
        origins = pin.get("method_origins", {})
        _require(inherited.keys() == origins.keys(), "missing_method_origin")
        for edge, selected in inherited.items():
            origin = origins[edge]
            original = self.load(origin["run"])
            choice = original["method_edges"].get(edge)
            _require(choice and choice["id"] == origin["event"] and choice["run_id"] == origin["run"]
                     and choice["detail"]["component"] == selected and original["simulation"] == run["simulation"],
                     "inherited_method_mismatch")
            _matches(snapshot["mappings"][edge], original["snapshot"]["mappings"][edge],
                     "inherited_method_mapping_mismatch")
            record["method_edges"][edge] = choice
        for event in events:
            if event["kind"] == "method_selected":
                _require(event["sequence"] > pinned["sequence"], "method_selection_order_mismatch")
                snapshot = self.selection(record, snapshot, event)
                record["snapshot"] = snapshot
        _matches(snapshot, frames["$program"], "program_snapshot_mismatch")
        from .compiler import typed_ir

        typed_ir(self.program(snapshot))
        _matches(frames.get("$methods", {}), {
            edge: {"event": event["id"], "run": event["run_id"]}
            for edge, event in record["method_edges"].items()
        }, "method_origin_mismatch")
        self.runs[run_id] = record
        return record

    def snapshot(self, detail):
        from .compiler import program_fingerprint

        reference = detail["record"]
        self.available(reference)
        if reference not in self.snapshots:
            self.snapshots[reference] = json.loads(self.ledger.get(reference))
            self.verified_objects.add(reference)
        snapshot = deepcopy(self.snapshots[reference])
        fingerprint = program_fingerprint(snapshot["components"], snapshot["bindings"], snapshot["mappings"])
        _require(
            fingerprint == detail["fingerprint"] == snapshot["fingerprint"],
            "program_fingerprint_mismatch",
        )
        for identity, component in snapshot["components"].items():
            _require(
                identity == component["id"] + "@" + component["revision"]
                and component["id"] == component["definition"]["id"]
                and component["revision"]
                == digest({"definition": component["definition"], "assets": component["assets"]}),
                "component_revision_mismatch",
            )
        return snapshot

    @staticmethod
    def program(snapshot):
        components = {
            identity: Component(**record) for identity, record in snapshot["components"].items()
        }
        return Program(
            components[snapshot["root"]],
            components,
            snapshot["fingerprint"],
            tuple(snapshot["unresolved"]),
            snapshot["bindings"],
            snapshot["mappings"],
        )

    def closure(self, snapshot, selected):
        # Resolve only the immutable edges recorded with the selection. Author
        # paths and library contents can change after the execution is complete.
        from . import compiler, coverage

        found, bindings, mappings, unresolved = {}, {}, {}, []

        def visit(identity):
            if identity in found:
                return
            current = Component(**snapshot["components"][identity])
            found[identity] = current

            def bind(alias):
                edge = identity + ":" + alias
                target = snapshot["bindings"][edge]
                bindings[edge] = target
                visit(target)
                return found[target]

            for alias in current.definition.get("dependencies", {}):
                bind(alias)
            for step in compiler._walk(current.definition.get("process", [])):
                original = step.get("slot", {}).get("contract", {}).get("original")
                if isinstance(original, str):
                    bind(original)
                elif isinstance(original, dict) and original.get("op") == "call":
                    bind(original["component"])
                elif isinstance(original, dict) and {"id", "revision"}.issubset(original):
                    visit(original["id"] + "@" + original["revision"])
            compiler._validate(current.definition, resolve=bind, unresolved=unresolved)
            for step in compiler._walk(current.definition.get("process", [])):
                if step.get("op") == "call" and step.get("component") and "mapping" in step:
                    edge = compiler.mapping_edge(current, step)
                    mapping = compiler._mapping(step, bind(step["component"]))
                    _matches(snapshot["mappings"][edge], mapping, "method_mapping_mismatch")
                    mappings[edge] = mapping
            declared_effect = current.definition.get("effect")
            _require(
                declared_effect is None
                or coverage.effect(current) <= coverage.EFFECT_LEVELS[declared_effect],
                "method_effect_mismatch",
            )
            for entry in compiler._coverage_entries(current):
                if entry.get("revision") is None:
                    bind(entry["component"])
                else:
                    visit(entry["component"] + "@" + entry["revision"])

        visit(selected)
        fingerprint = compiler.program_fingerprint(found, bindings, mappings)
        program = Program(found[selected], found, fingerprint, tuple(unresolved), bindings, mappings)
        compiler.typed_ir(program)
        return program

    def selection(self, run, before, event):
        from . import compiler

        detail = event["detail"]
        path = detail["path"]
        parent, _, name = path.rpartition("/")
        frame = run["frames"][parent]
        owner_path = frame.get("owner_path", parent)
        owner_frame = run["frames"][owner_path]
        _require(frame["component"] == owner_frame["component"], "method_owner_mismatch")
        owner = Component(**before["components"][frame["component"]])
        body = owner.definition.get("process", [])
        _require(
            parent == owner_path or parent.startswith(owner_path + "/"), "method_owner_mismatch"
        )
        relative = parent[len(owner_path) :].strip("/").split("/") if parent != owner_path else []
        _require(len(relative) % 2 == 0, "method_lexical_path_mismatch")
        for index in range(0, len(relative), 2):
            control = _one((s for s in body if s["id"] == relative[index]), "missing_control")
            label = relative[index + 1]
            if control["op"] == "switch":
                body = control["cases"].get(label, control.get("default"))
            elif control["op"] == "parallel":
                body = control["branches"][label]
            elif control["op"] == "repeat":
                _require(
                    str(int(label)) == label and 0 <= int(label) < control["max_iterations"],
                    "iteration_bound_mismatch",
                )
                body = control["body"]
            else:
                raise ValueError("method_lexical_path_mismatch")
        _matches(frame["lexical_steps"], body, "lexical_body_mismatch")
        step = _one((s for s in body if s["id"] == name), "missing_method_declaration")
        _require(
            step["op"] == "call" and not step.get("component") and step.get("slot"),
            "not_an_open_method",
        )
        question = run["questions"][path]
        expected = {
            "step": path,
            "kind": "method",
            "question": step.get("question", "Select a method"),
            "purpose": step.get("purpose", "fact"),
            "context": {
                local: select(
                    binding,
                    frame["inputs"],
                    frame["steps"],
                    environments=frame["environments"],
                    item=frame.get("item"),
                )
                for local, binding in step.get("inputs", {}).items()
            },
            "contract": step.get("answer", step["slot"]["contract"]),
            "basis": step.get("basis", "State the source and applicability of the answer"),
        }
        _matches(question["detail"], expected, "method_question_mismatch")
        _require(question["status"] == "answered", "unanswered_method_question")
        answer = question["answer"]
        _matches(answer, detail["answer"], "method_answer_mismatch")
        _require(
            "value" in answer
            and "unable" not in answer
            and all(
                isinstance(answer.get(k), str) and answer[k].strip() for k in ("source", "basis")
            ),
            "invalid_method_answer",
        )
        _require(path not in run["selections"], "duplicate_method_selection")
        invocation = run["events"][frame["invocations"][name]]
        _require(
            invocation["kind"] == "invocation_started"
            and invocation["detail"]["path"] == path
            and invocation["sequence"] > event["sequence"],
            "method_invocation_mismatch",
        )
        after = self.snapshot(detail)
        selected = after["components"][detail["component"]]
        _require(
            invocation["detail"]["component"] == selected["id"]
            and invocation["detail"]["revision"] == selected["revision"]
            and run["frames"][path]["component"] == detail["component"],
            "method_invocation_mismatch",
        )
        selection = answer["value"]
        mapping = selection.get("mapping") if isinstance(selection, dict) else None
        reference = (
            selection.get("component", selection) if isinstance(selection, dict) else selection
        )
        if isinstance(reference, dict):
            _require(
                reference == {"id": selected["id"], "revision": selected["revision"]},
                "method_reference_mismatch",
            )
        program = self.program(before)
        child = self.closure(after, detail["component"])
        issues = compiler.method_issues(
            program, owner, step, Component(**selected), mapping=mapping, candidate_program=child
        )
        _require(not issues, "method_contract_mismatch: " + str(issues))
        edge = frame["component"] + ":$method:" + name
        _require(detail["edge"] == edge, "method_edge_mismatch")
        _require(edge not in before["bindings"], "method_already_selected")
        expected = deepcopy(before)
        for identity in child.components:
            record = after["components"][identity]
            if identity in expected["components"]:
                _matches(expected["components"][identity], record, "method_changed_component")
            expected["components"][identity] = record
        for alias, identity in child.bindings.items():
            _require(
                alias not in expected["bindings"] or expected["bindings"][alias] == identity,
                "method_changed_binding",
            )
            expected["bindings"][alias] = identity
        expected["bindings"][edge] = detail["component"]
        for alias, names in child.mappings.items():
            _require(alias not in expected["mappings"] or expected["mappings"][alias] == names,
                     "method_changed_mapping")
            expected["mappings"][alias] = names
        expected["mappings"][edge] = compiler._mapping(step, Component(**selected), mapping)
        expected["unresolved"] = [
            record
            for record in before["unresolved"]
            if not (record.get("component") == owner.id and record.get("step") == name)
        ]
        for record in child.unresolved:
            if record not in expected["unresolved"]:
                expected["unresolved"].append(record)
        expected["fingerprint"] = compiler.program_fingerprint(
            expected["components"], expected["bindings"], expected["mappings"])
        _matches(after, expected, "method_snapshot_extension_mismatch")
        compiler.typed_ir(self.program(after))
        run["selections"][path] = event
        run["method_edges"][edge] = event
        return after

    def component(self, run, path):
        frame = run["frames"][path]
        owner_path = frame.get("owner_path", path)
        if owner_path != path:
            owner = self.component(run, owner_path)
            _require(
                frame["component"] == owner["id"] + "@" + owner["revision"],
                "lexical_component_mismatch",
            )
            owner_frame = run["frames"][owner_path]
            captured = frame["inputs"].keys()
            _require(set(captured) <= owner["definition"].get("inputs", {}).keys()
                     and set(captured) <= owner_frame["inputs"].keys(), "lexical_inputs_mismatch")
            _matches(frame["inputs"], {name: owner_frame["inputs"][name] for name in captured},
                     "lexical_inputs_mismatch")
            _require(frame["input_sources"].keys() == captured
                     and set(captured) <= owner_frame["input_sources"].keys(),
                     "lexical_sources_mismatch")
            _matches(
                frame["input_sources"],
                {name: owner_frame["input_sources"][name] for name in captured},
                "lexical_sources_mismatch",
            )
            return owner
        identity = frame["component"]
        component = run["snapshot"]["components"][identity]
        self.available(identity, component["id"], component["revision"])
        component_key = run["id"], identity
        if component_key not in self.validated_components:
            _matches(
                run["frames"]["$program"]["components"][identity],
                component,
                "component_snapshot_mismatch",
            )
            _require(
                identity == component["id"] + "@" + component["revision"], "component_revision_mismatch"
            )
            _require(
                component["revision"]
                == digest({"definition": component["definition"], "assets": component["assets"]}),
                "component_revision_mismatch",
            )
            self.validated_components.add(component_key)
        if path == "root":
            _require(identity == run["snapshot"]["root"], "root_component_mismatch")
        else:
            parent, _, alias = path.rpartition("/")
            caller = run["frames"][parent]
            invoked = run["events"][caller["invocations"][alias]]
            info = invoked["detail"]
            if selection := run["method_edges"].get(caller["component"] + ":$method:" + alias):
                if selection["run_id"] == run["id"]:
                    _require(selection["sequence"] < invoked["sequence"],
                             "method_selection_order_mismatch")
                self.available(selection["id"], selection["detail"]["record"])
                self.materials(selection["detail"]["answer"], source=True)
                for condition in selection["detail"]["answer"].get("conditions", []):
                    _require(condition in caller["conditions"].get(alias, []),
                             "method_condition_mismatch")
            self.available(invoked["id"])
            _require(
                invoked["kind"] == "invocation_started"
                and info["path"] == path
                and info["component"] == component["id"]
                and info["revision"] == component["revision"],
                "invocation_revision_mismatch",
            )
            self.completed(run, invoked, "invocation_completed", "invocation")
            step = self.declaration(run, parent, alias)
            expected_conditions = _unique([
                *component["definition"].get("conditions", []),
                *self.invocation_conditions(run, parent, step),
            ])
            _matches(run["frames"][path].get("control_conditions", []), expected_conditions,
                     "invocation_condition_mismatch")
        return component

    def lexical(self, run, path):
        cache_key = run["id"], path
        if cache_key in self.lexical_paths:
            return self.lexical_paths[cache_key]
        frame = run["frames"][path]
        component = self.component(run, path)
        if frame.get("owner_path", path) == path:
            expected = component["definition"].get("process", [])
        else:
            container, _, label = path.rpartition("/")
            parent, _, name = container.rpartition("/")
            step = self.declaration(run, parent, name)
            operation = step["op"]
            if operation == "switch":
                value = self.binding(run, parent, step["value"])
                selected = str(value).lower() if isinstance(value, bool) else str(value)
                _require(label == selected, "switch_branch_mismatch")
                expected = step["cases"].get(label, step.get("default"))
            elif operation == "parallel":
                expected = step["branches"][label]
            elif operation == "repeat":
                from .coverage import iteration_source

                index = int(label)
                _require(
                    str(index) == label and 0 <= index < step["max_iterations"],
                    "iteration_bound_mismatch",
                )
                item = index
                if "items" in step:
                    iterable = self.binding(run, parent, step["items"])
                    item = iterable[index]
                _matches(frame["sources"]["item"],
                         iteration_source(step, index, self.namespace(run["frames"][parent])),
                         "iteration_source_mismatch")
                if "item" in frame:
                    _matches(frame["item"], item, "iteration_item_mismatch")
                expected = step.get("body", [])
            else:
                raise ValueError("unexpected_lexical_frame")
        _require(isinstance(expected, list), "missing_lexical_body")
        if "lexical_steps" in frame:
            _matches(frame["lexical_steps"], expected, "lexical_body_mismatch")
        self.lexical_paths[cache_key] = expected
        return expected

    def declaration(self, run, path, name):
        cache_key = run["id"], path, name
        if cache_key in self.declarations:
            return self.declarations[cache_key]
        declaration = _one(
            (step for step in self.lexical(run, path) if step["id"] == name),
            "missing_step_declaration",
        )
        self.declarations[cache_key] = declaration
        return declaration

    def mapping(self, run, path, step):
        from .compiler import call_mapping

        return call_mapping(self.program(run["snapshot"]), run["frames"][path]["component"], step)

    def invocation_conditions(self, run, path, step):
        frame = run["frames"][path]
        choice = run["method_edges"].get(frame["component"] + ":$method:" + step["id"])
        selected = choice["detail"]["answer"].get("conditions", []) if choice else []
        return _unique([*step.get("conditions", []),
                        *self.conditions(frame, {"object": step.get("inputs", {})}), *selected])

    def completed(self, run, start, kind, field):
        finish = _one(
            (
                event
                for event in run["events"].values()
                if event["kind"] == kind and event["detail"].get(field) == start["id"]
            ),
            "missing_completion",
        )
        self.available(finish["id"])
        _require(
            finish["detail"].get("status")
            not in {"failed", "interrupted", "incomplete", "skipped", "missing"}
            and finish["detail"].get("returncode", 0) == 0,
            "failed_completion",
        )
        _require(
            finish["sequence"] > start["sequence"]
            and finish["detail"]["path"] == start["detail"]["path"],
            "completion_mismatch",
        )
        return finish["detail"]

    def driver(self, component, driver, environment):
        files = {}
        declarations = [*driver.get("modules", {}).items(), *driver.get("resources", {}).items()]
        if driver["kind"] in {"python", "cwl"}:
            source = driver["source"] if driver["kind"] == "python" else driver["main"]
            default = (
                "main.cwl" if isinstance(source, dict) or source.startswith("sha256:") else source
            )
            declarations.append((driver.get("entry_file", default), source))
        for name, source in declarations:
            if isinstance(source, dict):
                ref = source["artifact"]
            elif source.startswith("sha256:"):
                ref = source
            else:
                ref = component["assets"][source]
                self.available(source)
                _require(
                    self.file_digest(Path(component["directory"]) / source) == ref,
                    "component_material_mismatch",
                )
            self.available(ref)
            self.object(ref)
            files[name] = ref
        _matches(environment["files"], files, "executed_material_mismatch")
        runtime = environment.get("runtime", {})
        runtime_path, runtime_digest = runtime.get("path"), runtime.get("digest")
        _require(
            isinstance(runtime_path, str) and isinstance(runtime_digest, str),
            "runtime_identity_missing",
        )
        self.available(runtime_digest)
        _require(
            self.file_digest(runtime_path) == runtime_digest, "runtime_material_mismatch"
        )
        for name, path in environment.get("tool_paths", {}).items():
            _require(
                self.file_digest(path) == environment["tools"][name],
                "tool_material_mismatch",
            )
        self.materials(driver.get("parameters", {}))
        self.available(digest(driver))

    def binding(self, run, path, binding):
        frame = run["frames"][path]
        for kind, name in sorted(references(binding)):
            self.materials(frame.get("sources", {}).get(kind + ":" + name, {}), source=True)
            if kind == "step":
                self.step(run, path, name)
            else:
                self.input(run, path, name)
        value = select(
            binding,
            frame["inputs"],
            frame["steps"],
            environments=frame["environments"],
            item=self.item(run, path),
        )
        self.materials(value)
        return value

    def item(self, run, path):
        frame = run["frames"][path]
        if frame.get("owner_path", path) == path:
            return None
        container, _, label = path.rpartition("/")
        parent, _, name = container.rpartition("/")
        step = self.declaration(run, parent, name)
        if step["op"] == "repeat":
            index = int(label)
            value = self.binding(run, parent, step["items"])[index] if "items" in step else index
        else:
            value = self.item(run, parent)
        if "item" in frame:
            _matches(frame["item"], value, "iteration_item_mismatch")
        return value

    @staticmethod
    def namespace(frame):
        return {
            "inputs": frame["inputs"],
            "steps": frame["steps"],
            "environments": frame["environments"],
            "sources": frame.get("sources", {}),
            "invocation": frame.get("owner_path"),
        }

    @staticmethod
    def conditions(frame, binding):
        result = list(frame.get("control_conditions", []))
        for kind, name in sorted(references(binding)):
            if kind == "step":
                result.extend(frame["conditions"].get(name, []))
            else:
                result.extend(frame["input_sources"].get(name, {}).get("conditions", []))
        return _unique(result)

    def input(self, run, path, name):
        frame = run["frames"][path]
        owner_path = frame.get("owner_path", path)
        if owner_path != path:
            self.component(run, path)
            return self.input(run, owner_path, name)
        source = frame["input_sources"].get(name, {})
        self.materials(source, source=True)
        if path == "root":
            context = run["frames"]["$context"]
            expected_source = deepcopy(context["sources"].get(name, {}))
            contract = self.component(run, path)["definition"]["inputs"][name]
            if name not in run["inputs"] and "default_source" in contract:
                expected_source = deepcopy(contract["default_source"])
                _require(not expected_source.get("simulation") or run["simulation"], "simulation_mismatch")
            if name not in run["inputs"] and "default" not in contract:
                answer = run["questions"][path + "/input/" + name]["answer"]
                expected_source = {
                    "source": {"id": answer["source"]},
                    "contract": contract,
                    "conditions": _unique(
                        [*answer.get("conditions", []), "answer:" + path + "/input/" + name]
                    ),
                }
            expected_source.setdefault("contract", contract)
            if "source" not in expected_source:
                expected_source.update(
                    source={"run": run["id"], "input": path + "/" + name}, generated_source=True
                )
            _matches(source, expected_source, "input_source_mismatch")
            if "sources_digest" in run["pin"]:
                _require(
                    digest(context["sources"]) == run["pin"]["sources_digest"],
                    "source_digest_mismatch",
                )
            values = run["inputs"]
            if name in values:
                _matches(context["inputs"][name], values[name], "input_context_mismatch")
        else:
            parent, _, invocation = path.rpartition("/")
            step = self.declaration(run, parent, invocation)
            bindings = map_inputs(step.get("inputs", {}), self.mapping(run, parent, step))
            values = {name: self.binding(run, parent, bindings[name])} if name in bindings else {}
            if name in bindings:
                from .coverage import bound_sources

                _matches(
                    source["source"],
                    bound_sources(bindings[name], self.namespace(run["frames"][parent])),
                    "nested_source_mismatch",
                )
                _matches(
                    source["conditions"],
                    self.conditions(run["frames"][parent], bindings[name]),
                    "nested_condition_mismatch",
                )
        if name in values:
            expected = values[name]
        else:
            contract = self.component(run, path)["definition"]["inputs"][name]
            if "default" in contract:
                expected = contract["default"]
            else:
                answer = run["questions"][path + "/input/" + name]["answer"]
                self.materials(answer, source=True)
                expected = answer["value"]
        _matches(frame["inputs"][name], expected, "input_value_mismatch")
        self.materials(expected)

    def step(self, run, path, name):
        _require(run["status"] == "completed", "run_incomplete")
        key = (run["id"], path, name)
        if key in self.verified:
            return
        _require(key not in self.visiting, "cyclic_event_reference")
        self.visiting.add(key)
        try:
            self.verify_step(run, path, name)
            self.verified.add(key)
        finally:
            self.visiting.remove(key)

    def verify_step(self, run, path, name):
        frame = run["frames"][path]
        component = self.component(run, path)
        lexical = self.lexical(run, path)
        if not any(step["id"] == name for step in lexical):
            _require(frame.get("owner_path", path) != path, "missing_step_declaration")
            container = path.rpartition("/")[0]
            parent = container.rpartition("/")[0]
            self.step(run, parent, name)
            _matches(
                frame["steps"][name],
                run["frames"][parent]["steps"][name],
                "inherited_value_mismatch",
            )
            return
        step = self.declaration(run, path, name)
        full_path = path + "/" + name
        self.available(name, full_path)
        values = self.binding(run, path, {"object": step.get("inputs", {})})
        value = frame["steps"][name]
        self.materials(value)
        event_id = frame["events"][name]
        self.available(event_id)
        proof = _one((o for o in frame["observations"] if o["step"] == name), "missing_observation")
        _require(
            proof.get("status")
            not in {"failed", "interrupted", "incomplete", "skipped", "missing"},
            "failed_observation",
        )
        _require(proof["event"] == event_id and proof["origins"] == [event_id], "origin_mismatch")
        _matches(proof["result"], value, "observation_mismatch")
        _matches(proof["conditions"], frame["conditions"][name], "condition_mismatch")
        for condition in step.get("conditions", []):
            _require(condition in proof["conditions"], "declared_condition_mismatch")
        _require(proof["independent"] is step.get("independent", False), "independence_mismatch")
        if "values" in proof:
            _matches(proof["values"], values, "observed_input_mismatch")
        if "bindings" in proof:
            from .coverage import bound_sources

            _matches(
                proof["bindings"],
                {
                    local: bound_sources(binding, self.namespace(frame))
                    for local, binding in step.get("inputs", {}).items()
                },
                "observed_binding_mismatch",
            )
        if "program" in proof:
            from .coverage import checker_identity

            identity = (
                checker_identity(Component(**component), step) if step["op"] == "run" else None
            )
            _matches(proof["program"], identity, "observed_program_mismatch")
        if "invocation" in proof:
            _require(
                proof["invocation"] == frame.get("owner_path", path), "observed_invocation_mismatch"
            )
        if "checker_revision" in proof:
            _require(
                proof["checker_revision"] == component["revision"], "checker_revision_mismatch"
            )
        self.materials(proof.get("reference"), source=True)
        if step["op"] in {"switch", "repeat", "parallel"}:
            event = run["events"][event_id]
            _require(event["kind"] == "control_completed", "missing_control_event")
            detail = event["detail"]
            _require(
                detail["path"] == full_path and detail["output_digest"] == digest(value),
                "control_event_mismatch",
            )
            _matches(detail["result"], value, "control_event_mismatch")
            self.materials(detail.get("source", {}), source=True)
            return self.control(run, path, step, value, detail)
        if proof.get("reused"):
            alias = _one(
                (
                    event
                    for event in run["events"].values()
                    if event["kind"] == "reused"
                    and event["detail"]["path"] == full_path
                    and event["detail"]["source_event"] == event_id
                ),
                "missing_reuse_event",
            )
            self.available(alias["id"])
            source_run = self.load(alias["detail"]["source_run"])
            _require(run["simulation"] == source_run["simulation"], "simulation_mismatch")
            original = source_run["events"][event_id]["detail"]["path"]
            owner, _, local = original.rpartition("/")
            self.step(source_run, owner, local)
            original_frame = source_run["frames"][owner]
            _require(original_frame["events"][local] == event_id, "reused_event_mismatch")
            _matches(original_frame["steps"][local], value, "reused_value_mismatch")
            _matches(
                original_frame["conditions"][local],
                proof["conditions"],
                "reused_condition_mismatch",
            )
            run, full_path = source_run, original
        start = run["events"][event_id]
        detail = start["detail"]
        _require(detail["path"] == full_path, "event_path_mismatch")
        if step["op"] == "run":
            if start["kind"] == "action_observed":
                action = run["events"][detail["action"]]
                self.available(action["id"])
                _require(action["kind"] == "action_started" and action["sequence"] < start["sequence"]
                         and action["detail"]["path"] == full_path, "missing_action_start")
                _matches(action["detail"]["driver"], step["driver"], "checker_driver_mismatch")
                _require(action["detail"]["input_digest"] == digest(values), "checked_input_mismatch")
                question = run["questions"][full_path + "/observation"]
                answer = question["answer"]
                _matches(question["detail"]["context"], {"action": action["id"], "inputs": values},
                         "observation_context_mismatch")
                _matches(answer, detail["answer"], "answer_mismatch")
                _matches(value, answer["value"], "answer_value_mismatch")
                _require("answer:" + full_path + "/observation" in proof["conditions"],
                         "missing_observation_condition")
                self.materials(answer, source=True)
                return
            _require(start["kind"] == "action_started", "missing_action_start")
            _matches(step["driver"], detail["driver"], "checker_driver_mismatch")
            _require(detail["effect"] == step.get("effect", "external"), "checker_effect_mismatch")
            _require(digest(values) == detail["input_digest"], "checked_input_mismatch")
            result = self.completed(run, start, "action_completed", "event")
            _require(digest(value) == result["output_digest"], "checked_result_mismatch")
            _matches(frame["environments"][name], result["environment"], "environment_mismatch")
            self.driver(component, step["driver"], result["environment"])
            for item in run["artifacts"]:
                if item["role"] == "output" and item["name"].startswith(full_path + "/"):
                    self.object(item["ref"])
        elif step["op"] == "call":
            mapping = self.mapping(run, path, step)
            actual_inputs = map_inputs(values, mapping)
            _require(
                start["kind"] == "invocation_started" and digest(actual_inputs) == detail["inputs"],
                "invocation_inputs_mismatch",
            )
            result = self.completed(run, start, "invocation_completed", "invocation")
            actual_outputs = {offered: value[slot] for slot, offered in mapping["outputs"].items()}
            _require(digest(actual_outputs) == result["outputs"], "invocation_outputs_mismatch")
            _matches(map_outputs(actual_outputs, mapping), value, "mapped_output_mismatch")
            child = self.component(run, full_path)
            edge = frame["component"] + ":$method:" + name
            _require(
                (
                    run["snapshot"]["bindings"].get(edge)
                    or run["snapshot"]["bindings"][frame["component"] + ":" + step["component"]]
                )
                == run["frames"][full_path]["component"],
                "call_binding_mismatch",
            )
            for output, contract in child["definition"].get("outputs", {}).items():
                actual = self.binding(run, full_path, contract["binding"])
                _matches(actual, actual_outputs[output], "returned_output_mismatch")
            returned_conditions = [condition
                for contract in child["definition"].get("outputs", {}).values()
                for condition in self.conditions(run["frames"][full_path], contract["binding"])]
            _matches(proof["conditions"], _unique([
                *self.invocation_conditions(run, path, step), *returned_conditions]),
                "returned_condition_mismatch")
        elif step["op"] == "ask":
            _require(start["kind"] == "answer_used", "missing_answer_event")
            answer = run["questions"][full_path]["answer"]
            _matches(answer, detail["answer"], "answer_mismatch")
            _matches(value, answer["value"], "answer_value_mismatch")
            self.materials(answer, source=True)
        else:
            raise ValueError("missing_observable_event")

    def control(self, run, path, step, value, detail):
        full_path = path + "/" + step["id"]
        operation = step["op"]
        if operation == "switch":
            selected = self.binding(run, path, step["value"])
            label = str(selected).lower() if isinstance(selected, bool) else str(selected)
            child_path = full_path + "/" + label
            self.lexical(run, child_path)
            binding = step.get("results", {}).get(label, step.get("result", {"literal": label}))
            _matches(detail["branch"], label, "control_branch_mismatch")
            _matches(detail["binding"], binding, "control_binding_mismatch")
            from .coverage import bound_sources

            _matches(
                detail["source"],
                bound_sources(binding, self.namespace(run["frames"][child_path])),
                "control_source_mismatch",
            )
            expected = self.binding(run, child_path, binding)
        elif operation == "parallel":
            expected = {}
            _matches(detail["branches"], list(step["branches"]), "control_branch_mismatch")
            for label in step["branches"]:
                child_path = full_path + "/" + label
                self.lexical(run, child_path)
                expected[label] = self.binding(
                    run, child_path, step.get("results", {}).get(label, {"literal": None})
                )
        else:
            from .coverage import bound_sources

            _require(
                isinstance(value, list) and len(value) <= step["max_iterations"],
                "iteration_count_mismatch",
            )
            _require(detail["iterations"] == len(value), "iteration_count_mismatch")
            iterable = self.binding(run, path, step["items"]) if "items" in step else None
            expected, row_sources = [], []
            stopped = False
            for index in range(len(value)):
                _require(
                    not stopped and (iterable is None or index < len(iterable)),
                    "iteration_count_mismatch",
                )
                child_path = full_path + "/" + str(index)
                self.lexical(run, child_path)
                binding = step.get("result", {"literal": None})
                expected.append(self.binding(run, child_path, binding))
                row_sources.append(bound_sources(binding, self.namespace(run["frames"][child_path])))
                if "until" in step:
                    stopped = bool(self.binding(run, child_path, step["until"]))
            _require(
                stopped
                or (iterable is not None and len(expected) == len(iterable))
                or ("until" not in step and len(expected) == step["max_iterations"]),
                "incomplete_iteration",
            )
            _matches(run["frames"][path]["sources"]["step:" + step["id"]],
                     {"array": row_sources}, "iteration_output_source_mismatch")
        _matches(value, expected, "control_result_mismatch")


def _invalidate(judgment, reason):
    judgment.update(verdict="unknown", evidence=[], conditions=[], limits=[{"reason": reason}])
    for key in ("conclusion", "result", "outcome"):
        judgment.pop(key, None)


def _combine_support(judgment, additional):
    proofs = [judgment, *additional]
    usable = [item for item in proofs if item["verdict"] != "unknown"]
    if not usable:
        return
    plain = {item["verdict"] for item in usable if item["verdict"] in {"pass", "fail"}}
    if plain:
        usable = [
            item
            for item in usable
            if item["verdict"] != "conditional"
            or item.get("conclusion") in ({"pass", "fail"} - plain)
        ]
    verdict, conclusion = _combine(usable)
    unique = {}
    for item in usable:
        for proof in item["evidence"]:
            unique.setdefault(proof.get("event") or digest(proof), proof)
    judgment["evidence"] = list(unique.values())
    judgment["conditions"] = _unique([cond for item in usable for cond in item["conditions"]])
    judgment["verdict"] = verdict
    judgment.pop("conclusion", None)
    if conclusion is not None:
        judgment["conclusion"] = conclusion


def _rebuild(review, run_id, originals, additional):
    by_path = {}
    for item in originals:
        by_path.setdefault(item.get("invocation"), []).append(item)
    try:
        run = review.load(run_id)
    except _INVALID as error:
        review.issues.append({"run": run_id, "invocation": None, "reason": str(error)})
        now = deepcopy(originals)
        for item in now:
            _invalidate(item, str(error))
            item["rules_version"] = review.rules
        return now
    if run["status"] != "completed":
        review.issues.append({"run": run_id, "invocation": None, "reason": "run_incomplete"})
    for path, frame in run["frames"].items():
        if path.startswith("$") or not isinstance(frame, dict):
            continue
        if frame.get("owner_path", path) == path and frame.get("component"):
            by_path.setdefault(path, [])
    rebuilt = {}
    for path, group in by_path.items():
        try:
            component = review.component(run, path)
            frame = run["frames"][path]
            claims = component["definition"].get("claims", [])
            args = (claims, frame["observations"], frame["inputs"], frame["steps"])
            original = {item["id"]: item for item in group}
            _require(len(original) == len(group), "duplicate_archived_finding")
            declared = {claim["id"] for claim in claims}
            archived = set(original)
            computed = {item["id"]: item for item in evaluate(*args, rules_version=review.rules)}

            def check(claim, judgment):
                try:
                    _require(run["status"] == "completed", "run_incomplete")
                    recorded = original[claim["id"]]
                    _require(
                        recorded.get("rules_version") == review.rules == RULES_VERSION,
                        "rules_version_mismatch",
                    )
                    expected = {
                        **computed[claim["id"]],
                        "component": component["id"],
                        "revision": component["revision"],
                        "invocation": path,
                    }
                    _matches(recorded, expected, "archived_finding_mismatch")
                    review.available(support_identity(recorded))
                    for step in claim.get("checks", []):
                        review.step(run, path, step)
                    for binding in claim.get("arguments", {}).values():
                        review.binding(run, path, binding)
                    if "result" in claim:
                        review.binding(run, path, claim["result"])
                except _INVALID as error:
                    reason = str(error)
                    review.issues.append(
                        {"run": run_id, "invocation": path, "claim": claim["id"], "reason": reason}
                    )
                    _invalidate(judgment, reason)
                judgment.update(
                    component=component["id"],
                    revision=component["revision"],
                    invocation=path,
                    rules_version=review.rules,
                )
                if matches := additional.get(judgment["proposition"]):
                    _combine_support(judgment, matches)

            evaluated = _evaluate(*args, review=check)
            for item in evaluated:
                rebuilt[path, item["id"]] = item
            for missing in sorted(declared - archived):
                reason = (
                    "run_incomplete" if run["status"] != "completed" else "missing_archived_finding"
                )
                review.issues.append(
                    {"run": run_id, "invocation": path, "claim": missing, "reason": reason}
                )
                value = deepcopy(computed[missing])
                value.update(
                    component=component["id"],
                    revision=component["revision"],
                    invocation=path,
                    rules_version=review.rules,
                )
                _invalidate(value, reason)
                rebuilt[path, missing] = value
            for unexpected in sorted(archived - declared):
                review.issues.append(
                    {
                        "run": run_id,
                        "invocation": path,
                        "claim": unexpected,
                        "reason": "unknown_archived_claim",
                    }
                )
        except _INVALID as error:
            review.issues.append({"run": run_id, "invocation": path, "reason": str(error)})
    now = []
    original_keys = {(item.get("invocation"), item["id"]): item for item in originals}
    output_keys = list(original_keys) + [key for key in rebuilt if key not in original_keys]
    for key in output_keys:
        value = rebuilt.get(key)
        if value is None:
            item = original_keys[key]
            value = deepcopy(item)
            reason = next(
                (
                    issue["reason"]
                    for issue in review.issues
                    if issue["run"] == run_id and issue["invocation"] == key[0]
                ),
                "missing_claim_declaration",
            )
            review.issues.append(
                {"run": run_id, "invocation": key[0], "claim": key[1], "reason": reason}
            )
            _invalidate(value, reason)
            value["rules_version"] = review.rules
        now.append(value)
    return now


def recheck(ledger, run_id, *, additional=(), withdrawn=(), rules_version=RULES_VERSION):
    """Reassess recorded events without invoking any component or checker.

    Additional support is cited by ``{run, support}``, where ``support`` is
    ``support_identity`` of a finding in that run. No supplied result is trusted.
    """
    withdrawn = set(withdrawn)
    _require(all(isinstance(item, str) and item for item in withdrawn), "Invalid withdrawal")
    citations = list(additional)
    review = _Review(ledger, rules_version, withdrawn)
    with ledger.atomic():
        target = ledger.run(run_id)
        then = ledger.findings(run_id)
        if target["status"] != "completed":
            review.issues.append({"run": run_id, "invocation": None, "reason": "run_incomplete"})
        for citation in citations:
            _require(
                isinstance(citation, dict)
                and set(citation) == {"run", "support"}
                and isinstance(citation["run"], str)
                and citation["run"] != run_id
                and isinstance(citation["support"], str),
                "An explicit run and support are required",
            )
        sources, supporting = {}, {}
        for citation in citations:
            other = citation["run"]
            if other not in sources:
                _require(
                    ledger.run(other)["simulation"] == target["simulation"], "simulation_mismatch"
                )
                findings = ledger.findings(other)
                fresh = _rebuild(review, other, findings, {})
                indexed = {(item.get("invocation"), item["id"]): item for item in fresh}
                sources[other] = {
                    support_identity(old): indexed.get((old.get("invocation"), old["id"]))
                    for old in findings
                }
                sources[other] = {
                    identity: finding
                    for identity, finding in sources[other].items()
                    if finding is not None
                }
            _require(citation["support"] in sources[other], "Unknown cited support")
            finding = sources[other][citation["support"]]
            if finding.get("proposition") and finding["verdict"] != "unknown":
                supporting.setdefault(finding["proposition"], []).append(finding)
        now = _rebuild(review, run_id, then, supporting)
        previous = {(item.get("invocation"), item["id"]): item for item in then}
        changes = []
        for new in now:
            old = previous.get((new.get("invocation"), new["id"]))
            if (
                old
                and old["verdict"] == new["verdict"]
                and support_identity(old) == support_identity(new)
            ):
                continue
            changes.append(
                {
                    "id": new["id"],
                    "invocation": new.get("invocation"),
                    "then": old["verdict"] if old else None,
                    "now": new["verdict"],
                    "limits": new["limits"],
                }
            )
        result = {
            "then": then,
            "now": now,
            "changes": changes,
            "integrity": {
                "ok": not review.issues,
                "issues": _unique(review.issues),
                "verified_steps": len(review.verified),
            },
            "reexecuted": False,
        }
        ledger.event(
            run_id,
            "judgment_rechecked",
            {
                "rules_version": rules_version,
                "additional": citations,
                "withdrawn": sorted(withdrawn),
                "now": now,
                "changes": changes,
                "integrity": result["integrity"],
            },
        )
        return result
