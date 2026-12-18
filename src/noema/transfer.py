"""Explicit Ledger-backed component transfer and extraction operations.

Imported records remain provenance snapshots. This module never creates a run,
finding, method adoption or reusable cache entry from a transferred record.
"""

from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
import re
from tempfile import mkdtemp
from typing import Iterable

from . import components, reuse
from .compiler import call_mapping, key, program_fingerprint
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
        pinned = components.freeze(component.definition, component.directory)
        if pinned.revision != component.revision or pinned.assets != component.assets:
            raise ContractError(f"Pinned component declaration changed: {component.id}")
        installed[identity] = component
    root = snapshot.get("root")
    if root not in installed:
        raise ContractError(f"Run {run_id} has no pinned root component")
    program = Program(installed[root], installed, snapshot["fingerprint"],
                      tuple(snapshot.get("unresolved", [])), snapshot.get("bindings", {}),
                      snapshot["mappings"])
    expected = program_fingerprint(installed, program.bindings, program.mappings)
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


def _enrich_methods(program: Program, owner: Component, definition: dict,
                    selected: Iterable[dict]) -> None:
    for step in selected:
        if step.get("op") == "call":
            if "method_contract" not in step:
                step["method_contract"] = _open_method_contract(program, owner, step)
        elif step.get("op") == "run":
            if isinstance(step.get("method_contract"), dict):
                continue
            output = step.get("output_contract")
            if output is None:
                raise ContractError(f"Run step {step['id']} requires an output contract to become a method")
            input_contracts = {
                name: owner.inputs[binding["input"]]
                for name, binding in step.get("inputs", {}).items()
                if isinstance(binding, dict) and set(binding) == {"input"}}
            if set(input_contracts) != set(step.get("inputs", {})):
                raise ContractError(f"Run step {step['id']} requires explicit method input contracts")
            step["method_contract"] = {"inputs": input_contracts,
                "outputs": {"result": deepcopy(output)},
                "claims": [claim for claim in owner.definition.get("claims", [])
                           if step["id"] in claim.get("checks", [])],
                "effect": step.get("effect", "external")}
        else:
            raise ContractError(f"Step {step.get('id')} cannot be opened as a method")


def _process_paths(steps, prefix=""):
    for step in steps:
        path = prefix + step["id"]
        yield path, step
        for field in ("body", "default"):
            yield from _process_paths(step.get(field, []), path + "/" + field + "/")
        for field in ("cases", "branches"):
            for label, branch in step.get(field, {}).items():
                yield from _process_paths(branch, path + "/" + label + "/")


def _method_selections(definition, selections):
    """Separate local positions from paths into explicitly called components."""
    steps = list(_process_paths(definition.get("process", [])))
    local, children = [], {}
    for selected in selections:
        matches = [(path, step) for path, step in steps
                   if path == selected or ("/" not in selected and step["id"] == selected)]
        if len(matches) == 1:
            path, step = matches[0]
            if step.get("op") not in {"call", "run"}:
                raise ContractError(f"Step {selected} cannot be opened as a method")
            if step in local:
                raise ContractError(f"Repeated open method {selected}")
            local.append(step)
            continue
        if matches:
            raise ContractError(f"Ambiguous method position {selected}; select its exact path")
        calls = [(path, step) for path, step in steps if step.get("op") == "call"
                 and selected.startswith(path + "/")]
        if not calls:
            raise ContractError(f"Unknown method position {selected}")
        path, _ = max(calls, key=lambda pair: len(pair[0]))
        children.setdefault(path, []).append(selected[len(path) + 1:])
    return local, children


