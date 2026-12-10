"""Dispatcher, CLI and MCP advertise and enforce the same public action shapes."""

import asyncio
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kernal.api import dispatch
from kernal.contracts import ACTIONS, tool_schema


VALID = {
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
    "discover": {"output": "urn:test:output", "query": "sensor"},
    "propose": {"goal": "urn:test:g", "search_budget": 1},
    "check-plan": {
        "goal": "urn:test:g",
        "candidate": [{"component": "urn:test:c", "graph": "urn:test:release"}],
    },
    "run": {"plan": "urn:test:p", "execution": "urn:test:e", "inputs": {}, "max_steps": 2},
    "resume": {
        "plan": "urn:test:p",
        "execution": "urn:test:e",
        "answer": {"request": "urn:test:q", "value": 0},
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
                ("run", dict(VALID["run"], max_steps=True)),
                ("classify", {"graphs": ["urn:x", "urn:x"]}),
            ]:
                with self.subTest(action=action, parameters=parameters):
                    self.assertFalse(Draft202012Validator(tool_schema(action)).is_valid(parameters))
                    self.assertIn("error", dispatch(workspace, {"action": action, **parameters}))

    def test_stdio_mcp_exposes_the_schemas_and_returns_the_dispatcher_envelope(self):
        async def check(workspace):
            server = StdioServerParameters(
                command=sys.executable, args=["-m", "kernal.mcp_server", "--workspace", workspace]
            )
            async with stdio_client(server) as streams, ClientSession(*streams) as session:
                await session.initialize()
                schemas = {
                    tool.name: tool.inputSchema for tool in (await session.list_tools()).tools
                }
                self.assertEqual(schemas, {action: tool_schema(action) for action in VALID})
                for args in ({}, {"projection": "legacy"}):
                    response = await session.call_tool("inspect", args)
                    expected = dispatch(workspace, {"action": "inspect", **args})
                    self.assertEqual(response.structuredContent, expected)
                    self.assertEqual(json.loads(response.content[0].text), expected)
                    self.assertEqual(response.isError, "error" in expected)

        with TemporaryDirectory() as workspace:
            asyncio.run(asyncio.wait_for(check(workspace), timeout=60))

    def test_cli_reads_stdin_and_rejects_action_mismatch(self):
        with TemporaryDirectory() as workspace:
            for request, expected_code in [({}, 0), ({"action": "run"}, 1), ([], 1)]:
                proc = subprocess.run(
                    [sys.executable, "-m", "kernal", "--workspace", workspace, "inspect"],
                    input=json.dumps(request),
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(proc.returncode, expected_code, proc.stderr)
                reply = json.loads(proc.stdout)
                self.assertEqual(reply["action"], "inspect")
                if expected_code:
                    self.assertEqual(reply["error"]["code"], "invalid_request")
                else:
                    self.assertEqual(reply, dispatch(workspace, {"action": "inspect"}))
