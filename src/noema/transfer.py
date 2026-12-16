"""Explicit Ledger-backed component transfer and extraction operations.

Imported records remain provenance snapshots. This module never creates a run,
finding, method adoption or reusable cache entry from a transferred record.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
from tempfile import mkdtemp
from typing import Iterable

from . import components, reuse
from .compiler import key
from .model import Component, ContractError, Program, canonical, digest
from . import coverage


_RUN_ID = re.compile(r"urn:noema:run:[0-9a-f]{32}")


def _program(ledger, run_id: str) -> Program:
    frames = ledger.frames(run_id)
    snapshot = frames.get("$program")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("components"), dict):
        raise ContractError(f"Run {run_id} has no pinned program snapshot")
    installed = {}
    for identity, record in snapshot["components"].items():
        component = Component(**record)
        if identity != key(component):
            raise ContractError(f"Pinned component key mismatch in {run_id}")
        for name, expected in component.assets.items():
            path = Path(component.directory) / name
            if not path.is_file() or digest(path.read_bytes()) != expected:
                raise ContractError(f"Pinned component asset changed: {name}")
        installed[identity] = component
    root = snapshot.get("root")
    if root not in installed:
        raise ContractError(f"Run {run_id} has no pinned root component")
    program = Program(installed[root], installed, snapshot["fingerprint"],
                      tuple(snapshot.get("unresolved", [])), snapshot.get("bindings", {}))
    expected = digest({"components": sorted(installed), "bindings": program.bindings, "compiler": 1})
    if program.fingerprint != expected:
        raise ContractError(f"Pinned program fingerprint mismatch in {run_id}")
    return program


def _run_record(ledger, run_id: str) -> tuple[dict, dict[str, bytes]]:
    run = ledger.run(run_id)
    if not run:
        raise KeyError(run_id)
    frames = ledger.frames(run_id)
    record = {
        "format": "noema.run-record/1",
        "source_project": str(ledger.root.parent),
        "run": run,
        "events": ledger.events(run_id),
        "questions": ledger.questions(run_id, pending_only=False),
        "findings": ledger.findings(run_id),
        "artifacts": [dict(row) for row in ledger.artifacts(run_id)],
        "frames": frames,
    }
    references = components.artifact_refs(record)
    # The pinned program snapshot is itself a content-addressed ledger record.
    references.update(components.artifact_refs(frames.get("$program", {})))
    objects = {reference: ledger.get(reference) for reference in sorted(references)}
    for frame in frames.values():
        if isinstance(frame, dict) and {"root", "components", "fingerprint", "bindings"} <= frame.keys():
            raw = canonical(frame)
            objects[digest(raw)] = raw
    return record, objects


def export_bundle(ledger, *, destination: Path | str, runs: Iterable[str] = (),
                  items: Iterable[Component | Program | dict | str] = (),
                  libraries: Iterable[Path | str] = ()) -> dict:
    """Export explicitly selected Ledger runs plus exact component roots.

    Every selected run contributes its pinned Program, events, questions, findings,
    artifact references and execution frames. The frame paths remain provenance only.
    """
    run_ids = list(runs)
    if len(run_ids) != len(set(run_ids)) or any(not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id)
                                                for run_id in run_ids):
        raise ContractError("runs must be distinct explicit Noema run IDs")
    roots = list(items)
    records, objects, programs = [], {}, []
    pending, visited = list(reversed(run_ids)), set()
    with ledger.atomic():
        while pending:
            run_id = pending.pop()
            if run_id in visited:
                continue
            visited.add(run_id)
            program = _program(ledger, run_id)
            programs.append(program)
            record, run_objects = _run_record(ledger, run_id)
            records.append(record)
            prior = record["run"].get("base")
            if prior:
                pending.append(prior)
            for event in record["events"]:
                if event["kind"] == "reused" and event["detail"].get("source_run"):
                    pending.append(event["detail"]["source_run"])
            for reference, raw in run_objects.items():
                existing = objects.get(reference)
                if existing is not None and existing != raw:
                    raise ContractError(f"Conflicting content for {reference}")
                objects[reference] = raw
    roots.extend(programs)
    if not roots:
        raise ContractError("Select at least one component or run to export")
    manifest = components.export_bundle(roots, destination, libraries=list(libraries),
                                        runs=records, artifacts=objects)
    return {**manifest, "selected_runs": run_ids, "provenance_runs": sorted(visited - set(run_ids))}


def import_bundle(ledger, *, bundle: Path | str, library_path: Path | str | None = None) -> dict:
    """Verify and stage a bundle under the receiving Ledger without activating evidence."""
    bundle = Path(bundle).expanduser().resolve()
    if library_path is None:
        library_path = ledger.root / "imports" / digest(str(bundle))[7:]
    library_path = Path(library_path).expanduser().resolve()
    result = components.import_bundle(bundle, library_path)
    programs = []
    for item in result["run_records"]:
        raw = Path(item["path"]).read_bytes()
        if digest(raw) != item["ref"]:
            raise ContractError("Imported run record changed after bundle verification")
        record = item["record"]
        if record.get("format") != "noema.run-record/1":
            raise ContractError("Unsupported transferred run record")
        snapshot = deepcopy(record.get("frames", {}).get("$program"))
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("components"), dict):
            raise ContractError("Transferred run has no pinned program")
        for identity, declaration in snapshot["components"].items():
            selected = components.resolve({"id": declaration["id"], "revision": declaration["revision"]},
                                          [library_path])
            if (identity != key(selected) or declaration["definition"] != selected.definition
                    or declaration["assets"] != selected.assets):
                raise ContractError("Transferred program declaration differs from its pinned component")
            declaration["directory"] = selected.directory
        programs.append({"run": record["run"]["id"], "source_record": item["ref"],
                         "program": snapshot})
    for reference, item in result["objects"].items():
        raw = Path(item["path"]).read_bytes()
        if digest(raw) != reference or len(raw) != item["size"]:
            raise ContractError(f"Imported object changed after bundle verification: {reference}")
    return {"format": result["format"], "library": str(library_path),
            "components": result["components"], "run_records": result["run_records"],
            "objects": result["objects"], "programs": programs, "active_evidence": False}


def _open_method_contract(program: Program, owner: Component, step: dict) -> dict:
    alias = step.get("component")
    if not isinstance(alias, str):
        if isinstance(step.get("slot"), dict) and isinstance(step["slot"].get("contract"), dict):
            return deepcopy(step["slot"]["contract"])
        raise ContractError(f"Method step {step.get('id')} has no selected component")
    target_key = program.bindings.get(key(owner) + ":" + alias)
    if target_key is None and alias == "self":
        target_key = key(owner)
    target = program.components.get(target_key)
    if target is None:
        raise ContractError(f"Method step {step.get('id')} has no pinned selected component")
    effect_levels = {level: value for value, level in coverage.EFFECT_LEVELS.items()}
    effect = effect_levels.get(coverage.effect(target), "external")
    return {"inputs": deepcopy(target.inputs), "outputs": deepcopy(target.outputs),
            "claims": deepcopy(target.definition.get("claims", [])),
            "effect": effect}


def _enrich_methods(program: Program, definition: dict, selections: Iterable[str | int]) -> None:
    steps = list(reuse._steps(definition.get("process", [])))
    for selected in selections:
        if type(selected) is int:
            if selected < 0 or selected >= len(steps):
                raise ContractError(f"Unknown method position {selected}")
            step = steps[selected]
        elif isinstance(selected, str):
            matches = [step for step in steps if step.get("id") == selected]
            if len(matches) != 1:
                raise ContractError(f"Expected one method step named {selected}")
            step = matches[0]
        else:
            raise ContractError("Open methods must be names or zero-based positions")
        if step.get("op") == "call":
            if "method_contract" not in step:
                step["method_contract"] = _open_method_contract(program, program.root, step)
        elif step.get("op") == "run":
            if isinstance(step.get("method_contract"), dict):
                continue
            output = step.get("output_contract")
            if output is None:
                raise ContractError(f"Run step {step['id']} requires an output contract to become a method")
            input_contracts = {
                name: program.root.inputs[binding["input"]]
                for name, binding in step.get("inputs", {}).items()
                if isinstance(binding, dict) and set(binding) == {"input"}}
            if set(input_contracts) != set(step.get("inputs", {})):
                raise ContractError(f"Run step {step['id']} requires explicit method input contracts")
            step["method_contract"] = {"inputs": input_contracts,
                "outputs": {"result": deepcopy(output)},
                "claims": [claim for claim in program.root.definition.get("claims", [])
                           if step["id"] in claim.get("checks", [])],
                "effect": step.get("effect", "external")}
        else:
            raise ContractError(f"Step {step.get('id')} cannot be opened as a method")


def extract(ledger, *, run: str, open_inputs: Iterable[str] = (),
            open_methods: Iterable[str | int] = (), title: str | None = None,
            destination: Path | str | None = None) -> dict:
    """Extract from the exact Program pinned to a run, never from inferred providers."""
    if not isinstance(run, str) or not _RUN_ID.fullmatch(run):
        raise ContractError("extract requires an explicit Noema run ID")
    open_inputs, methods = list(open_inputs), list(open_methods)
    program = _program(ledger, run)
    definition = deepcopy(program.root.definition)
    frames = ledger.frames(run)
    choices = ledger.method_choices(program.bindings, frames.get("$methods", {}))
    for step in reuse._steps(definition.get("process", [])):
        edge = key(program.root) + ":$method:" + step["id"]
        if step.get("op") != "call" or edge not in program.bindings:
            continue
        selected = program.components[program.bindings[edge]]
        step["method_contract"] = _open_method_contract(program, program.root, step)
        alias = step["id"] + ":implementation"
        reference = {"id": selected.id, "revision": selected.revision}
        dependencies = definition.setdefault("dependencies", {})
        if alias in dependencies and dependencies[alias] != reference:
            raise ContractError(f"A selected method conflicts with dependency {alias}")
        dependencies[alias] = reference
        step["component"] = alias
        if edge not in choices:
            raise ContractError(f"A selected method has no recorded choice: {step['id']}")
        step["conditions"] = list(dict.fromkeys([
            *step.get("conditions", []), *choices[edge].get("conditions", []),
        ]))
    # Pin values from this execution as defaults, retaining explicitly opened
    # positions for the caller. The source record itself remains unmodified.
    original_frame = frames.get("root", {})
    original = ledger.run(run)
    actual_inputs = original_frame.get("inputs", original["inputs"])
    for name, contract in definition.get("inputs", {}).items():
        if name in actual_inputs:
            contract["default"] = deepcopy(actual_inputs[name])
            source = original_frame.get("input_sources", {}).get(name, {})
            contract["default_source"] = {k: deepcopy(v) for k, v in source.items()
                                          if k not in {"contract", "generated_source"}}
            if original["simulation"]:
                contract["default_source"]["simulation"] = True
    _enrich_methods(program, definition, methods)
    result = reuse.extract(definition, open_inputs=open_inputs, open_methods=methods, title=title)
    component = components.freeze(result, program.root.directory)
    # Collect only retained defaults. Open ports must not export their observations.
    references = set()
    for contract in result.get("inputs", {}).values():
        references.update(components.artifact_refs(contract.get("default")))
    retained = {}
    for reference in sorted(references - set(component.assets.values())):
        name = "inputs/" + reference.removeprefix("sha256:")
        materials = result.setdefault("materials", {})
        if name in materials or name in component.assets:
            raise ContractError(f"Retained input conflicts with a declared file: {name}")
        retained[name] = ledger.get(reference)
        materials[name] = {"path": name, "digest": reference}
    if retained and destination is None:
        drafts = ledger.root / "drafts"
        drafts.mkdir(exist_ok=True)
        destination = mkdtemp(dir=drafts)
    if destination is not None:
        destination = Path(destination).expanduser().resolve()
        if destination.exists() and any(destination.iterdir()):
            raise ContractError("An extraction destination must be empty")
        destination.mkdir(parents=True, exist_ok=True)
        for name, expected in component.assets.items():
            source = Path(component.directory) / name
            raw = source.read_bytes()
            if digest(raw) != expected:
                raise ContractError(f"Pinned source changed while extracting: {name}")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        for name, raw in retained.items():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        (destination / "component.json").write_bytes(canonical(result))
        component = components.load(destination)
    return {"definition": component.definition, "directory": component.directory,
            "id": component.id, "revision": component.revision,
            "source_run": run, "source_component": key(program.root),
            "open_inputs": open_inputs,
            "open_methods": [step if isinstance(step, str) else int(step) for step in methods],
            "published": False, "activated": False}


def operate(ledger, config: dict, operation: str, arguments: dict) -> dict:
    """Route the four transfer operations for an application adapter."""
    args = deepcopy(arguments)
    if operation == "extract":
        return extract(ledger, **args)
    if operation == "export_bundle":
        args.setdefault("libraries", config.get("libraries", []))
        return export_bundle(ledger, **args)
    if operation == "import_bundle":
        return import_bundle(ledger, **args)
    if operation == "deliver":
        selected = components.resolve(args.pop("component"), config.get("libraries", []))
        return components.delivery(selected, libraries=config.get("libraries", []), **args)
    raise ContractError(f"Unknown transfer operation {operation}")
