"""Exercise the installed CLI and MCP transports with a synthetic graph."""

import argparse
import asyncio
from base64 import b64decode
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pyoxigraph import NamedNode, RdfFormat, parse

from kernal.ontology import modules


NS = "https://w3id.org/noema/"
BASE = "urn:noema:distribution-test:"


def graph(name, nodes):
    return {"@context": {"@vocab": NS}, "@id": BASE + name, "@graph": nodes}


def invoke(binary, workspace, directory, action, *, expect_error=False, **parameters):
    result = subprocess.run(
        [binary, "--workspace", workspace, action],
        cwd=directory,
        input=json.dumps(parameters),
        capture_output=True,
        text=True,
    )
    reply = json.loads(result.stdout)
    if result.returncode != int(expect_error) or ("error" in reply) != expect_error:
        raise ValueError(f"Unexpected CLI reply ({result.returncode}): {reply}")
    return reply["error" if expect_error else "result"]


async def main(directory, binaries):
    workspace = directory / "workspace"
    cli = partial(invoke, binaries / "kernal", workspace, directory)
    if cli("discover")["candidates"]:
        raise ValueError("A new workspace must have an empty component catalog")
    installed = cli("inspect")["graphs"]
    if set(installed) != {module["graph"] for module in modules()}:
        raise ValueError(f"Unexpected initial graphs: {installed}")
    knowledge = graph(
        "knowledge",
        [
            {
                "@id": BASE + "component",
                "@type": "Component",
                "version": "1",
                "scope": {"@id": BASE + "scope"},
                "claim": {"@id": BASE + "claim", "scope": {"@id": BASE + "scope"},
                          "statement": "Return seven", "verificationMethod": "Compare with seven"},
                "provides": {"@id": BASE + "value"},
                "outputPort": {
                    "@type": "Port",
                    "portName": "answer",
                    "concept": {"@id": BASE + "value"},
                },
                "entry": {"@id": BASE + "ask"},
                "requiresCheck": {"@id": BASE + "check"},
            },
            {
                "@id": BASE + "ask",
                "@type": "External",
                "resultKey": "answer",
                "next": {"@id": BASE + "check"},
            },
            {
                "@id": BASE + "check",
                "@type": "Check",
                "guardKey": "answer",
                "equals": 7,
                "next": {"@id": BASE + "done"},
            },
            {"@id": BASE + "done", "@type": "Final"},
        ],
    )
    goal = graph(
        "goal",
        [{"@id": BASE + "goal", "@type": "Goal", "requires": {"@id": BASE + "value"}}],
    )
    (directory / "knowledge.json").write_text(json.dumps(knowledge), encoding="utf-8")
    (directory / "goal.json").write_text(json.dumps(goal), encoding="utf-8")

    preview = cli("publish", kind="knowledge", file="knowledge.json", preview=True)
    knowledge_ref = cli("publish", kind="knowledge", file="knowledge.json", review=preview["review"],
                        decision={"author": BASE + "author", "choice": "create", "reason": "Exercise CLI and MCP",
                                  "boundary": "Synthetic fixture", "evidence_limits": "One handoff"})
    goal_ref = cli("publish", kind="goal", file="goal.json")
    source = b"native wheel smoke\x00\xff"
    (directory / "sample.bin").write_bytes(source)
    uploaded = cli("blob", file="sample.bin")["ref"]
    if uploaded != "sha256:" + sha256(source).hexdigest():
        raise ValueError("Incorrect file digest")

    server = StdioServerParameters(
        command=str(binaries / "kernal-mcp"),
        args=["--workspace", str(workspace)],
        cwd=directory,
    )
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        response = await session.call_tool("discover", {"output": BASE + "value"})
        candidates = response.structuredContent["result"]["candidates"]
        if [candidate["graph"] for candidate in candidates] != [knowledge_ref["graph"]]:
            raise ValueError(candidates)
        response = await session.call_tool("blob", {"ref": uploaded})
        if b64decode(response.structuredContent["result"]["data_base64"], validate=True) != source:
            raise ValueError("MCP did not read the CLI upload")
        response = await session.call_tool("propose", {"goal": goal_ref["graph"]})
        proposal = response.structuredContent["result"]
        if proposal["status"] != "proposed" or "entry" in proposal:
            raise ValueError(proposal)
        (candidate,) = proposal["candidates"]
        calls = [{"component": BASE + "component", "graph": knowledge_ref["graph"]}]
        if candidate["calls"] != calls:
            raise ValueError(candidate)
        response = await session.call_tool(
            "check-plan", {"goal": goal_ref["graph"], "candidate": candidate["calls"]}
        )
        route = response.structuredContent["result"]
        if route["status"] != "ready":
            raise ValueError(route)
        execution = BASE + "execution"
        response = await session.call_tool(
            "run", {"plan": route["plan_graph"], "execution": execution}
        )
        waiting = response.structuredContent["result"]
        if waiting["status"] != "waiting":
            raise ValueError(waiting)

    completed = cli(
        "resume",
        plan=route["plan_graph"],
        execution=execution,
        answer={"request": waiting["request"], "value": 7},
    )
    if completed["status"] != "completed" or completed["accepted"] is not True:
        raise ValueError(completed)
    if completed["data"][BASE + "value"] != 7:
        raise ValueError(completed)
    inspected = cli("inspect", graph=execution)
    facts = parse(json.dumps(inspected["document"]), format=RdfFormat.JSON_LD)
    if not any(
        fact.predicate == NamedNode(NS + "judgment")
        and fact.object == NamedNode(completed["judgment"])
        for fact in facts
    ):
        raise ValueError("Missing judgment in inspected graph")
    if cli("inspect", graph=BASE + "absent", expect_error=True)["code"] != "invalid_request":
        raise ValueError("Unexpected error code for absent graph")
    print(
        "Empty startup, publication, blobs, proposal, checked plan, CLI/MCP handoff and judgment passed."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    with TemporaryDirectory() as temporary:
        asyncio.run(main(Path(temporary), parser.parse_args().bin_dir))
