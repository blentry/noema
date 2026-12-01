"""Discover installed component graphs, qualify them and replay engineering scenarios."""

import asyncio
import base64
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from time import monotonic
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kernal.store import digest


HERE = Path(__file__).resolve().parent


class Client:
    def __init__(self, send, directory):
        self.send = send
        self.directory = directory
        self.calls = 0

    async def request(self, action, payload, mode=None, projection=None, options=None):
        self.calls += 1
        msg = {"action": action, "payload": payload}
        if mode:
            msg["mode"] = mode
        if projection:
            msg["projection"] = projection
        if options:
            msg["options"] = options
        if action in {"register", "run", "resume", "submit"} or mode in {"change", "freeze"}:
            msg["request_key"] = digest(str(uuid.uuid4()))
        started = monotonic()
        response = await self.send(msg)
        elapsed = round(monotonic() - started, 3)
        # Keep references and requests for replay, including failures. Source definitions
        # and binary outputs remain in the content store alongside the trace.
        with (self.directory / "calls.jsonl").open("a", encoding="utf-8") as log:
            log.write(
                json.dumps(
                    {"request": msg, "elapsed_s": elapsed, "response": response},
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )
        if "error" in response:
            raise RuntimeError(f"{action} {mode or projection or ''}: {response['error']}")
        return response["result"]

    async def upload(self, path, output_port):
        uploaded = await self.request(
            "submit", {"file": str(Path(path).resolve()), "port": output_port}
        )
        return uploaded["artifact_ref"]

    async def publish(self, draft):
        reviewed = await self.request("plan", {"component": draft}, mode="validate")
        component, expected_ref = reviewed["component"], reviewed["component_ref"]
        record = await self.request("register", {"component": component}, mode="component")
        if record["component_ref"] != expected_ref:
            raise ValueError("Published reference differs from checked version")
        return component

    async def artifact(self, ref):
        data = bytearray()
        while True:
            row = await self.request(
                "inspect",
                {"artifact_ref": ref, "offset": len(data), "length": 65536},
                projection="artifact",
            )
            chunk = base64.b64decode(row["data_base64"], validate=True)
            data.extend(chunk)
            if len(data) == row["total_bytes"]:
                return bytes(data)
            if not chunk or len(data) > row["total_bytes"]:
                raise ValueError("Incomplete or overlong artifact page")


@asynccontextmanager
async def connect(transport, directory, binaries):
    workspace = directory / "workspace"
    if transport == "cli":

        async def send(message):
            proc = await asyncio.create_subprocess_exec(
                binaries / "kernal",
                "--workspace",
                workspace,
                message["action"],
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            out, err = await proc.communicate(json.dumps(message).encode())
            if not out:
                raise RuntimeError(err.decode()[-3000:])
            return json.loads(out)

        yield Client(send, directory)
    else:
        server = StdioServerParameters(
            command=str(binaries / "kernal-mcp"),
            args=["--workspace", str(workspace)],
            env=dict(os.environ),
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()

            async def send(message):
                result = await session.call_tool(
                    message["action"], {k: v for k, v in message.items() if k != "action"}
                )
                if result.structuredContent is None:
                    raise RuntimeError(str(result.content)[:3000])
                return result.structuredContent

            yield Client(send, directory)


def read_scenario(name):
    return json.loads((HERE / "scenarios" / name / "scenario.json").read_text())


def require(ok, message):
    if not ok:
        raise ValueError(message)


async def discover_system(client, scenario):
    """Read the root and its qualification package using the same cards a caller sees."""
    query = {"output_type": scenario["output_type"]}
    while True:
        page = await client.request("discover", query, mode="search")
        card = next((c for c in page["cards"] if c["id"] == scenario["root"]), None)
        if card:
            break
        if not page.get("next_cursor"):
            raise ValueError(f"System is missing from the installed catalog: {scenario['root']}")
        query = {"cursor": page["next_cursor"]}
    details = await client.request("discover", {"ref": card["ref"]}, mode="describe")
    root = details["component"]
    goal = {
        "target": root["title"],
        "outputs": root["interface"]["outputs"],
        "acceptance": [
            dict(c, evidence_kind="test", min_grade=2) for c in root["contract"]["post"]
        ],
    }
    packages = card["qualification"]["package_refs"]
    if len(packages) != 1:
        raise ValueError(f"Expected one installed qualification suite for {root['id']}: {packages}")
    return root, goal, packages[0]


async def run_case(
    client,
    name,
    scenario,
    root,
    goal,
    files,
    *,
    handoff=False,
    expected="succeeded",
    fault=None,
    failed_step=None,
    exploratory=True,
):
    refs = {}
    inputs = {p["name"]: p for p in root["interface"]["inputs"]}
    for n, filename in files.items():
        spec = dict(inputs[n], direction="out")
        if fault and n == fault["input"]:
            spec.update(fault["port"])
        refs[n] = await client.upload(HERE / "scenarios" / name / filename, spec)
    hand = scenario["handoff"]
    plan_refs = [r for n, r in refs.items() if not handoff or n != hand]
    payload = {"goal": goal, "material_refs": plan_refs, "exploratory": exploratory}
    if fault or exploratory:
        # A diagnostic or holdout exercises this system with the specified fault.
        # Normal reuse below searches the public library from the Goal alone.
        payload["component"] = root
    plan = await client.request("plan", payload, mode="component")
    if fault:
        require(
            plan["status"] == "blocked"
            and any(g["kind"] == "interface_mismatch" for g in plan["gaps"]),
            plan,
        )
        # An open search can still produce a partial route through a different root.
        alternative = await client.request(
            "plan",
            {"goal": goal, "material_refs": plan_refs, "exploratory": exploratory},
            mode="component",
        )
        full = await client.request(
            "inspect", {"report_ref": alternative["report_ref"]}, projection="report"
        )
        reasons = full.get("alternative_rejections", [])
        require(
            full["status"] == "partial"
            and any(
                r["component_ref"] == digest(root)
                and r["kind"] == "interface_mismatch"
                and r["port"] == fault["input"]
                for r in reasons
            ),
            full,
        )
        return {
            "alternative_report": alternative["report_ref"],
            "alternative_rejections": reasons,
            "plan": plan["report_ref"],
            "gaps": plan["gaps"],
            "goal": plan["goal_ref"],
            "inputs": refs,
            "status": "blocked",
        }
    if exploratory:
        require(plan["status"] in {"planned", "partial"}, plan)
    else:
        require(plan["status"] == ("partial" if handoff else "planned"), plan)
    frozen = await client.request(
        "plan",
        {
            "report_ref": plan["report_ref"],
            "plan_ref": plan["plan_ref"],
            "budget": {"wall_ms": 180000, "expansions": 64},
        },
        mode="freeze",
    )
    job = await client.request("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
    if handoff:
        waiting = await client.request("inspect", job, projection="status")
        require(waiting["status"] == "waiting" and waiting["pending_step"] == hand, waiting)
        before = await client.request(
            "inspect", {"execution_ref": job["execution_ref"]}, projection="trace"
        )
        delivery = await client.request(
            "submit", dict(**job, step_id=hand, artifact_ref=refs[hand])
        )
        require(delivery["verdict"] == "pass", delivery)
        await client.request("resume", job)
    status = await client.request("inspect", job, projection="status")
    trace = (
        await client.request("inspect", {"execution_ref": job["execution_ref"]}, projection="trace")
    )["trace"]
    verdict = await client.request("inspect", job, projection="verdict")
    require(
        status["status"] == expected,
        {"expected": expected, "status": status, "trace_reason": trace.get("reason")},
    )
    require(bool(verdict["open_obligations"]) == (expected == "failed"), verdict)
    if failed_step:
        node = next(c for c in trace["children"] if c["step_id"] == failed_step)
        require(
            node["status"] == "failed" and any(j["verdict"] == "fail" for j in node["judgments"]),
            {"expected_failed_step": failed_step, "node": node},
        )
    summary = {
        "status": status["status"],
        "execution": job["execution_ref"],
        "plan": plan["plan_ref"],
        "goal": plan["goal_ref"],
        "inputs": refs,
        "snapshot": frozen["registry_key"],
        "verdict": verdict,
        "trace": trace,
        "expected": expected,
    }
    if expected == "succeeded":
        result = json.loads(await client.artifact(status["artifact_refs"][0]))
        summary.update(result=result, artifact_ref=status["artifact_refs"][0])
    if handoff:
        committed = {
            r["step_id"]: r for r in before["trace"]["children"] if r["status"] == "succeeded"
        }
        require(committed, "Expected at least one component to finish before handoff")
        for child in trace["children"]:
            prior = committed.get(child["step_id"])
            if prior:
                require(
                    prior["judgments"] == child["judgments"],
                    "Changed evidence for a completed step",
                )
        summary.update(resumed_steps=list(committed), handoff=hand)
    return summary


async def exercise(client, transport, scenarios=("water", "scale")):
    shared, prepared, qualifications, normal_executions = {}, {}, {}, {}
    for name in scenarios:
        scenario = read_scenario(name)
        root, goal, package = await discover_system(client, scenario)
        result = await client.request("register", {"package_ref": package}, mode="qualify")
        require(result["status"] == "passed", result)
        qualifications[name] = result
        variants = [
            ("nominal", {}, dict(handoff=True)),
            ("wrong-port", {}, dict(fault=scenario["type_fault"])),
        ]
        variants.extend(
            (n["name"], n["replace"], dict(expected=n["expect"], failed_step=n["failed_step"]))
            for n in scenario["negatives"]
        )
        for label, replacements, options in variants:
            files = scenario["materials"] | replacements
            record = await run_case(client, name, scenario, root, goal, files, **options)
            (client.directory / f"{name}-{label}.json").write_text(
                json.dumps(record, indent=2, allow_nan=False) + "\n"
            )
            print(f"{transport} {name}/{label}: {record['status']}", flush=True)
            if label == "nominal":
                shared[name] = next(
                    c["component_ref"]
                    for c in record["trace"]["children"]
                    if c["step_id"] == "root/instrument"
                )
                prepared[name] = (root, goal, list(record["inputs"].values()))
                normal = await run_case(
                    client, name, scenario, root, goal, scenario["materials"], exploratory=False
                )
                require(normal["trace"]["component_ref"] == digest(root), normal["trace"])
                normal_executions[name] = normal["execution"]
    require(len(set(shared.values())) == 1, "Scenarios must reuse the same measurement component")
    shared_ref = next(iter(shared.values()))
    usage = await client.request("inspect", {"component_ref": shared_ref}, projection="usage")
    require(len(usage["reuse"]["child_uses"]) == len(normal_executions), usage)
    from .retrieval import probe

    probes = {name: await probe(client, name, *args) for name, args in prepared.items()}
    require(all(p["passed"] for p in probes.values()), probes)
    return {
        "shared_instrument": shared_ref,
        "usage": usage,
        "normal_executions": normal_executions,
        "qualifications": qualifications,
        "retrieval": probes,
        "calls": client.calls,
    }


async def run(directory, transports, binaries, scenarios=("water", "scale")):
    result = {}
    for transport in transports:
        site = directory / transport
        site.mkdir(parents=True, exist_ok=False)
        async with connect(transport, site, binaries) as client:
            result[transport] = await exercise(client, transport, scenarios)
        (directory / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    if len(result) == 2:
        require(
            result["cli"]["shared_instrument"] == result["mcp"]["shared_instrument"],
            "Transport definitions differ",
        )
    return result
