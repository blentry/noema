"""A first use must be possible from the published contract without executing code."""

import json
from unittest import TestCase

from pyoxigraph import NamedNode

from noema import authoring, knowledge, usage
from noema.graph_workspace import jsonld
from noema.material_values import MaterialMismatch, point_port
from tests.knowledge.test_authoring import spec
from tests.support.vocabulary import BASE, ProtocolCase


def load(schema, **traits):
    declaration = spec(inputs=[{"name": "data", "concept": BASE + "Data", "schema": schema, **traits}])
    draft = authoring.draft(None, spec=declaration)
    document = draft["document"]
    facts = knowledge.Facts.from_quads(NamedNode(draft["graph"]), jsonld(document))
    return facts, knowledge.read_port(facts, NamedNode(draft["graph"] + "/in/data"))[1]


WINDOW = {
    "$schema": usage.DIALECT,
    "$defs": {"tick": {"type": "number", "exclusiveMinimum": 0}},
    "description": "Report the monotonically increasing time grid in seconds.",
    "type": "object",
    "required": ["t/s", "code~raw"],
    "properties": {
        "t/s": {"type": "array", "items": {"$ref": "#/$defs/tick"}, "minItems": 2},
        "code~raw": {"type": "integer", "minimum": 0, "default": 0, "examples": [1]},
    },
    "additionalProperties": False,
}


class UsageTests(TestCase):
    def test_pointer_diagnostics_match_execution_and_never_fill_values(self):
        facts, port = load(WINDOW)
        raw = {"t/s": [1, 0, True]}
        failures = usage.issues(port, raw)
        self.assertEqual([i["pointer"] for i in failures], ["/code~0raw", "/t~1s/1", "/t~1s/2"])
        self.assertEqual([i["keyword"] for i in failures], ["required", "exclusiveMinimum", "type"])
        self.assertEqual(raw, {"t/s": [1, 0, True]})
        self.assertEqual(usage.issues(port, {"t/s": [1, 2], "code~raw": 7}), [])
        with self.assertRaises(MaterialMismatch) as caught:
            point_port(port, port, raw)
        self.assertEqual(caught.exception.issues, [{**port.witness(), **i} for i in failures])
        absent = usage.check_inputs(facts, BASE + "pair", {})
        self.assertEqual({i["pointer"] for i in absent}, {"/t~1s", "/code~0raw"})
        self.assertTrue(all(i["concept"] == BASE + "Data" and i["name"] == "data" for i in absent))
        self.assertEqual(usage.issues(port, None)[0]["keyword"], "type")
        self.assertEqual(usage.issues(port, {"t/s": [float("nan")]})[0]["pointer"], "/t~1s/0")

    def test_declared_field_uses_schema_bounds_and_rejects_disagreements(self):
        field = {"pointer": "/code~0raw", "unitCode": "1"}
        _, port = load(WINDOW, fields=[field])
        facets = port.facets[field["pointer"]]
        self.assertEqual(facets["valueType"].value, "integer")
        self.assertEqual(facets["min"], 0)
        self.assertEqual(facets["unitCode"].value, "1")
        for conflict in ({"valueType": "string"}, {"min": 1}):
            with self.assertRaisesRegex(ValueError, "conflicts"):
                load(WINDOW, fields=[{**field, **conflict}])

    def test_local_definitions_must_resolve_even_in_unused_branches(self):
        for invalid in (
            {"type": "quantity"},
            {"$schema": "https://example.org/custom"},
            {"$defs": {"x": {"$ref": "#/$defs/y"}}},
            {"items": {"$ref": "https://example.org/missing.json"}},
            {"properties": {"x": {"$ref": "file:///tmp/external.json"}}},
        ):
            with self.subTest(schema=invalid), self.assertRaises(ValueError):
                load(invalid)

    def test_discovery_does_not_change_cached_schema(self):
        _, port = load(WINDOW)
        usage.describe(port)["schema"]["required"].clear()
        _, another = load(WINDOW)
        self.assertEqual(len(usage.issues(another, {})), 2)


class PublicUsageTests(ProtocolCase):
    def test_publication_rejects_handwritten_schema_conflicts(self):
        declaration = spec(inputs=[{"name": "value", "concept": BASE + "Data", "schema": WINDOW}])
        draft = self.result("draft-component", spec=declaration)
        draft["document"]["@graph"][0]["inputPort"][0]["valueType"] = "array"
        result = self.request("publish", kind="knowledge", document=draft["document"])
        self.assertIn("conflicts", result["error"]["message"])

    def test_discovery_returns_fillable_inputs_without_inline_examples(self):
        declaration = spec(effect="pure", inputs=[{
            "name": "grid", "concept": BASE + "Grid", "schema": WINDOW,
            "protocol": "fixed", "preferGiven": True,
        }])
        draft = self.result("draft-component", spec=declaration)
        self.publish(draft["document"])
        (card,) = self.result("discover", output=BASE + "Result")["candidates"]
        self.assertEqual(card["effect"], "pure")
        (grid,) = card["usage"]["inputs"]
        self.assertEqual(grid["concept"], BASE + "Grid")
        self.assertEqual(grid["rules"], {"preferGiven": True})
        self.assertEqual(grid["schema"]["description"], WINDOW["description"])
        self.assertNotIn('"examples"', json.dumps(grid))
        self.assertEqual(card["usage"]["examples"], [])
