"""Publish the voltage measurement, thermostatic loop and cantilever assemblies."""

import json
from importlib.resources import files

from kernal import semantics
from kernal.composition import pin
from kernal.registration import prepare_component, publish_component, register_package
from kernal.store import digest, encode

from . import beam_scale, thermostatic_loop, voltage_sampling


def _ports(specs, direction):
    return [
        {
            **({"type": spec} if isinstance(spec, str) else spec),
            "name": name,
            "direction": direction,
        }
        for name, spec in specs.items()
    ]


def _publish(store, identifier, title, category, interface, predicate, implementation, source_ref, aliases=()):
    component = prepare_component(
        store,
        {
            "schema": "noema.component/3",
            "id": identifier,
            "version": "1.0.0",
            "title": title,
            "summary": title,
            "aliases": list(aliases),
            "categories": [category],
            "status": "draft",
            "license": "LicenseRef-Local",
            "provenance": {"ref": source_ref},
            "effects": ["exec"],
            "interface": interface,
            "contract": {"pre": [], "post": [predicate]},
            "realizations": [implementation],
        },
    )
    publish_component(store, component)
    return component


def _stage(store, stage, category, source_ref, subject_port=None, subject=None):
    outputs = _ports(stage["outputs"], "out")
    if subject_port:
        next(p for p in outputs if p["name"] == subject_port)["subject"] = {"type": subject}
    function = stage["function"]
    return _publish(
        store,
        stage["component_id"],
        stage["title"],
        category,
        {"inputs": _ports(stage["inputs"], "in"), "outputs": outputs},
        {"check_ref": "urn:noema:check:" + source_ref, "parameters": {"stage": function}},
        {
            "id": "python",
            "kind": "bound",
            "binding": {
                "type": "python",
                "function": function,
                "replay": "idempotent",
                "dependencies": stage.get("dependencies", {}),
            },
            "executor_digest": source_ref,
        },
        source_ref,
    )


def _assembly(store, spec, directory, shared):
    output = spec["output"]
    source = next(src for src, dest in spec["edges"] if dest == "$out." + output)
    exporter, exported_port = source.split(".")
    implementation_ref = store.blob(directory.joinpath("simulate.py").read_bytes())
    calls = {}
    for stage in spec["stages"]:
        call = stage["call"]
        if stage["component_id"] == shared["id"]:
            calls[call] = shared
        else:
            calls[call] = _stage(
                store,
                stage,
                spec["stage_category"],
                implementation_ref,
                exported_port if call == exporter else None,
                spec["subject"],
            )
    exporter = calls[exporter]
    port = next(p for p in exporter["interface"]["outputs"] if p["name"] == exported_port)
    root = _publish(
        store,
        spec["id"],
        spec["title"],
        spec["category"],
        {"inputs": _ports(spec["inputs"], "in"), "outputs": [dict(port, name=output)]},
        exporter["contract"]["post"][0],
        {
            "id": "chain",
            "kind": "composite",
            "children": [pin(c, call, "python") for call, c in calls.items()],
            "edges": [{"from": a, "to": b, "reason": "unify"} for a, b in spec["edges"]],
        },
        store.blob(encode(spec)),
        aliases=spec["aliases"],
    )
    return {**calls, "root": root}


def _package(store, directory, identifier, calls, sampling_checker):
    suite = json.loads(directory.joinpath("qualification.json").read_bytes())
    source = store.blob(directory.joinpath("reference.py").read_bytes())
    checker = "urn:noema:check:" + source
    materials = {}
    cases = []
    with semantics.use(store, store.snapshot()):
        for name, fixture in suite["materials"].items():
            data = directory.joinpath("fixtures", fixture["file"]).read_bytes()
            producer = fixture.get("producer_call")
            vocab = calls[producer]["vocabulary_refs"] if producer else []
            materials[name] = store.material(
                store.blob(data), fixture["port"], fixture["media_type"], vocab
            )
        for row in suite["cases"]:
            component = calls[row["call"]]
            inputs = {p["name"]: materials[p["name"]] for p in component["interface"]["inputs"]}
            oracle = store.material(
                store.blob(encode(row["reference"])),
                {
                    "name": "reference",
                    "type": "urn:noema:type:qualification_reference",
                    "direction": "out",
                },
                "application/json",
            )
            check = sampling_checker if row["call"] == "instrument" else checker
            if row.get("checker_dependencies"):
                check = "urn:noema:check:" + store.put({
                    "kind": "python_checker", "source_ref": source,
                    "function": "check", "evidence_kind": "test",
                    "dependencies": row["checker_dependencies"],
                })
            case = {
                "id": row["id"],
                "target": "realization",
                "component_ref": digest(component),
                "realization_id": component["realizations"][0]["id"],
                "material_refs": list(inputs.values()),
                "scope": {"inputs": inputs},
                "checker_ref": check,
                "oracle_ref": oracle,
                "axis": "verification",
                "goal": {
                    "target": component["title"],
                    "outputs": component["interface"]["outputs"],
                    "acceptance": [
                        dict(c, evidence_kind="test", min_grade=2)
                        for c in component["contract"]["post"]
                    ],
                },
            }
            cases.append(case)
            if row["call"] == "root":
                cases.append(dict(case, id=case["id"] + "_system", target="package"))
                fault = suite["rejection"]
                name = fault["input"]
                descriptor = store.get(inputs[name])
                bad_input = store.material(
                    descriptor["blob_ref"],
                    descriptor["port"] | fault["port"],
                    descriptor["media_type"],
                )
                invalid = inputs | {name: bad_input}
                cases.append(
                    dict(
                        case,
                        id=case["id"] + "_incompatible_input",
                        target="package",
                        scope={"inputs": invalid},
                        material_refs=list(invalid.values()),
                        expect="reject",
                        rejection={"stage": "plan", "code": "interface_mismatch"},
                    )
                )
    return register_package(
        store,
        {
            "schema": "noema.package/3",
            "id": identifier,
            "version": "1.0.0",
            "pins": [
                {"id": c["id"], "version": c["version"], "digest": digest(c)}
                for c in calls.values()
            ],
            "cases": cases,
        },
    )


def register(store):
    """Register all definitions and fixed examples without importing any engineering tool."""
    sampling = files(voltage_sampling)
    stage = json.loads(sampling.joinpath("definition.json").read_bytes())
    shared = _stage(
        store, stage, stage["category"], store.blob(sampling.joinpath("simulate.py").read_bytes())
    )
    checker = "urn:noema:check:" + store.blob(sampling.joinpath("reference.py").read_bytes())
    packages = []
    for unit in (thermostatic_loop, beam_scale):
        directory = files(unit)
        spec = json.loads(directory.joinpath("assembly.json").read_bytes())
        calls = _assembly(store, spec, directory, shared)
        packages.append(_package(store, directory, spec["package_id"], calls, checker))
    return tuple(packages)
