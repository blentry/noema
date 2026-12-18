"""Exercise an installed distribution through independent MCP and CLI processes."""

import argparse
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


TOOLS = {"open_project", "discover", "advance", "inspect", "operate"}
EXPECTED_PREFIX = None


def require(condition, value):
    if not condition:
        raise AssertionError(value)


def definition():
    number = {"concept": "urn:acceptance:Integer", "schema": {"type": "integer"}}
    return {
        "format": "noema.component/1", "id": "urn:acceptance:double", "version": "1",
        "title": "Double an integer and independently check a limit",
        "scope": "Finite integers and an explicit upper bound",
        "inputs": {"x": number},
        "process": [
            {"id": "compute", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "compute.py"}, "inputs": {"x": {"input": "x"}},
             "output_contract": number},
            {"id": "check", "op": "run", "effect": "pure", "independent": True, "driver": {
                "kind": "python", "source": "check.py", "parameters": {"limit": 10}},
             "inputs": {"x": {"input": "x"}, "y": {"step": "compute"}}},
        ],
        "outputs": {"value": {**number, "binding": {"step": "compute"}}},
        "claims": [{"id": "bounded", "relation": "urn:acceptance:within-bound",
                    "scope": "urn:acceptance:integer-range", "checks": ["check"],
                    "independent": True, "arguments": {"x": {"input": "x"}, "y": {"step": "compute"}}}],
        "delivery": {"python": {"entry": "compute.py", "license": "LICENSE",
                                  "files": {"compute.py": "compute.py", "check.py": "check.py"}}},
        "cases": [{"id": "three", "basis": "Independent scalar arithmetic",
                   "inputs": {"x": 3}, "checker": {"kind": "python", "source": "oracle.py"},
                   "checker_inputs": {"value": {"output": "value"}}}],
    }


async def connect(bin_dir, root, callback):
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env.pop("PYTHONHOME", None)
    env.update(PYTHONNOUSERSITE="1", PYTHONSAFEPATH="1", PYTHONDONTWRITEBYTECODE="1")
    if EXPECTED_PREFIX is not None:
        probe = subprocess.run([str(bin_dir / "python"), "-I", "-B", "-c",
            "import importlib,json,pathlib,sys; "
            "names=['noema.api','noema.mcp_server','noema.cli','noema.model','noema.compiler','noema.evidence']; "
            "paths={name:str(pathlib.Path(importlib.import_module(name).__file__).resolve()) for name in names}; "
            "assert all(pathlib.Path(path).is_relative_to(pathlib.Path(sys.argv[1]).resolve()) for path in paths.values()), paths; "
            "print(json.dumps(paths))", str(EXPECTED_PREFIX)],
            cwd=root, env=env, text=True, capture_output=True, check=True)
        with (root.parent / "service-imports.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"project": str(root), "imports": json.loads(probe.stdout)}) + "\n")
    server = StdioServerParameters(command=str(bin_dir / "noema-mcp"), env=env, cwd=str(root))
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            require({item.name for item in tools.tools} == TOOLS, tools)

            async def call(name, **parameters):
                if name == "advance":
                    parameters.setdefault("detail", True)
                response = await session.call_tool(name, {"project_root": str(root), **parameters})
                require(not response.isError, response)
                result = response.structuredContent
                if result is None:
                    content = "".join(item.text for item in response.content if hasattr(item, "text"))
                    try:
                        result = json.loads(content)
                    except json.JSONDecodeError as error:
                        raise AssertionError({"tool": name, "content": content}) from error
                with (root.parent / "mcp-transcript.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps({"project": str(root), "tool": name,
                                          "arguments": parameters, "is_error": response.isError,
                                          "result": result}) + "\n")
                require(not response.isError, response)
                return result

            return await callback(call)


