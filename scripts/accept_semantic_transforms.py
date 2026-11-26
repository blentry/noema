"""Exercise value conversions through the public CLI and MCP protocols."""

import argparse
import asyncio
import base64
from copy import deepcopy
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kernal.science.vocabularies import QUANTITY, TYPE

SAMPLE = "urn:project:water:sample:1"
CLOCK = "urn:project:device:adc-clock:1"


async def exercise(send, work):
    sequence = 0
    initial = await send({"action": "discover", "mode": "describe", "payload": {}})
    registry = initial["result"]["registry_key"]

    async def request(action, payload, **fields):
        nonlocal sequence
        sequence += 1
        message = {"action": action, "payload": payload, **fields}
        if action in {"submit", "freeze", "run", "register"}:
            message["request_key"] = "sha256:" + sha256(f"semantic-{sequence}".encode()).hexdigest()
        response = await send(message)
        if "error" in response:
            raise RuntimeError(response["error"])
        return response["result"]

    async def find_component(title, output_type):
        page = await request(
            "discover",
            {"query": title, "output_type": output_type, "registry_key": registry},
            mode="search",
        )
        cards = [card for card in page["cards"] if card["title"] == title]
        assert len(cards) == 1, page
        described = await request(
            "discover", {"ref": cards[0]["ref"], "registry_key": registry}, mode="describe"
        )
        return described["component"]

    async def upload(label, value, port):
        path = work / f"{label}.json"
        path.write_text(json.dumps(value, allow_nan=False) + "\n")
        response = await request(
            "submit",
            {
                "file": str(path),
                "media_type": "application/json",
                "port": dict(port, direction="out"),
            },
        )
        return response["artifact_ref"]

    async def run_conversion(component, refs, label):
        goal = {
            "target": component["title"],
            "outputs": deepcopy(component["interface"]["outputs"]),
            "acceptance": [
                dict(component["contract"]["post"][0], evidence_kind="test", min_grade=2)
            ],
        }
        report = await request(
            "check",
            {"goal": goal, "material_refs": refs, "registry_key": registry},
            mode="plan",
            options={"default_report_budget": 32768},
        )
        assert report["status"] in {"planned", "partial"}, report
        assert report.get("connections") and all(
            item["status"] == "direct" for item in report["connections"]
        ), report
        frozen = await request(
            "freeze",
            {
                "report_ref": report["report_ref"],
                "plan_ref": report["plan_ref"],
                "budget": {"wall_ms": 15000, "expansions": 100},
            },
        )
        job = await request("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        if report["status"] == "partial":
            status = await request("inspect", job, projection="status")
            assert status["status"] == "waiting", status
            missing_name = status["pending_step"].split("/")[-1]
            assert label == "molality" and missing_name == "solution_mass", status
            port = next(
                item for item in component["interface"]["inputs"] if item["name"] == missing_name
            )
            handoff = await upload(
                "solution-mass",
                {"value": 1.0},
                dict(port, direction="out", subject={"instance": SAMPLE}),
            )
            accepted = await request(
                "submit",
                {
                    "execution_ref": job["execution_ref"],
                    "step_id": status["pending_step"],
                    "artifact_ref": handoff,
                },
            )
            assert accepted["verdict"] == "pass", accepted
            await request("run", job)
        status = await request("inspect", job, projection="status")
        assert status["status"] == "succeeded", status
        artifact = await request(
            "inspect", {"artifact_ref": status["artifact_refs"][0]}, projection="artifact"
        )
        return json.loads(base64.b64decode(artifact["data_base64"]))["value"], job["execution_ref"]

    point = await find_component(
        "Convert a Celsius temperature point to kelvin", TYPE + "temperature"
    )
    port = dict(point["interface"]["inputs"][0], subject={"instance": SAMPLE})
    ref = await upload("temperature-point", {"value": 10}, port)
    value, _ = await run_conversion(point, [ref], "temperature-point")
    assert isclose(value, 283.15, rel_tol=0, abs_tol=1e-12), value

    module = work / "thermal-consumer.py"
    module.write_text(
        "def run(inputs, parameters):\n"
        "    return {'report': {'kelvin_plus_one': inputs['temperature']['value'] + 1}}\n"
        "def check(outputs, parameters):\n"
        "    value = outputs['report']['kelvin_plus_one']\n"
        "    return abs(value - 284.15) < 1e-10\n"
    )
    source = await request(
        "submit",
        {
            "file": str(module),
            "port": {"name": "source", "type": TYPE + "python_source", "direction": "out"},
        },
    )
    consumer = {
        "schema": "noema.component/2",
        "id": "ncap://semantic.acceptance/thermal/kelvin_consumer",
        "version": "1.0.0",
        "title": "Check converted Celsius sample",
        "summary": "Consume a temperature point in kelvin.",
        "status": "draft",
        "license": "LicenseRef-Local",
        "provenance": {"ref": source["blob_ref"]},
        "interface": {
            "inputs": [
                {
                    "name": "temperature",
                    "type": TYPE + "temperature",
                    "direction": "in",
                    "fields": {"/value": {"value": "number"}},
                    "quantity_kind": QUANTITY + "Temperature",
                    "unit": "K",
                    "role": "point",
                    "subject": {"bind": "sample"},
                }
            ],
            "outputs": [{"name": "report", "type": TYPE + "water_loop_report", "direction": "out"}],
        },
        "contract": {
            "pre": [],
            "post": [
                {"check_ref": "urn:noema:check:sha256:" + source["blob_ref"][7:]}
            ],
        },
        "effects": ["exec"],
        "realizations": [
            {
                "kind": "bound",
                "id": "python",
                "binding": {"type": "python", "function": "run"},
                "executor_digest": source["blob_ref"],
            }
        ],
    }
    reviewed = await request("check", {"component": consumer}, mode="validate")
    published = await request(
        "register", {"component": reviewed["component"]}, mode="component"
    )
    consumer_ref = published["component_ref"]
    consumer = await request(
        "discover", {"ref": consumer_ref, "registry_key": published["registry_key"]}, mode="describe"
    )
    consumer = consumer["component"]
    planned = await request(
        "check",
        {
            "goal": {
                "target": consumer["title"],
                "outputs": consumer["interface"]["outputs"],
                "acceptance": [
                    {
                        "check_ref": "urn:noema:check:sha256:" + source["blob_ref"][7:],
                        "evidence_kind": "test",
                        "min_grade": 2,
                    }
                ],
            },
            "material_refs": [ref],
            "registry_key": published["registry_key"],
        },
        mode="plan",
        options={"default_report_budget": 32768},
    )
    assert planned["status"] == "planned", planned
    frozen = await request(
        "freeze",
        {
            "report_ref": planned["report_ref"],
            "plan_ref": planned["plan_ref"],
            "budget": {"wall_ms": 15000, "expansions": 100},
        },
    )
    consumer_job = await request("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
    consumer_status = await request("inspect", consumer_job, projection="status")
    assert consumer_status["status"] == "succeeded", consumer_status
    consumer_trace = await request(
        "inspect", {"execution_ref": consumer_job["execution_ref"]}, projection="trace"
    )
    identifiers = json.dumps(consumer_trace)
    assert point["id"] in identifiers and consumer["id"] in identifiers, consumer_trace

    difference = await find_component(
        "Convert a Celsius temperature difference to kelvin", TYPE + "temperature"
    )
    port = dict(difference["interface"]["inputs"][0], subject={"instance": SAMPLE})
    ref = await upload("temperature-difference", {"value": 10}, port)
    value, _ = await run_conversion(difference, [ref], "difference")
    assert isclose(value, 10, rel_tol=0, abs_tol=1e-12), value

    chemistry = await find_component(
        "Convert calcium molality to amount per solution mass",
        TYPE + "calcium_mass_fraction_concentration",
    )
    molality, water_mass = chemistry["interface"]["inputs"][:2]
    molality_ref = await upload(
        "molality",
        {"value": 1.2},
        dict(molality, subject={"instance": SAMPLE}),
    )
    water_ref = await upload(
        "water-mass",
        {"value": 0.9},
        dict(water_mass, subject={"instance": SAMPLE}),
    )
    value, execution_ref = await run_conversion(
        chemistry, [molality_ref, water_ref], "molality"
    )
    assert isclose(value, 1.08, rel_tol=0, abs_tol=1e-12), value
    trace = await request("inspect", {"execution_ref": execution_ref}, projection="trace")
    assert "solution_mass" in json.dumps(trace), trace

    clock = await find_component(
        "Convert device ticks using a clock-to-UTC anchor", TYPE + "utc_seconds"
    )
    ticks, anchor = clock["interface"]["inputs"]
    ticks_ref = await upload(
        "device-ticks", {"value": 1050}, dict(ticks, subject={"instance": CLOCK})
    )
    anchor_ref = await upload(
        "clock-anchor",
        {"base_ticks": 1000, "utc_seconds": 1700000000, "seconds_per_tick": 0.01},
        dict(anchor, subject={"instance": CLOCK}),
    )
    value, _ = await run_conversion(clock, [ticks_ref, anchor_ref], "clock")
    assert isclose(value, 1700000000.5, rel_tol=0, abs_tol=1e-7), value

    bad_anchor_ref = await upload(
        "other-clock-anchor",
        {"base_ticks": 1000, "utc_seconds": 1700000000, "seconds_per_tick": 0.01},
        dict(anchor, subject={"instance": "urn:project:device:other-clock"}),
    )
    bad_goal = {
        "target": clock["title"],
        "outputs": clock["interface"]["outputs"],
        "acceptance": [dict(clock["contract"]["post"][0], evidence_kind="test", min_grade=2)],
    }
    rejected = await request(
        "check",
        {"goal": bad_goal, "material_refs": [ticks_ref, bad_anchor_ref], "registry_key": registry},
        mode="plan",
        options={"default_report_budget": 32768},
    )
    assert any(gap["kind"] == "interface_mismatch" for gap in rejected["gaps"]), rejected


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bin-dir", type=Path, default=Path(shutil.which("kernal") or ".venv/bin/kernal").parent
    )
    binaries = parser.parse_args().bin_dir.resolve()
    with TemporaryDirectory() as temporary:
        work = Path(temporary)
        cli_workspace = work / "cli"

        async def cli(message):
            result = subprocess.run(
                [binaries / "kernal", "--workspace", cli_workspace, message["action"]],
                input=json.dumps(message),
                text=True,
                capture_output=True,
                cwd=work,
            )
            if not result.stdout:
                raise RuntimeError(result.stderr)
            return json.loads(result.stdout)

        await exercise(cli, work)
        print("CLI passed temperature, concentration and clock conversion checks.", flush=True)
        server = StdioServerParameters(
            command=str(binaries / "kernal-mcp"),
            args=["--workspace", str(work / "mcp")],
            cwd=work,
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()

            async def mcp(message):
                result = await session.call_tool(
                    message["action"],
                    {key: value for key, value in message.items() if key != "action"},
                )
                if not result.structuredContent:
                    raise RuntimeError(result.content)
                return result.structuredContent

            await exercise(mcp, work)
        print("MCP passed temperature, concentration and clock conversion checks.", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
