"""Exercise the installed CLI and MCP executables from fresh local workspaces."""

import argparse
import asyncio
import base64
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/science"
PORT = {
    "name": "calibration",
    "type": "urn:noema:type:sensor_calibration",
    "direction": "out",
}
ACTIONS = {"discover", "plan", "run", "resume", "submit", "inspect", "register"}


async def scenario(send, subject, *, reverse=False):
    count = 0

    async def request(action, payload, **fields):
        nonlocal count
        count += 1
        message = {"action": action, "payload": payload, **fields}
        if action in {"run", "resume", "submit", "register"} or fields.get("mode") in {"freeze", "change"}:
            message["request_key"] = (
                "sha256:" + sha256(f"{subject}-{reverse}-{count}".encode()).hexdigest()
            )
        response = await send(message)
        if "error" in response:
            raise RuntimeError(response)
        return response["result"]

    directory = await request("discover", {}, mode="describe")
    assert directory["categories"], directory
    goal = json.loads((EXAMPLES / (subject + ".goal.json")).read_text())
    page = await request("discover", {"output_type": goal["outputs"][0]["type"]}, mode="search")
    root_card = next(card for card in page["cards"] if card["id"].endswith("/" + subject))
    if root_card["qualification"]["status"] != "qualified":
        package, = root_card["qualification"]["package_refs"]
        checked = await request("register", {"package_ref": package}, mode="qualify")
        assert checked["status"] == "passed", checked
    report = await request("plan", {"goal": goal, "exploratory": reverse}, mode="component")
    frozen = await request(
        "plan",
        {
            "report_ref": report["report_ref"],
            "plan_ref": report["plan_ref"],
            "budget": {"wall_ms": 20000, "expansions": 100},
        },
        mode="freeze",
    )
    job = await request("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
    if subject != "misra1a":
        assert report["gaps"][0]["fulfillment"] == "handoff"
        waiting = await request("inspect", job, projection="status")
        assert waiting["status"] == "waiting"
        file = EXAMPLES / ("reversed-calibration.json" if reverse else "calibration.json")
        upload = await request("submit", {"file": str(file), "port": PORT})
        delivery = await request(
            "submit",
            {**job, "step_id": waiting["pending_step"], "artifact_ref": upload["artifact_ref"]},
        )
        assert delivery["verdict"] == "pass"
        await request("resume", job)
    status = await request("inspect", job, projection="status")
    verdict = await request("inspect", job, projection="verdict")
    trace = (await request("inspect", {"execution_ref": job["execution_ref"]}, projection="trace"))[
        "trace"
    ]
    assert trace["children"] and trace["component_id"].endswith("/" + subject), trace
    if reverse:
        assert status["status"] == "failed" and verdict["open_obligations"], status
    else:
        assert status["status"] == "succeeded" and not verdict["open_obligations"], status
        artifact = await request(
            "inspect", {"artifact_ref": status["artifact_refs"][0]}, projection="artifact"
        )
        report = json.loads(base64.b64decode(artifact["data_base64"]))
        if subject == "misra1a":
            assert report["samples"] == 14 and abs(report["rss"] - 0.12455138894) < 1e-8
        else:
            assert report["subject"] == subject and report["samples"] == 251
    return [c["component_ref"] for c in trace["children"] if c["step_id"] == "root/sensor"]


async def author_component(send, directory):
    """An external caller supplies, publishes and executes its own code through the same transport."""

    def key(body):
        return "sha256:" + sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    async def request(action, payload, mode=None, projection=None):
        msg = {"action": action, "payload": payload}
        if mode:
            msg["mode"] = mode
        if projection:
            msg["projection"] = projection
        if action in {"run", "resume", "submit", "register"} or mode in {"freeze", "change"}:
            msg["request_key"] = key(msg)
        reply = await send(msg)
        if "error" in reply:
            raise RuntimeError(reply)
        return reply["result"]

    await request(
        "register",
        {
            "package": {
                "schema": "noema.package/3",
                "id": "urn:noema:acceptance-vocabulary:area",
                "version": "1.0.0",
                "vocabulary": {
                    "prefixes": {},
                    "terms": [
                        {
                            "id": "urn:noema:type:square_area",
                            "kind": "artifact_type",
                            "label": "Square area",
                            "definition": "The area of one square.",
                            "example": "An area computed from the side length of a square.",
                            "encoding": "json",
                        }
                    ],
                    "mappings": [],
                },
            }
        },
        mode="package",
    )

    path = directory / "area.py"
    path.write_text(
        "def run(inputs, parameters):\n    return {'area': parameters['width'] ** 2}\n"
        "def check(values, parameters):\n    return values['area'] == 9\n"
    )
    source = await request(
        "submit",
        {
            "file": str(path),
            "port": {
                "name": "source",
                "type": "urn:noema:type:python_source",
                "direction": "out",
            },
        },
    )
    check = {"check_ref": "urn:noema:check:sha256:" + source["blob_ref"][7:]}
    out = {"name": "area", "type": "urn:noema:type:square_area", "direction": "out"}
    draft = {
        "schema": "noema.component/3",
        "id": "ncap://user.demo/math/area",
        "version": "1.0.0",
        "title": "Area of a square",
        "summary": "Evaluate the square of the supplied side length.",
        "status": "draft",
        "license": "LicenseRef-Local",
        "provenance": {"ref": source["blob_ref"]},
        "interface": {"inputs": [], "outputs": [out]},
        "contract": {"pre": [], "post": [check]},
        "effects": ["exec"],
        "realizations": [
            {
                "kind": "bound",
                "id": "square",
                "binding": {"type": "python", "function": "run"},
                "parameters": {"width": 3},
                "executor_digest": source["blob_ref"],
            }
        ],
    }
    checked = await request("plan", {"component": draft}, mode="validate")
    registered = await request("register", {"component": checked["component"]}, mode="component")
    goal = {
        "target": "Find the area",
        "outputs": [out],
        "acceptance": [dict(check, evidence_kind="test", min_grade=2)],
    }
    checker = directory / "check_area.py"
    checker.write_text(
        "def check(outputs, parameters):\n    return outputs['area'] == parameters['reference']\n"
    )
    verifier = await request(
        "submit",
        {
            "file": str(checker),
            "port": {"name": "checker", "type": "urn:noema:type:python_source", "direction": "out"},
        },
    )
    oracle = directory / "area-reference.json"
    oracle.write_text("9")
    reference = await request(
        "submit",
        {
            "file": str(oracle),
            "port": {
                "name": "reference", "type": "urn:noema:type:qualification_reference", "direction": "out"
            },
        },
    )
    case = {
        "id": "area",
        "component_ref": registered["component_ref"],
        "realization_id": "square",
        "target": "realization",
        "scope": {},
        "axis": "verification",
        "goal": goal,
        "material_refs": [],
        "checker_ref": "urn:noema:check:" + verifier["blob_ref"],
        "oracle_ref": reference["artifact_ref"],
    }
    package = {
        "schema": "noema.package/3",
        "pins": [{"id": draft["id"], "version": draft["version"], "digest": registered["component_ref"]}],
        "cases": [case, dict(case, id="area_system", target="package")],
    }
    package_ref = (await request("register", {"package": package}, mode="package"))["package_ref"]
    qualified = await request("register", {"package_ref": package_ref}, mode="qualify")
    assert qualified["status"] == "passed", qualified
    found = await request("discover", {"output_type": out["type"]}, mode="search")
    assert found["cards"][0]["ref"] == registered["component_ref"]
    report = await request("plan", {"goal": goal}, mode="component")
    frozen = await request(
        "plan",
        {
            "report_ref": report["report_ref"],
            "plan_ref": report["plan_ref"],
            "budget": {"expansions": 4, "wall_ms": 5000},
        },
        mode="freeze",
    )
    job = await request("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
    status = await request("inspect", job, projection="status")
    assert status["status"] == "succeeded", status
    result = await request(
        "inspect", {"artifact_ref": status["artifact_refs"][0]}, projection="artifact"
    )
    assert json.loads(base64.b64decode(result["data_base64"])) == 9


async def exercise(send, directory):
    await author_component(send, directory)
    pendulum = await scenario(send, "cartpole")
    vehicle = await scenario(send, "line_follower")
    assert len(pendulum) == 1 and pendulum == vehicle
    await scenario(send, "line_follower", reverse=True)
    await scenario(send, "misra1a")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bin-dir", type=Path, default=Path(shutil.which("kernal") or ".venv/bin/kernal").parent
    )
    args = parser.parse_args()
    binaries = args.bin_dir.resolve()
    with TemporaryDirectory() as work:

        async def cli(message):
            completed = subprocess.run(
                [binaries / "kernal", "--workspace", Path(work) / "cli", message["action"]],
                input=json.dumps(message),
                capture_output=True,
                text=True,
                cwd=work,
            )
            if not completed.stdout:
                raise RuntimeError(
                    f"kernal exited {completed.returncode}; stdout={completed.stdout!r}; "
                    f"stderr={completed.stderr!r}; request={message!r}"
                )
            return json.loads(completed.stdout)

        await exercise(cli, Path(work))
        print(
            "CLI passed local publication, both simulations, resumed handoffs, reversed calibration and Misra1a.",
            flush=True,
        )
        server = StdioServerParameters(
            command=str(binaries / "kernal-mcp"),
            args=["--workspace", str(Path(work) / "mcp")],
            cwd=work,
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            assert {tool.name for tool in (await session.list_tools()).tools} == ACTIONS

            async def mcp(message):
                result = await session.call_tool(
                    message["action"], {k: v for k, v in message.items() if k != "action"}
                )
                if not result.structuredContent:
                    raise RuntimeError(result.content)
                return result.structuredContent

            await exercise(mcp, Path(work))
        print("MCP stdio passed the same scenarios.")


if __name__ == "__main__":
    asyncio.run(main())
