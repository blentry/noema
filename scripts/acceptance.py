"""Exercise an installed CLI and MCP server with one synthetic handoff."""

import argparse
import asyncio
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from pyoxigraph import NamedNode, RdfFormat, parse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.runner import connect  # noqa: E402

NS = "https://w3id.org/noema/"
BASE = "urn:noema:distribution-test:"
DEFAULT = "ncap://workbench.local/systems/scale"


def iri(local):
    return {"@id": BASE + local}


def graph(name, nodes):
    return {"@context": {"@vocab": NS}, **iri(name), "@graph": nodes}


def require(condition, message):
    if not condition:
        raise ValueError(message)


async def smoke(directory, binaries):
    source = b"native wheel smoke\x00\xff"
    (directory / "sample.bin").write_bytes(source)
    knowledge = graph(
        "knowledge",
        [
            {
                **iri("component"),
                "@type": "Component",
                "version": "1",
                "scope": iri("scope"),
                "contract": iri("contract"),
                "provides": iri("value"),
                "outputPort": {"portName": "answer", "concept": iri("value")},
                "entry": iri("ask"),
                "requiresCheck": iri("check"),
            },
            {**iri("ask"), "@type": "External", "resultKey": "answer", "next": iri("check")},
            {
                **iri("check"),
                "@type": "Check",
                "guardKey": "answer",
                "equals": 7,
                "next": iri("done"),
            },
            {**iri("done"), "@type": "Final"},
        ],
    )
    goal = graph("goal", [{**iri("request"), "@type": "Goal", "requires": iri("value")}])
    (directory / "goal.json").write_text(json.dumps(goal))
    async with connect("cli", directory, binaries) as cli:
        cards = await cli.request("discover", output="urn:noema:type:scale_report")
        default = next(c for c in cards["candidates"] if c["component"] == DEFAULT)
        default_graph = await cli.request("inspect", graph=default["graph"])
        facts = list(parse(json.dumps(default_graph["document"]), format=RdfFormat.JSON_LD))
        require(
            any(
                q.subject == NamedNode(DEFAULT) and q.predicate == NamedNode(NS + "entry")
                for q in facts
            ),
            "Default graph lacks an executable component",
        )
        ref = next(
            q.object.value.removeprefix("urn:noema:blob:")
            for q in facts
            if q.predicate == NamedNode(NS + "source")
        )
        await cli.request("publish", kind="knowledge", document=knowledge)
        goal_ref = (await cli.request("publish", kind="goal", file="goal.json"))["graph"]
        uploaded = (await cli.request("blob", file="sample.bin"))["ref"]
        require(uploaded == "sha256:" + sha256(source).hexdigest(), "Incorrect file digest")
    async with connect("mcp", directory, binaries) as mcp:
        require(
            b64decode((await mcp.request("blob", ref=uploaded))["data_base64"]) == source,
            "MCP did not read the CLI upload",
        )
        raw = b64decode((await mcp.request("blob", ref=ref))["data_base64"], validate=True)
        require("sha256:" + sha256(raw).hexdigest() == ref, "Installed source pin mismatch")
        route = await mcp.request("plan", goal=goal_ref)
        require(route["status"] == "ready", str(route))
        execution = {"plan": route["plan_graph"], "execution": BASE + "execution"}
        waiting = await mcp.request("run", **execution)
        require(waiting["status"] == "waiting", str(waiting))
    async with connect("cli", directory, binaries) as cli:
        completed = await cli.request(
            "resume", **execution, answer={"request": waiting["request"], "value": 7}
        )
        require(
            completed["accepted"] is True and completed["data"][BASE + "value"] == 7, str(completed)
        )
        inspected = await cli.request("inspect", graph=execution["execution"])
        require(
            any(
                q.object == NamedNode(completed["judgment"])
                for q in parse(json.dumps(inspected["document"]), format=RdfFormat.JSON_LD)
            ),
            "Missing judgment in inspected graph",
        )
        invalid = await cli.call({"action": "inspect", "graph": BASE + "absent"})
        require("error" in invalid, "Missing graph must produce an error")
    print("Installed defaults, source blob, CLI, MCP, handoff, judgment and error envelope passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    with TemporaryDirectory() as temp:
        asyncio.run(smoke(Path(temp), parser.parse_args().bin_dir))
