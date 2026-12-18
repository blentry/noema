"""Application operations shared by MCP and the command line."""

from __future__ import annotations

from copy import deepcopy
from contextlib import nullcontext
import base64
import json
import os
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import (components, delivery_records, evidence, impact, interface, knowledge_index,
               reports, reuse, transfer, withdrawals)
from .compiler import compile_component, key, program_fingerprint, select_method, typed_ir, validate_value
from .executor import Execution
from .ledger import Ledger
from .model import Component, ContractError, Program, canonical, digest, select


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + str(uuid4()))
    temporary.write_bytes(canonical(value))
    os.replace(temporary, path)


def _project(project_root):
    if not isinstance(project_root, (str, Path)):
        raise ContractError("project_root must name an existing engineering directory")
    root = Path(project_root).expanduser().resolve()
    if not root.is_dir():
        raise ContractError("project_root must be an existing engineering directory")
    path = root / ".noema" / "project.json"
    config = json.loads(path.read_bytes()) if path.exists() else {
        "format": "noema.project/1", "id": str(uuid4()), "enabled": False,
        "libraries": [], "workspace": str(root.parent),
    }
    if not isinstance(config, dict) or config.get("format") != "noema.project/1":
        raise ContractError("The engineering directory requires the current project format")
    interface.validate("open_project", {name: config[name] for name in
                       ("enabled", "libraries", "workspace") if name in config})
    if not isinstance(config.get("id"), str) or not {"enabled", "libraries", "workspace"} <= config.keys():
        raise ContractError("The project configuration is incomplete")
    if not path.exists():
        _write(path, config)
    return Ledger(root, config["workspace"]), config


def _guidance(root, enabled):
    path = root / "AGENTS.md"
    text = path.read_bytes() if path.is_file() else b""
    begin, end = b"<!-- noema:begin -->", b"<!-- noema:end -->"
    if text.count(begin) != text.count(end) or text.count(begin) > 1:
        raise ContractError("Ambiguous Noema block in AGENTS.md")
    if begin in text:
        start, finish = text.index(begin), text.index(end) + len(end)
        if finish < start:
            raise ContractError("Invalid Noema block in AGENTS.md")
        text = text[:start] + text[finish:]
    if enabled:
        text += (b"\n" if text and not text.endswith(b"\n") else b"") + begin + b"\n" + (
            b"Use Noema for recorded engineering work. Select an explicit component and preserve "
            b"the scope of its evidence.\n") + end
    reports._atomic(path, text)


def _index_run(ledger, config, result):
    if not config["enabled"]:
        return
    card = reports.for_run(ledger.root.parent, result["run"])
    if card is None:
        return
    record_path = ledger.root.parent / card["record"]
    record = json.loads(record_path.read_bytes())
    program = record.get("program") or {}
    root = program.get("components", {}).get(program.get("root"), {}).get("definition", {})
    knowledge_index.store(config["workspace"], {
        "id": digest([str(ledger.root.parent), result["run"]]),
        "project": str(ledger.root.parent), "kind": "run", "path": str(record_path),
        "title": card["component"], "run": card["run"], "status": card["status"],
        "revision": card["revision"], "recorded_at": card["recorded_at"],
        "concepts": sorted({value["concept"] for value in root.get("outputs", {}).values()}),
        "relations": sorted({claim["relation"] for claim in record["judgments"] if claim.get("relation")}),
    }, enabled=True)


def _publish_result(ledger, config, result):
    reports.write(ledger, result)
    _index_run(ledger, config, result)


def _contains_identity(value, identities):
    if isinstance(value, str):
        return value if value in identities else None
    if isinstance(value, dict):
        for key, item in value.items():
            if key in identities:
                return key
            found = _contains_identity(item, identities)
            if found is not None:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _contains_identity(item, identities)
            if found is not None:
                return found
    return None


def _withdrawal_error(identities, value):
    identity = _contains_identity(value, identities)
    if identity is not None:
        raise ContractError(f"New work depends on withdrawn identity {identity}")


