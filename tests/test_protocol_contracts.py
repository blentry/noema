"""Installed contracts must resolve offline both in the registry and on standalone MCP clients."""

from collections import Counter
import unittest

from jsonschema import Draft202012Validator

from kernal.contracts import registry, schemas, tool_schema, validate, validator
from kernal.store import Problem


def references(value):
    if isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for child in value.values():
            yield from references(child)
    if isinstance(value, list):
        for child in value:
            yield from references(child)


def selectors(variants):
    return Counter(
        tuple(
            (key, branch["properties"][key]["const"])
            for key in ("action", "mode", "projection")
            if key in branch["properties"]
        )
        for branch in variants
    )


class ProtocolContracts(unittest.TestCase):
    def test_each_transport_action_has_matching_requests_responses_and_local_mcp_pointers(self):
        actions = {"discover", "check", "freeze", "run", "submit", "inspect", "register"}
        docs = schemas()
        self.assertEqual({key[9:] for key in docs if key.startswith("protocol/")}, actions)
        branches = 0
        for action in actions:
            doc = docs["protocol/" + action]
            requests = doc["$defs"]["request"]["oneOf"]
            responses = doc["$defs"]["response"]["oneOf"]
            with self.subTest(action=action):
                self.assertEqual(selectors(requests), selectors(responses))
                self.assertTrue(all(count == 1 for count in selectors(requests).values()))
                mcp = tool_schema(action)
                Draft202012Validator.check_schema(mcp)
                self.assertEqual(len(mcp["oneOf"]), len(requests))
                for reference in references(mcp):
                    self.assertTrue(reference.startswith("#/$defs/"), reference)
                    self.assertIn(reference.removeprefix("#/$defs/"), mcp["$defs"])
            branches += len(requests)
        self.assertEqual(branches, 24)
        for document in docs.values():
            Draft202012Validator.check_schema(document)
            resolver = registry().resolver(document["$id"])
            for reference in references(document):
                resolver.lookup(reference)

    def test_standalone_mcp_and_protocol_agree_on_discovery_filters(self):
        body = {"mode": "list", "payload": {"qualified_only": True}}
        mcp = Draft202012Validator(tool_schema("discover"))
        self.assertTrue(mcp.is_valid(body))
        request = dict(body, action="discover")
        validate("protocol", request, "request")
        self.assertTrue(validator("protocol").is_valid(request))
        bad_body = dict(body, payload={"qualified_only": 1})
        self.assertFalse(mcp.is_valid(bad_body))
        with self.assertRaises(Problem):
            validate("protocol", dict(bad_body, action="discover"), "request")
        self.assertTrue(
            validator("protocol").is_valid(
                {
                    "error": {
                        "code": "unknown_action",
                        "path": "/action",
                        "message": "Unknown verb",
                    },
                    "requested_action": "future",
                }
            )
        )
