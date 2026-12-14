"""Exercise two engineering projects through installed stdio MCP processes."""

import argparse
import asyncio
from base64 import b64decode
from contextlib import asynccontextmanager
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pyoxigraph import NamedNode, RdfFormat, parse

from noema.ontology import modules


NS = "https://w3id.org/noema/"
BASE = "urn:noema:distribution-test:"


def graph(name, nodes):
    return {"@context": {"@vocab": NS}, "@id": BASE + name, "@graph": nodes}


@asynccontextmanager
async def connect(binary, workspace, root):
    server = StdioServerParameters(command=str(binary), args=["--workspace", str(workspace)])
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        hello = await session.initialize()
        assert hello.serverInfo.name == "noema" and "open-project" in hello.instructions
        assert hello.capabilities.resources is None

        async def call(action, *, expect_error=False, **params):
            response = await session.call_tool(action, dict(params, project_root=str(root)))
            assert response.isError == expect_error, response.content
            return response.structuredContent["error" if expect_error else "result"]

        yield call


async def main(directory, binaries):
    workspace = directory / "workspace"
    first, second = directory / "bench", directory / "report"
    first.mkdir()
    second.mkdir()
    binary = binaries / "noema-mcp"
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
                    "@id": BASE + "answer-port",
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
                "question": "What value was recorded?",
                "answerPort": {"@id": BASE + "answer-port"},
                "respondentRole": "author",
                "acceptanceBasis": "Compare to the fixture log",
                "onUnable": "reject",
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
    (first / "knowledge.json").write_text(json.dumps(knowledge), encoding="utf-8")
    source = b"native wheel smoke\x00\xff"
    (first / "sample.bin").write_bytes(source)
    (second / "sample.bin").write_bytes(b"second project")
    async with connect(binary, workspace, first) as a, connect(binary, workspace, second) as b:
        project_a, project_b = await asyncio.gather(a("open-project"), b("open-project"))
        assert project_a["project_id"] != project_b["project_id"]
        assert not (await a("discover"))["candidates"]
        assert set((await a("inspect"))["graphs"]) == {module["graph"] for module in modules()}
        draft = {"kind": "knowledge", "file": str(first / "knowledge.json")}
        publication = await a("publish", **draft)
        assert not (await b("discover"))["candidates"]
        preview = await a("admit", graph=publication["graph"], preview=True)
        preview_files = preview["library_files"]
        assert preview["preview"] and isinstance(preview_files, list) and preview_files
        assert all(isinstance(name, str) and not Path(name).is_absolute() for name in preview_files)
        release = await a("admit", graph=publication["graph"], review=preview["review"], decision={
            "author": BASE + "author", "choice": "create", "reason": "Check cross-project reuse",
            "boundary": "Synthetic fixture", "evidence_limits": "One handoff"})
        assert release["library_files"] == preview_files
        assert all((workspace / "library" / name).is_file() for name in preview_files)
        ref = (await a("blob", file=str(first / "sample.bin")))["ref"]
        other = (await b("blob", file=str(second / "sample.bin")))["ref"]
        assert ref == "urn:noema:blob:sha256:" + sha256(source).hexdigest() and other != ref
        assert b64decode((await a("blob", ref=ref))["data_base64"]) == source
        await b("blob", ref=ref, expect_error=True)
        candidate, = (await b("discover", output=BASE + "value"))["candidates"]
        assert candidate["graph"] == release["graph"]
        output, = candidate["ports"]["output"]
        request = await b("draft-goal", goal=BASE + "goal",
                          requires=[{"graph": output["graph"], "port": output["port"]}])
        assert request["missing_values"] == [] and request["inputs"] == {}
        goal_ref = await b("publish", kind="goal", document=request["document"])
        proposal = await b("propose", goal=goal_ref["graph"])
        assert proposal["status"] == "proposed" and "entry" not in proposal
        candidate, = proposal["candidates"]
        assert proposal["selected"] is None
        assert candidate["calls"] == [{"component": BASE + "component", "graph": release["graph"]}]
        route = await b("check-plan", goal=goal_ref["graph"], candidate=candidate["calls"])
        assert route["status"] == "ready"
        execution = BASE + "execution"
        waiting = await b("run", plan=route["plan_graph"], execution=execution)
        assert waiting["status"] == "waiting"

    async with connect(binary, workspace, second) as b:
        completed = await b("resume", plan=route["plan_graph"], execution=execution, answer={
            "request": waiting["request"], "value": 7, "role": "author",
            "respondent": BASE + "author", "basis": "Fixture log, line 1", "conditions": [],
        })
        inspected = await b("inspect", graph=execution)
        error = await b("inspect", graph=BASE + "absent", expect_error=True)
        assert error["code"] == "invalid_request"
    if completed["status"] != "completed" or completed["accepted"] is not True:
        raise ValueError(completed)
    if completed["data"][BASE + "value"] != 7:
        raise ValueError(completed)
    facts = parse(json.dumps(inspected["document"]), format=RdfFormat.JSON_LD)
    if not any(
        fact.predicate == NamedNode(NS + "judgment")
        and fact.object == NamedNode(completed["judgment"])
        for fact in facts
    ):
        raise ValueError("Missing judgment in inspected graph")
    print("Shared knowledge, independent files, cross-process recovery and judgment passed.")



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    with TemporaryDirectory() as temporary:
        asyncio.run(main(Path(temporary), parser.parse_args().bin_dir))