def open_project(project_root: str, *, enabled: bool | None = None,
                 libraries: list[str] | None = None, workspace: str | None = None) -> dict:
    interface.validate("open_project", {"enabled": enabled, "libraries": libraries, "workspace": workspace})
    ledger, config = _project(project_root)
    root = ledger.root.parent
    was_enabled, previous_workspace = config["enabled"], config["workspace"]
    if enabled is not None:
        _guidance(root, enabled)
        config["enabled"] = enabled
    if libraries is not None:
        config["libraries"] = [str(Path(p).expanduser().resolve()) for p in libraries]
    if workspace is not None:
        config["workspace"] = str(Path(workspace).expanduser().resolve())
    if previous_workspace != config["workspace"] or (was_enabled and not config["enabled"]):
        knowledge_index.store(previous_workspace, {"project": str(root)}, enabled=False)
    _write(ledger.root / "project.json", config)
    if config["enabled"] and (not was_enabled or previous_workspace != config["workspace"]):
        with ledger.connection() as db:
            runs = [row["id"] for row in db.execute("SELECT id FROM runs ORDER BY created_at")]
        for run_id in runs:
            _index_run(ledger, config, {"run": run_id})
    return {"project": str(root), **config, "recent": reports.recent(root),
            "reports_dir": str(ledger.root / "reports")}


def discover(project_root: str, *, query: str | None = None, concept: str | None = None,
             relation: str | None = None, libraries: list[str] | None = None,
             offset: int = 0, limit: int = 20) -> dict:
    interface.validate("discover", {"query": query, "concept": concept, "relation": relation,
                                    "libraries": libraries, "offset": offset, "limit": limit})
    _, config = _project(project_root)
    found = components.discover(
        libraries if libraries is not None else config["libraries"],
        query=query, concept=concept, relation=relation, offset=offset, limit=limit)
    leads = knowledge_index.search(config["workspace"], query=query, concept=concept,
                                   relation=relation, offset=offset, limit=limit)
    return {"components": found["items"], "leads": leads["items"],
            "pages": {"components": {k: v for k, v in found.items() if k != "items"},
                      "leads": {k: v for k, v in leads.items() if k != "items"}},
            "selection_required": True}


def _snapshot(ledger, program):
    records = {}
    for identity, component in program.components.items():
        directory = ledger.root / "packages" / component.revision.removeprefix("sha256:")
        directory.mkdir(parents=True, exist_ok=True)
        for name, expected in component.assets.items():
            data = (Path(component.directory) / name).read_bytes()
            if digest(data) != expected:
                raise ContractError(f"Component material changed: {name}")
            ledger.put(data)
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() != data:
                raise ContractError(f"Conflicting pinned material: {name}")
            target.write_bytes(data)
        records[identity] = {"id": component.id, "revision": component.revision,
            "definition": component.definition, "directory": str(directory), "assets": component.assets}
    return {"root": key(program.root), "components": records, "fingerprint": program.fingerprint,
            "bindings": program.bindings, "mappings": program.mappings,
            "unresolved": list(program.unresolved)}


def _restore(value):
    installed = {identity: Component(**record) for identity, record in value["components"].items()}
    for identity, component in installed.items():
        if identity != key(component):
            raise ContractError("Pinned component identity does not match its program key")
        for name, expected in component.assets.items():
            if digest((Path(component.directory) / name).read_bytes()) != expected:
                raise ContractError(f"Pinned component material changed: {name}")
        pinned = components.freeze(component.definition, component.directory)
        if pinned.revision != component.revision or pinned.assets != component.assets:
            raise ContractError(f"Pinned component declaration changed: {component.id}")
    if value["fingerprint"] != program_fingerprint(installed, value["bindings"], value["mappings"]):
        raise ContractError("Pinned program fingerprint does not match its declared closure")
    return Program(installed[value["root"]], installed, value["fingerprint"],
                   tuple(value.get("unresolved", [])), value["bindings"], value["mappings"])


def _inputs(ledger, value, *, persist=True):
    if (isinstance(value, dict) and "file" in value
            and set(value) <= {"file", "media_type", "encoding"}):
        path = Path(value["file"])
        path = path if path.is_absolute() else ledger.root.parent / path
        data = path.read_bytes()
        ref = ledger.put(data, value.get("media_type", "application/octet-stream")) if persist else digest(data)
        if value.get("encoding") == "json":
            return json.loads(data)
        return {"artifact": ref}
    if isinstance(value, dict):
        return {name: _inputs(ledger, item, persist=persist) for name, item in value.items()}
    if isinstance(value, list):
        return [_inputs(ledger, item, persist=persist) for item in value]
    return value


