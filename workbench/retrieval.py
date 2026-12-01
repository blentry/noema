"""Measure discovery and planning for two renamed systems on the public protocol."""

from __future__ import annotations

from copy import deepcopy
import json

from kernal.store import digest

PARAPHRASES = {
    "water": "评估水浴升温、能耗以及终态矿物饱和度",
    "scale": "检查弹性称重装置输出的重量读数",
}


async def _search(client, query, output_type=None):
    payload = {"query": query}
    if output_type:
        payload["output_type"] = output_type
    refs = []
    page = await client.request("discover", payload, mode="search")
    first_size = len(page["cards"])
    snapshot, channels = page["registry_key"], page["channels"]
    while True:
        if page["registry_key"] != snapshot:
            raise ValueError("Search changed snapshots mid-page")
        refs.extend(card["ref"] for card in page["cards"])
        if not page.get("next_cursor"):
            break
        page = await client.request("discover", {"cursor": page["next_cursor"]}, mode="search")
    return {
        "snapshot_ref": snapshot,
        "channels": channels,
        "first_page_count": first_size,
        "candidate_count": len(refs),
        "ranked_refs": refs,
    }


def _decoy(root, scenario, label, script_ref, inputs, outputs):
    return {
        "schema": "noema.component/3",
        "id": f"ncap://bench.local/probes/{scenario}_{label}",
        "status": "draft",
        "version": "1.0.0",
        "title": root["title"],
        "summary": root["summary"],
        "interface": {"inputs": inputs, "outputs": outputs},
        "contract": deepcopy(root["contract"]),
        "provenance": {"ref": script_ref},
        "license": "LicenseRef-Local",
        "effects": ["exec"],
        "realizations": [
            {
                "id": "diagnostic",
                "kind": "bound",
                "binding": {"type": "python", "function": "run"},
                "executor_digest": script_ref,
            }
        ],
    }


async def _plan(client, goal, materials, component=None):
    payload = {"goal": goal, "material_refs": materials, "exploratory": True}
    if component:
        payload["component"] = component
    report = await client.request(
        "plan", payload, mode="component", options={"default_report_budget": 16384}
    )
    selected = None
    if report.get("plan_ref"):
        plan = json.loads(await client.artifact(report["plan_ref"]))
        selected = plan["root"]["component_ref"]
    return {
        "status": report["status"],
        "report_ref": report["report_ref"],
        "selected_ref": selected,
        "gap_kinds": [gap["kind"] for gap in report["gaps"]],
        "scope": report["scope"],
    }


