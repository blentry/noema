"""Publish scenario assets through the same authoring protocol as an external caller."""

from pathlib import Path

from kernal.planner import pin
from kernal.science.vocabularies import SUBJECT
from kernal.store import digest

COMPONENTS = Path(__file__).resolve().parent / "components"
INSTRUMENT = {
    "function": "run",
    "title": "Sample and calibrate voltage using a simulated RC filter and Cortex-M ADC",
    "inputs": {"signal": "urn:noema:type:voltage_series"},
    "outputs": {"measurement": "urn:noema:type:adc_measurement"},
}


def port(name, spec, direction):
    descriptor = {"type": spec} if isinstance(spec, str) else dict(spec)
    descriptor.update(name=name, direction=direction)
    return descriptor


def ports(definitions, direction):
    return [port(name, spec, direction) for name, spec in definitions.items()]


def draft(identifier, title, inputs, outputs, post, implementation, provenance):
    return {
        "schema": "noema.component/2",
        "id": identifier,
        "version": "1.0.0",
        "title": title,
        "summary": title,
        "status": "draft",
        "license": "LicenseRef-Local",
        "effects": ["exec"],
        "provenance": {"ref": provenance},
        "interface": {"inputs": inputs, "outputs": outputs},
        "contract": {"pre": [], "post": [post]},
        "realizations": [implementation],
    }


async def publish_scenario(client, name, scenario, registry, environment_ref):
    """Validate each draft, then pin the publication references actually returned by kernal."""
    output_name = scenario["output"]
    export = next(a for a, b in scenario["edges"] if b == f"$out.{output_name}")
    exporter, export_port = export.split(".")
    sources, children = {}, {}
    for row in scenario["stages"]:
        shared = row.get("shared", False)
        group = "instrument" if shared else name
        stage = INSTRUMENT if shared else row
        call, function = row["call"], stage["function"]
        identifier = (
            "ncap://workbench.local/mechatronics/measurement"
            if shared
            else f"ncap://workbench.local/{name}/{function}"
        )
        if identifier not in registry:
            if group not in sources:
                imported = await client.request(
                    "submit",
                    {
                        "file": str(COMPONENTS / f"{group}.py"),
                        "port": port("source", "urn:noema:type:python_source", "out"),
                    },
                )
                sources[group] = imported["blob_ref"]
            source = sources[group]
            outputs = ports(stage["outputs"], "out")
            if call == exporter:
                system_type = "water_loop_system" if name == "water" else "electronic_scale_system"
                next(p for p in outputs if p["name"] == export_port)["subject"] = {
                    "type": SUBJECT + system_type
                }
            predicate = {
                "check_ref": "urn:noema:check:sha256:" + source[7:],
                "parameters": {"stage": function},
            }
            impl = {
                "kind": "bound",
                "id": "python",
                "binding": {"type": "python", "function": function},
                "executor_digest": source,
            }
            definition = draft(
                identifier,
                stage.get("title", f"{scenario['title']} / {call}"),
                ports(stage["inputs"], "in"),
                outputs,
                predicate,
                impl,
                environment_ref,
            )
            registry[identifier] = await client.publish(definition)
        children[call] = registry[identifier]
    final = children[exporter]
    predicate = final["contract"]["post"][0]
    output = dict(
        next(p for p in final["interface"]["outputs"] if p["name"] == export_port), name=output_name
    )
    impl = {
        "id": "chain",
        "kind": "composite",
        "children": [pin(child, k, "python") for k, child in children.items()],
        "edges": [{"from": a, "to": b, "reason": "unify"} for a, b in scenario["edges"]],
    }
    root = await client.publish(
        draft(
            f"ncap://workbench.local/systems/{name}",
            scenario["title"],
            ports(scenario["inputs"], "in"),
            [output],
            predicate,
            impl,
            environment_ref,
        )
    )
    goal = {
        "target": root["title"],
        "outputs": [output],
        "acceptance": [dict(predicate, evidence_kind="test", min_grade=2)],
    }
    members = {c["id"]: c for c in [*children.values(), root]}
    package = {
        "schema": "noema.package/2",
        "dependencies": sorted(
            {ref for component in members.values() for ref in component["vocabulary_refs"]}
        ),
        "pins": [
            {"id": c["id"], "version": c["version"], "digest": digest(c)} for c in members.values()
        ],
        "set_test": goal["acceptance"][0],
        "created_at": "2026-11-25T00:00:00Z",
    }
    await client.request("register", {"package": package}, mode="package")
    return root, goal