def _serialized(function):
    @wraps(function)
    def call(project_root, **parameters):
        import fcntl
        interface.validate(function.__name__, parameters)
        detail = parameters.pop("detail", False)
        ledger, _ = _project(project_root)
        with (ledger.root / "execution.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                result = function(project_root, **parameters)
                return result if detail or result.get("status") == "preview" else reports.compact(result)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    return call


def _preflight_method(program, frames, question, value, libraries):
    path = question["detail"].get("step", "")
    frame_path, separator, local = path.rpartition("/")
    frame = frames.get(frame_path)
    if not separator or not isinstance(frame, dict):
        raise ContractError("The method question has no pinned execution frame")
    owner = program.components.get(frame.get("component"))
    if owner is None:
        # Branch frames carry their enclosing component's identity through the
        # nearest component frame, while lexical_steps fixes the exact branch.
        parent = frame_path
        while owner is None and "/" in parent:
            parent = parent.rpartition("/")[0]
            owner = program.components.get(frames.get(parent, {}).get("component"))
    if owner is None:
        raise ContractError("The method question has no pinned owning component")
    candidates = [step for step in frame.get("lexical_steps", []) if step.get("id") == local]
    if len(candidates) != 1 or candidates[0].get("op") != "call":
        raise ContractError("The method question does not name one declared method position")
    mapping = value.get("mapping") if isinstance(value, dict) else None
    reference = value.get("component", value) if isinstance(value, dict) else value
    return select_method(program, owner, candidates[0], reference, mapping=mapping, libraries=libraries)


def _resume_answers(program, frames, questions, answers, libraries):
    """Validate one immutable answer set before preview or durable continuation."""
    proposed = {}
    for answer in answers:
        question = questions.get(answer["question"])
        if question is None:
            raise ContractError("The answer does not belong to this execution")
        if bool("value" in answer) == bool("unable" in answer):
            raise ContractError("An answer supplies either a value or a reason it is unavailable")
        if not all(isinstance(answer.get(name), str) and answer[name].strip()
                   for name in ("source", "basis")):
            raise ContractError("An answer requires its actual source and basis")
        supplied = {name: value for name, value in answer.items() if name != "question"}
        fixed = proposed.get(answer["question"], question.get("answer"))
        if fixed is not None and canonical(fixed) != canonical(supplied):
            raise ContractError(f"Answer to {answer['question']} is immutable")
        if "value" in answer:
            validate_value(question["detail"]["contract"], answer["value"])
            if question["detail"].get("kind") == "method":
                program = _preflight_method(program, frames, question, answer["value"], libraries)
        proposed[answer["question"]] = supplied
    return {question["key"]: proposed.get(identity, question.get("answer"))
            for identity, question in questions.items()
            if identity in proposed or question.get("answer") is not None}


def _drive(ledger, config, request, payload, active, paths):
    frames = ledger.frames(active["id"])
    program = _restore(frames["$program"])
    context = frames["$context"]
    if active["status"] == "completed":
        result = deepcopy(active["detail"])
    else:
        result = Execution(ledger, program, active, limits=context["limits"], sources=context["sources"],
                           libraries=paths, pin=lambda selected: _snapshot(ledger, selected)).drive(context["inputs"])
    result.update(request=request, component=program.root.id, revision=program.root.revision,
                  recorded_at=ledger.run(active["id"])["updated_at"], **reports.paths(request))
    ledger.receipt(request, payload, result)
    _publish_result(ledger, config, result)
    return result


@_serialized
def advance(project_root: str, *, request: str, action: str = "start", component=None,
            definition: dict | None = None, inputs: dict | None = None, sources: dict | None = None,
            run: str | None = None, base: str | None = None, change: dict | None = None,
            answers: list[dict] | None = None, limits: dict | None = None, mode: str = "run",
            libraries: list[str] | None = None, simulation: bool = False, detail: bool = False) -> dict:
    scratch = TemporaryDirectory(prefix="noema-preview-") if mode == "preview" else nullcontext(None)
    with scratch as directory:
        return _advance(project_root, request=request, action=action, component=component,
            definition=definition, inputs=inputs, sources=sources, run=run, base=base,
            change=change, answers=answers, limits=limits, mode=mode, libraries=libraries,
            simulation=simulation, preview_directory=directory)


def _advance(project_root, *, request, action, component, definition, inputs, sources, run,
             base, change, answers, limits, mode, libraries, simulation, preview_directory):
    if action not in {"start", "resume", "revise"} or mode not in {"run", "preview"}:
        raise ContractError("Choose start, resume or revise and run or preview")
    if action == "start" and (run is not None or base is not None or change is not None or answers):
        raise ContractError("Start requires a selected process and initial inputs")
    if action in {"resume", "revise"} and (run is None) == (base is None):
        raise ContractError("Select exactly one prior run")
    if action != "resume" and answers:
        raise ContractError("Answers belong to a pending question on a resumed run")
    if not isinstance(request, str) or not request.strip():
        raise ContractError("A work request requires a nonempty identity")
    ledger, config = _project(project_root)
    payload = {"action": action, "component": component, "definition": definition,
               "inputs": inputs, "sources": sources, "base": base, "run": run, "change": change,
               "answers": answers or [], "limits": limits or {}, "simulation": simulation,
               "libraries": libraries, "mode": mode}
    previous = ledger.request(request, payload)
    if previous is not None:
        _publish_result(ledger, config, previous)
        return previous
    paths = libraries if libraries is not None else config["libraries"]
    bound_run = ledger.request_run(request, payload)
    if bound_run is not None:
        return _drive(ledger, config, request, payload, ledger.run(bound_run), paths)
    actual_sources, prior = deepcopy(sources or {}), None
    if action in {"resume", "revise"}:
        prior = ledger.run(run or base)
        if not prior:
            raise ContractError("The selected run does not exist")
        frames = ledger.frames(prior["id"])
        program = _restore(frames["$program"])
        context = frames["$context"]
        actual_inputs = deepcopy(context["inputs"])
        actual_sources = {**context.get("sources", {}), **actual_sources}
        limits = {**context.get("limits", {}), **(limits or {})}
        simulation = bool(prior["simulation"])
        if action == "resume" and (definition is not None or component is not None or inputs or change or sources):
            raise ContractError("Resuming preserves the pinned process and inputs")
        if action == "revise":
            inherited = frames.get("root", {})
            for name, value in inherited.get("inputs", {}).items():
                if name not in actual_inputs and name not in (inputs or {}):
                    contract = program.root.inputs.get(name, {})
                    if "default" not in contract:
                        actual_inputs[name] = deepcopy(value)
                        actual_sources.setdefault(name, deepcopy(inherited["input_sources"][name]))
            actual_inputs.update(inputs or {})
            if change and "append" in change:
                if component is not None or definition is not None or set(change) - {"inputs", "append"}:
                    raise ContractError("Append extends one fixed process and accepts only added declarations and inputs")
                extended = reuse.append(program.root.definition, change["append"])
                destination = Path(preview_directory) if preview_directory is not None else \
                    ledger.root / "drafts" / digest(payload)[7:]
                selected = components.extend(program.root, extended, ledger.root.parent, destination)
                program = compile_component(selected, paths, pinned=program.components)
                actual_inputs.update(change.get("inputs", {}))
            else:
                actual_inputs.update((change or {}).get("inputs", change or {}))
    else:
        actual_inputs = inputs or {}
    if action == "start" or definition is not None or component is not None:
        if (definition is None) == (component is None):
            raise ContractError("Select exactly one component or inline definition")
        selected = components.freeze(definition, project_root) if definition is not None \
            else components.resolve(component, paths)
        program = compile_component(selected, paths)
    actual_inputs = _inputs(ledger, actual_inputs, persist=mode != "preview")
    if set(actual_sources) - set(program.root.inputs):
        raise ContractError("Input sources must name a declared input")
    for name, source in actual_sources.items():
        if source.get("simulation") is True and not simulation:
            raise ContractError(f"A simulated source cannot supply a physical run: {name}")
    preview_questions = {}
    if action == "resume":
        allowed = {question["id"]: question for question in ledger.questions(prior["id"], pending_only=False)}
        preview_questions = _resume_answers(program, frames, allowed, answers or [], paths)
    active_withdrawals = set(withdrawals.active(ledger))
    if active_withdrawals and mode != "preview":
        _withdrawal_error(active_withdrawals, answers or [])
        _withdrawal_error(active_withdrawals, preview_questions)
        _withdrawal_error(active_withdrawals,
                           {"component": program.root.id, "revision": program.root.revision})
    if mode == "preview":
        return Execution(None, program, {"id": "preview", "simulation": simulation},
                         limits=limits, sources=actual_sources, libraries=paths,
                         preview=True, frames=frames if action == "resume" else {},
                         answers=preview_questions).preview(actual_inputs)
    if action == "resume":
        active = prior
        with ledger.atomic():
            ledger.request_run(request, payload, active["id"])
            for answer in answers or []:
                ledger.answer(answer["question"], {k: v for k, v in answer.items() if k != "question"})
            if limits != context.get("limits", {}):
                ledger.save_frame(active["id"], "$context", {**context, "limits": limits})
                ledger.event(active["id"], "limits_changed", {"before": context.get("limits", {}),
                                                              "after": limits})
    else:
        with ledger.atomic():
            active = ledger.start(program, actual_inputs, base=prior["id"] if prior else None,
                                  simulation=simulation)
            snapshot = _snapshot(ledger, program)
            ledger.save_frame(active["id"], "$program", snapshot)
            origins = {edge: origin for edge, origin in frames.get("$methods", {}).items()
                       if edge in program.bindings} if prior else {}
            if origins:
                ledger.save_frame(active["id"], "$methods", origins)
            ledger.save_frame(active["id"], "$context", {
                "inputs": actual_inputs, "sources": actual_sources, "limits": limits or {}})
            ledger.event(active["id"], "program_pinned", {"fingerprint": program.fingerprint,
                "method_origins": origins,
                "record": ledger.put(canonical(snapshot)), "sources_digest": digest(actual_sources)})
            ledger.request_run(request, payload, active["id"])
    return _drive(ledger, config, request, payload, active, paths)


def inspect(project_root: str, *, run: str | None = None, component=None,
            libraries: list[str] | None = None, current: bool = False,
            pointer: str | None = None, offset: int = 0, limit: int | None = None,
            operation: str | None = None) -> dict:
    interface.validate("inspect", {"run": run, "component": component, "libraries": libraries,
                                  "current": current, "pointer": pointer,
                                  "offset": offset, "limit": limit, "operation": operation})
    if operation is not None:
        if run is not None or component is not None or libraries is not None or current or pointer is not None or offset or limit is not None:
            raise ContractError("Operation inspection cannot also select a run")
        return interface.describe(operation)
    if (run is None) == (component is None):
        raise ContractError("Select exactly one run or component for inspection")
    if offset and limit is None:
        raise ContractError("An offset requires a page limit")
    if limit is not None and pointer is None:
        raise ContractError("A page limit requires a pointer")
    ledger, _ = _project(project_root)
    if component is not None:
        if current:
            raise ContractError("Current evidence assessment requires a run")
        _, config = _project(project_root)
        paths = libraries if libraries is not None else config["libraries"]
        selected = components.resolve(component, paths)
        program = compile_component(selected, paths)
        result = {"component": {"id": selected.id, "revision": selected.revision},
                  "definition": selected.definition, "assets": selected.assets,
                  "program": typed_ir(program)}
        return reports.page(result, pointer=pointer, offset=offset, limit=limit) if pointer is not None else result
    if libraries is not None:
        raise ContractError("Library selection belongs to component inspection")
    record = ledger.run(run)
    if not record:
        raise KeyError(f"Unknown run {run}")
    result = {"run": record, "events": ledger.events(run), "artifacts": ledger.artifacts(run),
              "questions": ledger.questions(run, pending_only=False), "judgments": ledger.findings(run)}
    if current:
        review = evidence.recheck(ledger, run, withdrawn=withdrawals.active(ledger))
        result["current"] = {**review, "material_integrity": review["integrity"]["ok"]}
        result["events"] = ledger.events(run)
    if pointer is not None:
        return reports.page(result, pointer=pointer, offset=offset, limit=limit)
    return result


def _store_materials(ledger, imported):
    for reference, material in imported.get("objects", {}).items():
        raw = Path(material["path"]).read_bytes()
        if digest(raw) != reference or len(raw) != material["size"]:
            raise ContractError(f"Selected material fingerprint mismatch: {reference}")
        ledger.put(raw)


def _select_lead(ledger, config, *, id, purpose, reason):
    selected = knowledge_index.detail(config["workspace"], id)
    metadata, record = selected["metadata"], selected["record"]
    if record.get("format") != "noema.report/1" or record.get("summary", {}).get("run") != metadata.get("run"):
        raise ContractError("The selected lead does not identify a current run report")
    source_root = Path(metadata["project"])
    if not (source_root / ".noema" / "ledger.sqlite3").is_file():
        raise ContractError("The selected source project's ledger is unavailable")
    source = Ledger(source_root, config["workspace"])
    source_run = source.run(metadata["run"])
    if source_run["revision"] != metadata["revision"]:
        raise ContractError("The selected lead no longer matches its source run")
    directory = ledger.root / "selections" / digest([id, purpose, metadata["digest"]])[7:]
    selection_path = directory / "selection.json"
    if selection_path.is_file():
        selection = json.loads(selection_path.read_bytes())
        if selection["reason"] != reason:
            raise ContractError("An existing selection has a different recorded reason")
        return selection
    directory.mkdir(parents=True, exist_ok=True)
    selection = {"id": id, "purpose": purpose, "reason": reason,
                 "source_project": str(source_root), "source_run": metadata["run"],
                 "source_record": metadata["digest"], "active_evidence": False}
    if purpose == "method":
        program = _restore(source.frames(metadata["run"])["$program"])
        method_bundle = directory / "method-bundle"
        if not (method_bundle / "bundle.json").is_file():
            objects = {}
            for component in program.components.values():
                for reference in components.artifact_refs(component.definition):
                    objects[reference] = source.get(reference)
            components.export_bundle(program, method_bundle, artifacts=objects,
                                     local=program.components, libraries=config["libraries"])
        imported = components.import_bundle(method_bundle, directory / "library")
        _store_materials(ledger, imported)
        library = str(directory / "library")
        if library not in config["libraries"]:
            config["libraries"].append(library)
            _write(ledger.root / "project.json", config)
        selection.update(component={"id": program.root.id, "revision": program.root.revision},
                         library=library, material_count=len(imported["objects"]), transferred_runs=0)
    else:
        bundle = directory / "bundle"
        if not (bundle / "bundle.json").is_file():
            transfer.export_bundle(source, destination=bundle, runs=[metadata["run"]],
                                   libraries=config["libraries"])
        imported = transfer.import_bundle(ledger, bundle=bundle, library_path=directory / "materials")
        _store_materials(ledger, imported)
        selection.update(materials=imported["objects"], run_records=imported["run_records"],
                         programs=imported["programs"], applicable_as_new_evidence=False)
    _write(selection_path, selection)
    return selection


def operate(project_root: str, *, operation: str, arguments: dict) -> dict:
    interface.validate(operation, arguments)
    ledger, config = _project(project_root)
    args = dict(arguments)
    if operation == "define":
        component = components.freeze(args["definition"], project_root)
        program = compile_component(component, config["libraries"])
        component = program.root
        return {"id": component.id, "revision": component.revision,
                "definition": component.definition, "unresolved": list(program.unresolved)}
    if operation == "configure_runtime":
        executable = Path(args["python"]).expanduser().absolute()
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ContractError("The runtime must be an executable file")
        path = ledger.root / "runtimes.json"
        runtimes = json.loads(path.read_bytes()) if path.exists() else {}
        runtimes[args["profile"]] = {
            "python": str(executable), "digest": digest(executable.read_bytes())}
        _write(path, runtimes)
        return runtimes
    if operation == "qualify":
        return qualify(project_root, args["component"], libraries=args.get("libraries"))
    if operation == "publish":
        return components.publish(args["component"], args["library"])
    if operation == "deliver":
        selected = components.resolve(args["component"], config.get("libraries", []))
        _withdrawal_error(set(withdrawals.active(ledger)), {
            "id": selected.id, "revision": selected.revision, "assets": selected.assets,
        })
        destination = str(Path(args["destination"]).expanduser().resolve())
        result = components.delivery(selected, destination, args.get("group"),
                                     libraries=config.get("libraries", []))
        result["delivery_record"] = delivery_records.record(
            ledger, component={"id": selected.id, "revision": selected.revision},
            group=args.get("group"), destination=destination, manifest=result)
        return result
    if operation in {"extract", "export_bundle", "import_bundle"}:
        result = transfer.operate(ledger, config, operation, args)
        if operation == "import_bundle":
            _store_materials(ledger, result)
        return result
    if operation == "inspect_lead":
        return knowledge_index.detail(config["workspace"], args["id"])
    if operation == "select_lead":
        return _select_lead(ledger, config, **args)
    if operation == "impact":
        return impact.query(ledger, args["identity"], projects=args.get("projects"),
                            offset=args.get("offset", 0), limit=args.get("limit", 100))
    if operation == "withdraw":
        return withdrawals.withdraw(ledger, args["identity"], reason=args["reason"])
    if operation == "restore":
        return withdrawals.restore(ledger, args["withdrawal_id"], reason=args["reason"])
    if operation == "withdrawals":
        return {"items": withdrawals.records(ledger, active_only=args.get("active_only", False))}
    if operation == "delivery_records":
        return {"items": delivery_records.records(ledger)}
    if operation == "recheck":
        args["withdrawn"] = sorted(set(args.get("withdrawn") or ()) | set(withdrawals.active(ledger)))
        args["additional"] = args.get("additional") or []
        return evidence.recheck(ledger, args.pop("run"), **args)
    if operation == "material":
        data = ledger.get(args["ref"])
        if args.get("encoding") == "json":
            return {"ref": args["ref"], "value": json.loads(data)}
        return {"ref": args["ref"], "base64": base64.b64encode(data).decode()}
    raise ContractError(f"Unknown operation {operation}")


def qualify(project_root: str, component, *, libraries: list | None = None) -> dict:
    from . import drivers
    ledger, config = _project(project_root)
    paths = libraries if libraries is not None else config["libraries"]
    selected = compile_component(components.resolve(component, paths), paths).root
    results = []
    for case in selected.definition.get("cases", []):
        result = advance(project_root, request="qualification:" + selected.revision + ":" + case["id"],
                         component=component, inputs=case["inputs"], libraries=libraries, detail=True)
        checks, error = [], result.get("error")
        expected = case.get("expected_outcome", "pass")
        if expected not in {"pass", "fail"}:
            raise ContractError("A qualification requires an explicit pass or fail expectation")
        if result["status"] == "completed" and case.get("checker"):
            binding = case.get("checker_inputs", {"object": {
                name: {"output": name} for name in result["outputs"]}})
            checker_inputs = select(binding, case["inputs"], {}, outputs=result["outputs"])
            try:
                pinned = _restore(ledger.frames(result["run"])["$program"]).root
                outcome = drivers.execute(case["checker"], checker_inputs,
                    directory=Path(pinned.directory), project_root=ledger.root.parent,
                    read=ledger.get, write=ledger.put)
                checks.append(outcome["value"])
            except drivers.DriverError as exc:
                error = {"type": type(exc).__name__, "message": str(exc)}
            ledger.event(result["run"], "qualification_observed", {
                "case": case["id"], "basis": case["basis"], "revision": selected.revision,
                "checker": digest(case["checker"]), "checks": checks, "error": error})
        required = [j for j in result.get("judgments", []) if j.get("required", True)]
        passed = (result["status"] == "completed" and bool(checks) and all(value is True for value in checks)
                  and (not required or result["acceptance"]["accepted"] is (expected == "pass")))
        results.append({"case": case["id"], "run": result["run"], "passed": passed,
                        "status": result["status"], "checks": checks, "error": error,
                        "acceptance": result.get("acceptance"), "expected_outcome": expected})
    return {"component": selected.id, "revision": selected.revision, "cases": results,
            "case_count": len(results), "passed": bool(results) and all(c["passed"] for c in results)}
