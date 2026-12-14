"""The MCP tools expose and enforce the public request shapes."""

import asyncio
import json
import sys
from tempfile import TemporaryDirectory
import unittest

from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from noema.api import dispatch
from noema.contracts import ACTIONS, tool_schema


VALID = {
    "explore": {"query": "measurement"},
    "advance": {"request": "study/1", "want": ["urn:test:output"]},
    "open-project": {},
    "export-bundle": {"roots": ["urn:test:root"], "directory": "bundle"},
    "import-bundle": {"directory": "bundle"},
    "impact": {"graph": "urn:test:version"},
    "disposition": {
        "graph": "urn:test:version",
        "state": "withdrawn",
        "reason": "Recalibration",
        "request": "urn:test:req:1",
    },
    "publish": {"kind": "knowledge", "document": []},
    "draft-component": {"spec": {"component": "urn:test:c"}},
    "admit": {"graph": "urn:test:c", "preview": True},
    "deliver": {"graph": "urn:test:c", "implementation": "urn:test:impl", "directory": "/tmp/product"},
    "discover": {"output": "urn:test:output", "query": "sensor"},
    "draft-goal": {"goal": "urn:test:g", "requires": ["urn:test:output"],
                   "available": [{"concept": "urn:test:input", "value": {}}]},
    "propose": {"goal": "urn:test:g", "search_budget": 1},
    "check-plan": {
        "goal": "urn:test:g",
        "candidate": [{"component": "urn:test:c", "graph": "urn:test:release"}],
    },
    "run": {"plan": "urn:test:p", "execution": "urn:test:e", "inputs": {}, "max_steps": 2},
    "resume": {
        "plan": "urn:test:p",
        "execution": "urn:test:e",
        "answer": {"request": "urn:test:q", "value": 0, "respondent": "urn:test:engineer",
                   "role": "author", "basis": "measured at rest", "conditions": []},
    },
    "inspect": {},
    "blob": {"file": "measurements.tsv"},
    "classify": {"graphs": [], "timeout_seconds": 30},
    "import-model": {"model": "urn:test:model", "file": "plant.json"},
    "assess": {"case": "urn:test:case", "graphs": ["urn:test:scope"]},
}


class ProtocolContracts(unittest.TestCase):
    def test_all_action_schemas_and_invalid_envelopes(self):
        self.assertEqual(set(ACTIONS), set(VALID))
        with TemporaryDirectory() as workspace:
            for action, parameters in VALID.items():
                with self.subTest(action=action):
                    parameters = dict(parameters, project_root=workspace)
                    schema = tool_schema(action)
                    Draft202012Validator.check_schema(schema)
                    validator = Draft202012Validator(schema)
                    self.assertTrue(validator.is_valid(parameters))
                    invalid = dict(parameters, unexpected=True)
                    self.assertFalse(validator.is_valid(invalid))
                    reply = dispatch(workspace, dict(action=action, **invalid))
                    self.assertEqual(reply["error"]["code"], "invalid_request")
            for action, parameters in [
                ("publish", {"kind": "goal"}),
                ("publish", {"kind": "goal", "file": "a", "document": []}),
                ("blob", {}),
                ("blob", {"file": "a", "ref": "b"}),
                ("propose", {}),
                ("check-plan", {"goal": "urn:test:g"}),
                ("check-plan", {"goal": "urn:test:g", "candidate": ["urn:test:choice"]}),
                ("resume", {"plan": "urn:p"}),
                ("resume", dict(VALID["resume"], answer={"request": "urn:test:q", "value": 0})),
                ("resume", dict(VALID["resume"], answer=dict(VALID["resume"]["answer"], unable="missing"))),
                ("run", dict(VALID["run"], max_steps=True)),
                ("classify", {"graphs": ["urn:x", "urn:x"]}),
            ]:
                with self.subTest(action=action, parameters=parameters):
                    parameters = dict(parameters, project_root=workspace)
                    self.assertFalse(Draft202012Validator(tool_schema(action)).is_valid(parameters))
                    self.assertIn("error", dispatch(workspace, {"action": action, **parameters}))

    def test_stdio_mcp_exposes_the_schemas_and_returns_the_dispatcher_envelope(self):
        async def check(workspace):
            server = StdioServerParameters(
                command=sys.executable, args=["-m", "noema.mcp_server", "--workspace", workspace]
            )
            async with stdio_client(server) as streams, ClientSession(*streams) as session:
                hello = await session.initialize()
                self.assertEqual(hello.serverInfo.name, "noema")
                self.assertIn("open-project", hello.instructions)
                schemas = {
                    tool.name: tool.inputSchema for tool in (await session.list_tools()).tools
                }
                self.assertEqual(schemas, {action: tool_schema(action) for action in VALID})
                for args in ({"project_root": workspace}, {"project_root": workspace, "projection": "unknown"}):
                    response = await session.call_tool("inspect", args)
                    expected = dispatch(workspace, {"action": "inspect", **args})
                    self.assertEqual(response.structuredContent, expected)
                    self.assertEqual(json.loads(response.content[0].text), expected)
                    self.assertEqual(response.isError, "error" in expected)

        with TemporaryDirectory() as workspace:
            asyncio.run(asyncio.wait_for(check(workspace), timeout=60))