def _unique_methods(definition, selected):
    paths = list(_process_paths(definition.get("process", [])))
    renamed = {id(step): step["id"] + ":extracted:" + digest(path)[7:19]
               for path, step in paths if any(step is candidate for candidate in selected)
               and sum(other["id"] == step["id"] for _, other in paths) > 1}
    if not renamed:
        return

    def expression(value, names):
        if isinstance(value, list):
            return [expression(item, names) for item in value]
        if not isinstance(value, dict) or "literal" in value:
            return deepcopy(value)
        return {field: names.get(item, item) if field in {"step", "environment"}
                and isinstance(item, str) else expression(item, names) for field, item in value.items()}

    def sequence(steps, inherited):
        names = dict(inherited)
        for step in steps:
            before = step["id"]
            for field in ("inputs", "value", "items"):
                if field in step:
                    step[field] = expression(step[field], names)
            if step.get("op") == "repeat":
                body = sequence(step.get("body", []), names)
                for field in ("result", "until"):
                    if field in step:
                        step[field] = expression(step[field], body)
            for field in ("cases", "branches"):
                for label, branch in step.get(field, {}).items():
                    scope = sequence(branch, names)
                    result = step.get("results", {}).get(label, step.get("result"))
                    if result is not None:
                        step.setdefault("results", {})[label] = expression(result, scope)
            if "default" in step:
                scope = sequence(step["default"], names)
                if "result" in step:
                    step["result"] = expression(step["result"], scope)
            step["id"] = renamed.get(id(step), before)
            names[before] = step["id"]
        return names

    names = sequence(definition.get("process", []), {})
    for contract in definition.get("outputs", {}).values():
        contract["binding"] = expression(contract["binding"], names)
    for claim in definition.get("claims", []):
        for field in ("arguments", "result"):
            if field in claim:
                claim[field] = expression(claim[field], names)
        claim["checks"] = [names.get(name, name) for name in claim.get("checks", [])]
    if "required_checks" in definition:
        definition["required_checks"] = [names.get(name, name) for name in definition["required_checks"]]


def _mapped_contract(program, owner, step, target):
    existing = step.get("slot", {}).get("contract")
    if existing:
        return deepcopy(existing)
    contract = _open_method_contract(program, owner, step)
    mapping = call_mapping(program, owner, step)
    for direction in ("inputs", "outputs"):
        contract[direction] = {name: deepcopy(getattr(target, direction)[offered])
                               for name, offered in mapping[direction].items()}
    return contract


def _release_observations(definition):
    """Drop only generated input files whose values and sources were opened."""
    other = {field: value for field, value in definition.items() if field != "materials"}
    references = components.artifact_refs(other)

    def mentions(value, name):
        if isinstance(value, dict):
            return any(mentions(item, name) for item in value.values())
        if isinstance(value, list):
            return any(mentions(item, name) for item in value)
        return value == name

    for name, declaration in list(definition.get("materials", {}).items()):
        if (isinstance(declaration, dict) and set(declaration) == {"path", "digest"}
                and declaration["path"] == name
                and name == "inputs/" + declaration["digest"].removeprefix("sha256:")
                and declaration["digest"] not in references and not mentions(other, name)):
            del definition["materials"][name]


