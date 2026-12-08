"""Record native CLI or MCP requests and prepare the published workbench goals."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent


class Client:
    def __init__(self, send, directory):
        self.send = send
        self.directory = directory

    async def call(self, message):
        started = monotonic()
        reply = await self.send(message)
        row = {"request": message, "response": reply, "elapsed_s": monotonic() - started}
        with (self.directory / "calls.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        if reply.get("action") != message["action"] or ("error" in reply) == ("result" in reply):
            raise ValueError(f"Invalid response envelope: {reply}")
        return reply

    async def request(self, action, **params):
        reply = await self.call({"action": action, **params})
        if "error" in reply:
            raise ValueError(f"{action}: {reply['error']}")
        return reply["result"]


@asynccontextmanager
async def connect(transport, directory, binaries):
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    workspace = directory / "workspace"
    binaries = binaries.resolve()
    if transport == "cli":

        async def send(message):
            with NamedTemporaryFile(
                mode="w", suffix=".json", dir=directory, encoding="utf-8"
            ) as stream:
                json.dump(message, stream, allow_nan=False)
                stream.flush()
                proc = await asyncio.create_subprocess_exec(
                    binaries / "kernal",
                    "--workspace",
                    workspace,
                    message["action"],
                    "--input",
                    stream.name,
                    cwd=directory,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out, err = await proc.communicate()
            if not out:
                raise RuntimeError(err.decode())
            reply = json.loads(out)
            if proc.returncode != int("error" in reply):
                raise RuntimeError(f"Unexpected CLI exit {proc.returncode}: {err.decode()}")
            return reply

        yield Client(send, directory)
    elif transport == "mcp":
        server = StdioServerParameters(
            command=str(binaries / "kernal-mcp"),
            cwd=directory,
            args=["--workspace", str(workspace)],
            env=dict(os.environ),
        )
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            await session.initialize()

            async def send(message):
                response = await session.call_tool(
                    message["action"], {k: v for k, v in message.items() if k != "action"}
                )
                reply = response.structuredContent
                if reply is None or response.isError != ("error" in reply):
                    raise RuntimeError(f"Invalid MCP result: {response.content}")
                return reply

            yield Client(send, directory)
    else:
        raise ValueError(f"Unknown transport {transport}")


def read_scenario(name):
    return json.loads((HERE / "scenarios" / name / "scenario.json").read_bytes())


async def plan_example(client, path):
    goal = await client.request("publish", kind="goal", file=str(path.resolve()))
    return await client.request("plan", goal=goal["graph"])


async def prepare(directory, transports, binaries, scenarios=("water", "scale")):
    from .retrieval import probe

    results = {}
    for transport in transports:
        async with connect(transport, directory / transport, binaries) as client:
            results[transport] = {}
            for name in scenarios:
                site = HERE / "scenarios" / name
                fault = read_scenario(name)["type_fault"]
                nominal = await plan_example(client, site / "goal.json")
                mismatch = await plan_example(client, site / fault["goal"])
                if nominal["status"] != "ready":
                    raise ValueError(f"{name} is not ready: {nominal}")
                if mismatch["status"] != "blocked" or not any(
                    row["reason"] == fault["expect"] for row in mismatch["near_matches"]
                ):
                    raise ValueError(f"{name} fault did not produce its expected gap: {mismatch}")
                results[transport][name] = {
                    "discovery": await probe(client, name),
                    "plan": nominal,
                    "type_fault": mismatch,
                }
    return results


def handoff_documents(name, scenario, component, goal):
    """Expose the issued missing material as a request before invoking the selected system."""
    prefix = f"urn:noema:workbench:{name}:handoff:"

    def iri(local):
        return {"@id": prefix + local}

    def graph(local, nodes):
        return {"@context": {"@vocab": "https://w3id.org/noema/"}, **iri(local), "@graph": nodes}

    scope = iri("scope")
    checks = goal["@graph"][0]["requiresCheck"]
    withheld = scenario["handoff"]
    available = [
        v
        for v in goal["@graph"][0]["available"]
        if v["@id"] != scenario["input_concepts"][withheld]
    ]
    version = component["graph"]
    # The source paths and units live in the published system. Its entry accepts local port names.
    inputs = [{"portName": port, "dataKey": port} for port in scenario["materials"]]
    outputs = [{"@id": scenario["output"]}]
    knowledge = graph(
        "knowledge:1",
        [
            {
                **iri("component"),
                "@type": "Component",
                "version": "1",
                "scope": scope,
                "contract": iri("contract"),
                "usesGraph": {"@id": version},
                "provides": outputs,
                "entry": iri("ask"),
                "requiresCheck": checks,
                "requires": available,
                "inputPort": [
                    {"portName": name, "concept": {"@id": concept}}
                    for name, concept in scenario["input_concepts"].items()
                    if name != withheld
                ],
                "outputPort": {"portName": scenario["output_port"], "concept": outputs[0]},
            },
            {**iri("ask"), "@type": "External", "resultKey": withheld, "next": iri("invoke")},
            {
                **iri("invoke"),
                "@type": "Invoke",
                "invokes": {"@id": component["component"]},
                "usesGraph": {"@id": version},
                "input": inputs,
                "next": iri("done"),
            },
            {**iri("done"), "@type": "Final"},
        ],
    )
    request = graph(
        "goal:1",
        [
            {
                **iri("request"),
                "@type": "Goal",
                "scope": scope,
                "requires": outputs,
                "available": available,
                "requiresCheck": checks,
            }
        ],
    )
    return knowledge, request


async def replay(client, name):
    from uuid import uuid4
    from pyoxigraph import Literal, NamedNode, RdfFormat, Store

    site = HERE / "scenarios" / name
    scenario = read_scenario(name)
    goal = json.loads((site / "goal.json").read_bytes())
    cards = (await client.request("discover", output=scenario["output"]))["candidates"]
    (component,) = [
        c
        for c in cards
        if c["component"] == scenario["root"] and c["graph"] == scenario["revision"]
    ]
    knowledge, request = handoff_documents(name, scenario, component, goal)
    await client.request("publish", kind="knowledge", document=knowledge)
    published = await client.request("publish", kind="goal", document=request)
    route = await client.request("plan", goal=published["graph"])
    if route["status"] != "ready":
        raise ValueError(f"Scenario has no selected route: {route}")
    results = {}
    for case in [{"name": "nominal", "replace": {}, "expect": "completed"}, *scenario["negatives"]]:
        files = scenario["materials"] | case["replace"]
        inputs = {k: json.loads((site / filename).read_bytes()) for k, filename in files.items()}
        answer = inputs.pop(scenario["handoff"])
        execution = {"plan": route["plan_graph"], "execution": uuid4().urn}
        initial = {scenario["input_concepts"][k]: v for k, v in inputs.items()}
        waiting = await client.request("run", **execution, inputs=initial)
        if waiting["status"] != "waiting":
            raise ValueError(f"Expected an outstanding material request: {waiting}")
        result = await client.request(
            "resume", **execution, answer={"request": waiting["request"], "value": answer}
        )
        if result["status"] != case["expect"] or result["accepted"] != (
            case["expect"] == "completed"
        ):
            raise ValueError(f"Unexpected result for {case['name']}: {result}")
        if "expected_check" in case:
            facts = Store()
            trace = await client.request("inspect", graph=result["execution"])
            facts.load(input=json.dumps(trace["document"]), format=RdfFormat.JSON_LD)
            ns = "https://w3id.org/noema/"
            events = {
                q.subject
                for q in facts.quads_for_pattern(
                    None, NamedNode(ns + "state"), NamedNode(case["expected_check"]), None
                )
            }
            failed = {
                q.subject
                for q in facts.quads_for_pattern(
                    None, NamedNode(ns + "outcome"), Literal("fail"), None
                )
            }
            if not events & failed:
                raise ValueError(f"{case['name']} did not fail its specified check")
        results[case["name"]] = {
            k: result[k] for k in ("plan", "execution", "judgment", "status", "accepted")
        }
    return results