async def probe(client, scenario_id, root_definition, goal, material_refs):
    """Test public recall with a real provider, a renamed copy and misleading names.

    The decoys have the real output type and label. Their incompatible object or
    input unit must make an explicitly requested plan fail its interface check.
    """
    query = PARAPHRASES[scenario_id]
    root_ref = digest(root_definition)
    (output,) = goal["outputs"]
    if not output.get("subject"):
        raise ValueError("The probe requires an explicit physical subject on the Goal")
    original_port = next(
        p
        for p in root_definition["interface"]["inputs"]
        if any(facet.get("unit") in {"Cel", "mm"} for facet in p.get("fields", {}).values())
    )
    field_name, original_facet = next(
        (name, facet)
        for name, facet in original_port["fields"].items()
        if facet.get("unit") in {"Cel", "mm"}
    )
    altered_unit = {"Cel": "K", "mm": "m"}[original_facet["unit"]]
    records = {}
    start = client.calls

    renamed = deepcopy(root_definition)
    renamed.update(
        id=f"ncap://zzz.bench.local/probes/{scenario_id}_qx17",
        title="QX-17",
        summary="Numerical model for a characterized process.",
        status="draft",
    )
    script = client.directory / f"probe-{scenario_id}-unrelated-system.py"
    script.write_text(
        "def run(inputs, parameters):\n    raise ValueError('This fixture has incompatible ports')\n"
    )
    source = await client.request(
        "submit",
        {
            "file": str(script),
            "port": {
                "direction": "out",
                "type": "urn:noema:type:python_source",
                "name": "source",
            },
        },
    )
    ref = source["blob_ref"]
    drafts = {
        "renamed": renamed,
        "wrong_subject": _decoy(
            root_definition,
            scenario_id,
            "wrong_subject",
            ref,
            [],
            [
                dict(
                    output,
                    subject={"instance": "urn:noema:instance:unrelated-system"},
                )
            ],
        ),
        "wrong_unit": _decoy(
            root_definition,
            scenario_id,
            "wrong_unit",
            ref,
            [
                dict(
                    original_port,
                    fields={
                        **original_port["fields"],
                        field_name: dict(original_facet, unit=altered_unit),
                    },
                )
            ],
            [output],
        ),
    }
    try:
        for name, draft in drafts.items():
            records[name] = await client.publish(draft)
        known = {"original": root_ref, **{k: digest(v) for k, v in records.items()}}
        fts = await _search(client, query)
        structural = await _search(client, query, output["type"])
        for result in (fts, structural):
            ranked = result.pop("ranked_refs")
            result["rank"] = {
                k: ranked.index(v) + 1 if v in ranked else None for k, v in known.items()
            }
            result["first_page_recall"] = (
                sum(
                    v in ranked[: result["first_page_count"]]
                    for v in (known["original"], known["renamed"])
                )
                / 2
            )
        # Keep display text and semantic inputs separate. Check both the structure-
        # guided free plan and a pinned selection for each misleading descriptor.
        paraphrased = dict(goal, target=query)
        plans = {"automatic": await _plan(client, paraphrased, material_refs)}
        for name, component in records.items():
            plans[name] = await _plan(client, paraphrased, material_refs, component)

        positive_refs = {known["original"], known["renamed"]}
        false_missing = any(
            "missing_capability" in plans[k]["gap_kinds"] for k in ("automatic", "renamed")
        )
        if (
            fts["rank"]["original"] is None
            or fts["rank"]["original"] > fts["first_page_count"]
            or None in structural["rank"].values()
            or plans["automatic"]["status"] not in {"planned", "partial"}
            or plans["automatic"]["selected_ref"] not in positive_refs
            or plans["renamed"]["status"] not in {"planned", "partial"}
            or plans["renamed"]["selected_ref"] != known["renamed"]
            or false_missing
        ):
            raise ValueError(
                f"{scenario_id}: changed terminology lost a valid plan: {structural}, {plans}"
            )
        for name in ("wrong_subject", "wrong_unit"):
            if (
                plans[name]["status"] != "blocked"
                or "interface_mismatch" not in plans[name]["gap_kinds"]
            ):
                raise ValueError(
                    f"{scenario_id}: misleading {name} was not rejected: {plans[name]}"
                )
        # Control query really lacks a producer; it has a different expected verdict.
        absent_type = f"urn:noema:type:unavailable_{scenario_id}_certificate"
        await client.request(
            "register",
            {
                "package": {
                    "schema": "noema.package/3",
                    "id": f"urn:noema:probe-vocabulary:{scenario_id}",
                    "version": "1.0.0",
                    "vocabulary": {
                        "prefixes": {},
                        "terms": [
                            {
                                "id": absent_type,
                                "kind": "artifact_type",
                                "label": f"Unavailable {scenario_id} certificate",
                                "definition": "A declared test output with no registered producer.",
                                "example": "The absence control for this retrieval scenario.",
                                "encoding": "json",
                            }
                        ],
                        "mappings": [],
                    },
                }
            },
            mode="package",
        )
        absent = dict(goal, outputs=[dict(output, type=absent_type)])
        missing = await _plan(client, absent, material_refs)
        if (
            missing["status"] != "blocked"
            or missing["scope"]["search_state"] != "complete"
            or "missing_capability" not in missing["gap_kinds"]
        ):
            raise ValueError(f"Absent-producer control did not produce a scoped gap: {missing}")
        result = {
            "scenario": scenario_id,
            "query": query,
            "output_type": output["type"],
            "component_refs": known,
            "fts_only": fts,
            "with_output_type": structural,
            "plans": plans,
            "false_missing_capability": false_missing,
            "missing_control": missing,
            "unit_change": [original_facet["unit"], altered_unit],
            "real_ai_evaluation": "unrun",
        }
    finally:
        for component in records.values():
            await client.request(
                "register",
                {
                    "component_ref": digest(component),
                    "status": "withdrawn",
                    "reason": "Retrieval probe finished",
                    "scope": {},
                },
                mode="component",
            )
    return dict(result, calls=client.calls - start, passed=True)