async def acceptance(bin_dir, directory):
    project, library = directory / "project", directory / "library"
    project.mkdir()
    (project / "compute.py").write_text("def run(inputs, parameters):\n return inputs['x'] * 2\n")
    (project / "check.py").write_text(
        "def run(inputs, parameters):\n return inputs['y'] == inputs['x'] + inputs['x'] and inputs['y'] <= parameters['limit']\n")
    (project / "oracle.py").write_text("def run(inputs, parameters):\n return inputs['value'] == 6\n")
    (project / "LICENSE").write_text("Acceptance fixture. Public domain.\n")
    declaration = definition()
    source = project / "component.json"
    source.write_text(json.dumps(declaration))

    async def first(call):
        opened = await call("open_project", enabled=True, libraries=[str(library)], workspace=str(directory))
        require(opened["enabled"] is True, opened)
        published = await call("operate", operation="publish", arguments={
            "component": str(source), "library": str(library)})
        require(published, published)
        found = await call("discover", concept="urn:acceptance:Integer")
        require(len(found["components"]) == 1 and found["selection_required"], found)
        page = await call("discover", concept="urn:acceptance:Integer", offset=0, limit=1)
        require(page["components"] == found["components"], page)
        require(page["pages"]["components"]["total"] == 1
                and page["pages"]["components"]["next_offset"] is None, page)
        empty = await call("discover", concept="urn:acceptance:Integer", offset=1, limit=1)
        require(empty["components"] == [] and empty["pages"]["components"]["total"] == 1, empty)
        selected = await call("inspect", component={key: page["components"][0][key]
                              for key in ("id", "revision")}, libraries=[str(library)])
        require(selected["definition"]["inputs"]["x"]["schema"] == {"type": "integer"}
                and selected["program"], selected)
        preview = await call("advance", request="preview", component=declaration["id"],
                             inputs={"x": 3}, mode="preview")
        require(preview["executed"] is False, preview)
        paused = await call("advance", request="start", component=declaration["id"],
                            inputs={"x": 3}, limits={"steps": 1})
        require(paused["status"] == "limit" and len(paused["work"]) == 1, paused)
        return paused

    paused = await connect(bin_dir, project, first)

    async def second(call):
        resumed = await call("advance", request="resume", action="resume", run=paused["run"], limits={"steps": 5})
        require(resumed["status"] == "completed" and resumed["outputs"] == {"value": 6}, resumed)
        require(resumed["acceptance"]["accepted"] is True and len(resumed["work"]) == 1, resumed)
        repeated = await call("advance", request="resume", action="resume", run=paused["run"], limits={"steps": 5})
        require(repeated == resumed, repeated)
        compact = await call("advance", request="resume", action="resume", run=paused["run"],
                             limits={"steps": 5}, detail=False)
        require(compact["run"] == resumed["run"] and compact["status"] == resumed["status"], compact)
        full = await call("inspect", run=resumed["run"], pointer="/run/detail/outputs")
        require(full["value"] == {"value": 6}, full)
        current = await call("inspect", run=resumed["run"], current=True)
        require(current["current"]["integrity"]["ok"] is True, current)
        revised = deepcopy(declaration)
        revised["process"][1]["driver"]["parameters"]["limit"] = 4
        changed = await call("advance", request="lower-limit", action="revise", run=resumed["run"], definition=revised)
        require(changed["status"] == "completed", changed)
        require(changed["acceptance"]["status"] == "violated", changed)
        require(len(changed["work"]) == 1 and len(changed["reused"]) == 1, changed)
        earlier = await call("inspect", run=resumed["run"])
        require(earlier["judgments"][0]["verdict"] == "pass", earlier)
        qualified = await call("operate", operation="qualify", arguments={"component": declaration["id"]})
        require(qualified["passed"] is True, qualified)
        delivered = await call("operate", operation="deliver", arguments={
            "component": declaration["id"], "destination": str(directory / "delivery"), "group": "python"})
        require((directory / "delivery" / "compute.py").read_bytes() == (project / "compute.py").read_bytes(), delivered)
        receipt = delivered["delivery_record"]
        repeated_delivery = await call("operate", operation="deliver", arguments={
            "component": declaration["id"], "destination": str(directory / "delivery"), "group": "python"})
        require(repeated_delivery["delivery_record"] == receipt, repeated_delivery)
        records = await call("operate", operation="delivery_records", arguments={})
        require(records["items"] == [receipt], records)
        located_delivery = await call("operate", operation="impact", arguments={
            "identity": receipt["component"]["revision"],
        })
        delivery_matches = [item for item in located_delivery["matches"]
                            if item["kind"] == "delivery"]
        require(len(delivery_matches) == 1
                and delivery_matches[0]["delivery"] == receipt["id"], located_delivery)
        exported = await call("operate", operation="export_bundle", arguments={
            "destination": str(directory / "bundle"), "runs": [resumed["run"]]})
        require(exported, exported)
        return resumed

    completed = await connect(bin_dir, project, second)

    async def first_experiment(call):
        initial = deepcopy(declaration)
        initial["id"] = "urn:acceptance:experiment"
        check = initial["process"].pop()
        claims = initial.pop("claims")
        initial.pop("cases")
        initial.pop("delivery")
        defined = await call("operate", operation="define", arguments={"definition": initial})
        result = await call("advance", request="record-experiment", definition=defined["definition"],
                            inputs={"x": 5})
        require(result["acceptance"]["accepted"] is None, result)
        checked = await call("advance", request="extend-experiment", action="revise", base=result["run"],
                             change={"append": {"process": [check], "claims": claims}})
        require(checked["acceptance"]["accepted"] is True and len(checked["work"]) == 1, checked)
        require(checked["reused"][0]["event"] == result["work"][0]["event"], checked)
        draft = await call("operate", operation="extract", arguments={"run": checked["run"],
                           "invocation": "root",
                           "open_inputs": ["x"], "destination": str(directory / "draft")})
        require(not draft["published"] and "default" not in draft["definition"]["inputs"]["x"], draft)
        return checked

    experiment = await connect(bin_dir, project, first_experiment)
    bench = directory / "bench"
    bench.mkdir()

    async def choose_method(call):
        await call("open_project", workspace=str(directory))
        candidates = await call("discover", relation="urn:acceptance:within-bound")
        lead, = [item for item in candidates["leads"] if item["run"] == experiment["run"]]
        detail = await call("operate", operation="inspect_lead", arguments={"id": lead["id"]})
        require(detail["record"]["summary"]["run"] == experiment["run"], detail)
        selected = await call("operate", operation="select_lead", arguments={
            "id": lead["id"], "purpose": "method", "reason": "Verify a new bench reading"})
        require(selected["transferred_runs"] == 0 and not selected["active_evidence"], selected)
        trial = {
            "format": declaration["format"], "id": "urn:acceptance:bench", "version": "1",
            "title": "Bench test", "scope": "One explicitly chosen test",
            "dependencies": {"method": selected["component"]},
            "process": [
                {"id": "policy", "op": "ask", "purpose": "choice", "question": "Which trial?",
                 "answer": {"schema": {"enum": ["low", "high"]}}},
                {"id": "trial", "op": "switch", "value": {"step": "policy"},
                 "cases": {label: [{"op": "call", "id": "copy", "component": "method",
                                    "inputs": {"x": {"literal": value}}}]
                           for label, value in (("low", 1), ("high", 6))},
                 "result": {"step": "copy", "pointer": "/value"}}],
            "outputs": {"value": {**declaration["inputs"]["x"], "binding": {"step": "trial"}}},
        }
        waiting = await call("advance", request="trial", definition=trial)
        require(waiting["status"] == "waiting" and not waiting["work"], waiting)
        return waiting

    waiting = await connect(bin_dir, bench, choose_method)

    async def finish_trial(call):
        recent = await call("open_project")
        require(recent["recent"][0]["run"] == waiting["run"], recent)
        result = await call("advance", request="answer", action="resume", run=waiting["run"],
                            answers=[{"question": waiting["questions"][0]["id"], "value": "high",
                                      "source": "urn:acceptance:author", "basis": "Test the bound"}])
        require(result["outputs"] == {"value": 12} and result["acceptance"]["status"] == "violated", result)
        require(len(result["work"]) == 2 and not result["reused"], result)
        current = await call("operate", operation="recheck", arguments={"run": result["run"]})
        require(current["integrity"]["ok"] and not current["changes"] and not current["reexecuted"], current)

    await connect(bin_dir, bench, finish_trial)
    target = directory / "target"
    target.mkdir()

    async def third(call):
        imported = await call("operate", operation="import_bundle", arguments={"bundle": str(directory / "bundle")})
        require(imported["active_evidence"] is False, imported)
        opened = await call("open_project", libraries=[imported["library"]], workspace=str(directory))
        require(not opened["recent"], opened)
        result = await call("advance", request="new-work", component=declaration["id"], inputs={"x": 4})
        require(result["outputs"] == {"value": 8} and len(result["work"]) == 2, result)
        require(result["acceptance"]["accepted"] is True, result)
        return result

    fresh = await connect(bin_dir, target, third)
    response = subprocess.run([str(bin_dir / "noema"), "inspect", "--project-root", str(target)],
        input=json.dumps({"run": fresh["run"], "current": True}), text=True, capture_output=True, check=True)
    inspected = json.loads(response.stdout)
    require(inspected["current"]["integrity"]["ok"] is True, inspected)
    require(completed["run"] != fresh["run"], fresh)

    governed = directory / "governed"
    governed.mkdir()

    async def record_governed_work(call):
        await call("open_project", workspace=str(directory), libraries=[str(library)])
        result = await call("advance", request="governed", component=declaration["id"], inputs={"x": 3})
        return result

    governed_run = await connect(bin_dir, governed, record_governed_work)

    async def withdraw_and_restore(call):
        located = await call("operate", operation="impact", arguments={"identity": governed_run["run"]})
        require(located["total"] == 1 and located["matches"][0]["run"] == governed_run["run"], located)
        withdrawn = await call("operate", operation="withdraw", arguments={
            "identity": governed_run["run"], "reason": "Exercise current evidence withdrawal"})
        current = await call("inspect", run=governed_run["run"], current=True)
        require(not current["current"]["integrity"]["ok"]
                and current["current"]["now"][0]["verdict"] == "unknown", current)
        history = await call("operate", operation="withdrawals", arguments={"active_only": True})
        require(len(history["items"]) == 1 and history["items"][0]["id"] == withdrawn["id"], history)
        restored = await call("operate", operation="restore", arguments={
            "withdrawal_id": withdrawn["id"], "reason": "Exercise withdrawal restoration"})
        require(restored["status"] == "restored", restored)
        recovered = await call("inspect", run=governed_run["run"], current=True)
        require(recovered["current"]["integrity"]["ok"]
                and recovered["current"]["now"][0]["verdict"] == "pass", recovered)

    await connect(bin_dir, governed, withdraw_and_restore)
    print("Installed five-tool MCP, process recovery, scoped reuse, transfer, delivery and CLI passed.")


def main():
    global EXPECTED_PREFIX
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--expected-prefix", type=Path)
    args = parser.parse_args()
    EXPECTED_PREFIX = args.expected_prefix.resolve() if args.expected_prefix is not None else None
    if args.directory is not None:
        args.directory.mkdir(parents=True, exist_ok=False)
        asyncio.run(acceptance(args.bin_dir.resolve(), args.directory.resolve()))
        return
    with TemporaryDirectory(prefix="noema-installed-acceptance-") as temporary:
        asyncio.run(acceptance(args.bin_dir.resolve(), Path(temporary)))


if __name__ == "__main__":
    main()