def extract(ledger, *, run: str, invocation: str = "root", open_inputs: Iterable[str] = (),
            open_methods: Iterable[str] = (), title: str | None = None,
            destination: Path | str | None = None) -> dict:
    """Freeze one completed invocation and its recursively selected method closure."""
    if not isinstance(run, str) or not _RUN_ID.fullmatch(run):
        raise ContractError("extract requires an explicit Noema run ID")
    if (not isinstance(invocation, str) or not invocation or invocation.startswith("/")
            or any(part in {"", ".", ".."} for part in invocation.split("/"))):
        raise ContractError("Extraction requires an exact invocation path")
    if isinstance(open_inputs, str) or isinstance(open_methods, str):
        raise ContractError("Open inputs and methods require arrays of names")
    open_inputs, methods = list(open_inputs), list(open_methods)
    if any(not isinstance(name, str) or not name for name in [*open_inputs, *methods]):
        raise ContractError("Open inputs and methods must be nonempty names or paths")
    if len(methods) != len(set(methods)):
        raise ContractError("Open methods must name distinct positions")
    program = _program(ledger, run)
    frames = ledger.frames(run)
    original_frame = frames.get(invocation)
    if (not isinstance(original_frame, dict) or original_frame.get("owner_path") != invocation
            or not original_frame.get("completed")
            or original_frame.get("component") not in program.components):
        raise ContractError(f"Select one actual completed component invocation: {invocation}")
    owner = program.components[original_frame["component"]]
    if len(open_inputs) != len(set(open_inputs)) or set(open_inputs) - owner.inputs.keys():
        raise ContractError("Open inputs must name distinct inputs of the selected invocation")
    choices = ledger.method_choices(program.bindings, frames.get("$methods", {}))
    original = ledger.run(run)
    if destination is None:
        drafts = ledger.root / "drafts"
        drafts.mkdir(exist_ok=True)
        destination = mkdtemp(dir=drafts)
    destination = Path(destination).expanduser().resolve()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ContractError("An extraction destination must be empty")
    destination.mkdir(parents=True, exist_ok=True)
    built, building, baselines = {}, set(), {}
    edges = {identity: {target for edge, target in program.bindings.items()
                        if edge.startswith(identity + ":")} for identity in program.components}

    def reachable(identity, *, reverse=False):
        found, pending = set(), [identity]
        while pending:
            item = pending.pop()
            if item not in found:
                found.add(item)
                pending.extend(({source for source, targets in edges.items() if item in targets}
                                if reverse else edges[item]) - found)
        return found

    def build(current, selections=(), *, selected_owner=False, group=None):
        identity = key(current), tuple(sorted(selections)), selected_owner, group and group["token"]
        if identity in built:
            return built[identity]
        directory = (group["directory"] if group else destination if selected_owner
                     else destination / "dependencies" / digest(identity)[7:])
        cycle = reachable(key(current)) & reachable(key(current), reverse=True)
        if not selections and len(cycle) > 1 and (group is None or key(current) not in group["members"]):
            baseline = tuple(sorted(cycle))
            if not selected_owner and baseline in baselines:
                return baselines[baseline][current.id]
            siblings = current.definition.get("components")
            if (not siblings or len({program.components[item].id for item in cycle}) != len(cycle)
                    or any(program.components[item].definition.get("components") != siblings for item in cycle)):
                raise ContractError("Cyclic dependencies require their original local component declarations")
            local_group = {"members": cycle, "directory": directory,
                           "definitions": {}, "token": digest(identity)}
            for item in sorted(cycle):
                build(program.components[item], selections if item == key(current) else (),
                      selected_owner=selected_owner and item == key(current), group=local_group)
            definition = deepcopy(local_group["definitions"][current.id])
            definition["components"] = local_group["definitions"]
            (directory / "component.json").write_bytes(canonical(definition))
            members = components.package(directory)
            if not selected_owner:
                # Alternate SCC entry points share files, with one ordinary root document per member.
                for member in members.values():
                    name = "component-" + digest(member.id)[7:19] + ".json"
                    (directory / name).write_bytes(canonical(member.definition))
                baselines[baseline] = members
            result = members[current.id]
            built[identity] = result
            return result
        if identity in building:
            raise ContractError("Recursive method paths must consume their remaining named steps")
        building.add(identity)
        definition = deepcopy(current.definition)
        definition.pop("components", None)
        local, descendants = _method_selections(definition, selections)
        selected_ids = {step["id"] for step in local}
        dependencies = {}

        def dependency(alias, target, opened=()):
            if group and target in group["members"] and not opened:
                dependencies[alias] = "#" + program.components[target].id
                return alias
            if target == key(current) and not opened and not selections:
                return "self"
            child = build(program.components[target], opened)
            document = Path(child.directory) / "component.json"
            if components.load(document).id != child.id:
                document = document.with_name("component-" + digest(child.id)[7:19] + ".json")
            reference = Path(os.path.relpath(document, directory)).as_posix()
            if alias in dependencies and dependencies[alias] != reference:
                alias = alias + ":" + digest([target, opened])[7:19]
            dependencies[alias] = reference
            return alias

        for alias in current.definition.get("dependencies", {}):
            target = program.bindings.get(key(current) + ":" + alias)
            if target is None:
                raise ContractError(f"Missing pinned dependency {alias}")
            dependency(alias, target)
        for _, step in _process_paths(definition.get("process", [])):
            for contract in (step.get("slot", {}).get("contract", {}), step.get("method_contract", {})):
                source = contract.get("original")
                if not isinstance(source, dict) or "revision" not in source:
                    continue
                source_id = source.get("id", source.get("component"))
                source_key = str(source_id) + "@" + source["revision"]
                if source_key not in program.components:
                    raise ContractError(f"Missing pinned original method {source_id}")
                alias = dependency(step["id"] + ":original", source_key)
                if "mapping" in source or source.get("op") == "call":
                    if "component" not in source:
                        source.pop("id", None)
                    source.pop("revision")
                    source.update(op="call", component=alias)
                else:
                    contract["original"] = alias
        coverage_entries = definition.get("coverage", [])
        if isinstance(coverage_entries, dict):
            coverage_entries = coverage_entries.get("members", [])
        for entry in coverage_entries:
            if "revision" not in entry:
                continue
            member_key = entry["component"] + "@" + entry["revision"]
            if member_key not in program.components:
                raise ContractError(f"Missing pinned covered member {entry['component']}")
            entry["component"] = dependency("coverage:" + digest(member_key)[7:19], member_key)
            entry.pop("revision")
        for path, step in _process_paths(definition.get("process", [])):
            if step.get("op") != "call":
                continue
            edge = key(current) + ":$method:" + step["id"]
            dynamic = edge in program.bindings
            alias = step.get("component")
            target = program.bindings.get(edge if dynamic else key(current) + ":" + str(alias))
            if target is None:
                if path in descendants:
                    raise ContractError(f"No selected implementation at {path}")
                continue
            selected = program.components[target]
            if dynamic:
                if edge not in choices:
                    raise ContractError(f"A selected method has no recorded choice: {path}")
                step["conditions"] = list(dict.fromkeys([
                    *step.get("conditions", []), *choices[edge].get("conditions", []),
                ]))
            if dynamic or step["id"] in selected_ids:
                step["method_contract"] = _mapped_contract(program, current, step, selected)
            if dynamic or step.get("mapping"):
                step["mapping"] = call_mapping(program, current, step)
            if not isinstance(alias, str) or alias == "self" or alias.startswith("#") or dynamic:
                alias = step["id"] + ":implementation"
            step["component"] = dependency(alias, target, descendants.get(path, ()))
        if dependencies or "dependencies" in definition:
            definition["dependencies"] = dependencies
        if selected_owner:
            for name, contract in definition.get("inputs", {}).items():
                if name in original_frame["inputs"]:
                    contract["default"] = deepcopy(original_frame["inputs"][name])
                    source = original_frame.get("input_sources", {}).get(name, {})
                    contract["default_source"] = {field: deepcopy(value) for field, value in source.items()
                                                  if field not in {"contract", "generated_source"}}
                    if original["simulation"]:
                        contract["default_source"]["simulation"] = True
            controls = original_frame.get("control_conditions", [])
            if controls:
                definition["conditions"] = list(dict.fromkeys([
                    *definition.get("conditions", []), *controls,
                ]))
        _enrich_methods(program, current, definition, local)
        _unique_methods(definition, local)
        if selected_owner or local:
            definition = reuse.extract(definition, open_inputs=open_inputs if selected_owner else (),
                open_methods=[step["id"] for step in local], title=title if selected_owner else None)
        _release_observations(definition)
        needed = components.freeze(definition, current.directory).assets
        directory.mkdir(parents=True, exist_ok=True)
        for name, expected in needed.items():
            source = Path(current.directory) / name
            raw = source.read_bytes()
            if current.assets.get(name) != expected or digest(raw) != expected:
                raise ContractError(f"Pinned source changed while extracting: {name}")
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() != raw:
                raise ContractError(f"Conflicting extracted file: {name}")
            target.write_bytes(raw)
        references = set()
        for contract in definition.get("inputs", {}).values():
            references.update(components.artifact_refs(contract.get("default")))
            references.update(components.artifact_refs(contract.get("default_source")))
        for reference in sorted(references - set(needed.values())):
            name = "inputs/" + reference.removeprefix("sha256:")
            materials = definition.setdefault("materials", {})
            if name in materials or name in needed:
                raise ContractError(f"Retained input conflicts with a declared file: {name}")
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(ledger.get(reference))
            materials[name] = {"path": name, "digest": reference}
        if group:
            group["definitions"][current.id] = definition
            result = components.freeze(definition, directory)
        else:
            (directory / "component.json").write_bytes(canonical(definition))
            result = components.load(directory)
        building.remove(identity)
        built[identity] = result
        return result

    component = build(owner, methods, selected_owner=True)
    return {"definition": component.definition, "directory": component.directory,
            "id": component.id, "revision": component.revision,
            "source_run": run, "source_component": key(owner), "source_invocation": invocation,
            "open_inputs": open_inputs,
            "open_methods": methods,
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
