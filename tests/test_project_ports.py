"""Project declarations preserve type facts across names, encodings and route selection."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch


class ProjectPortTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)

    def setUp(self):
        self.doc = {
            "schema": "noema.project/2", "target": "Deliver a reading", "outputs": ["reading"],
            "materials": {}, "steps": [], "checks": [],
            "budget": {"expansions": 100, "trials": 10, "wall_ms": 30000},
        }

    def plan(self):
        (self.root / "project.json").write_text(json.dumps(self.doc))
        return dispatch(self.root / "db", {"action": "plan", "payload": {"project": "."}}, self.root)

    def test_named_structures_are_refined_recursively(self):
        self.doc["ports"] = {"sample": {"type": "reading", "fields": {"/temp": {"value": "number"}}}}
        use = {"type": "sample", "fields": {"/tick": {"value": "integer"}}}
        self.doc["materials"] = {"raw": {"type": use, "file": "reading.json"}}
        data = self.root / "reading.json"
        data.write_text('{"tick": 23}')
        self.assertEqual(self.plan()["error"]["code"], "interface_mismatch")
        data.write_text('{"tick": 23, "temp": 8.6}')
        self.assertEqual(self.plan()["result"]["status"], "planned")
        use["fields"]["/temp"] = {"value": "string"}
        self.assertEqual(self.plan()["error"]["code"], "interface_mismatch")

    def test_invalid_declarations_and_port_direction_fail_at_load(self):
        for declaration in ({"type": "reading", "fields": []}, {"type": "reading", "name": "!"}):
            self.doc["ports"] = {"sample": declaration}
            with self.subTest(declaration=declaration):
                self.assertEqual(self.plan()["error"]["code"], "invalid_request")
        self.doc["ports"] = {"source": {"type": "reading", "direction": "in"}}
        self.doc["outputs"] = ["source"]
        self.assertEqual(self.plan()["error"]["code"], "interface_mismatch")

    def test_feasibility_precedes_preference_for_matching_output_name(self):
        self.doc["outputs"] = [{"name": "reading", "type": "number"}]
        (self.root / "source.py").write_text("def run(inputs, parameters): return {}")
        self.doc["steps"] = [
            {"id": "named", "inputs": {"missing": "missing"}, "outputs": {"reading": "number"}, "source": "source.py"},
            {"id": "also", "inputs": {}, "outputs": {"report": "number"}, "source": "source.py"},
        ]
        self.assertEqual(self.plan()["result"]["search"]["selected"]["order"], ["also"])
        self.doc["steps"][0]["inputs"] = {}
        self.assertEqual(self.plan()["result"]["search"]["selected"]["order"], ["named"])

    def test_registered_binary_material_supplies_an_explicit_byte_port(self):
        typ = "urn:noema:type:cantilever_step"
        self.doc["outputs"] = [{"name": "geometry", "type": typ, "encoding": "bytes"}]
        self.doc["materials"] = {"step": {"type": typ, "file": "geometry.step"}}
        (self.root / "geometry.step").write_bytes(b"ISO-10303-21;\n")
        result = self.plan()["result"]
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["search"]["selected"]["bindings"]["$goal/0"], ["material", "step"])
