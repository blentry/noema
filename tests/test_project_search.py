"""Public protocol cases for coupled choices, evidence reuse and project recovery."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from kernal.api import dispatch
from kernal.store import digest


class ProjectSearchTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.workspace = self.directory / "workspace"
        self.source = self.directory / "project.json"
        self.doc = {
            "schema": "noema.project/2",
            "target": "Find a checked value",
            "outputs": ["result"],
            "materials": {},
            "steps": [self.step("generate", "result", choices=[1, 2], costs=[1, 2])],
            "checks": [
                {
                    "id": "match",
                    "output": "result",
                    "source": "oracle.py",
                    "reference": "answer.json",
                }
            ],
            "budget": {"expansions": 400, "trials": 10, "wall_ms": 20000},
            "optimize": "cost",
        }
        (self.directory / "compute.py").write_text(
            "def run(inputs, parameters):\n"
            "    return {'value': parameters['x'] + sum(inputs.values())}\n"
        )
        (self.directory / "oracle.py").write_text(
            "def check(values, parameters):\n"
            "    return values['output'] == parameters['reference']['expected']\n"
        )
        (self.directory / "answer.json").write_text('{"expected":2}')

    def step(self, name, output, *, choices, costs, inputs=None):
        return {
            "id": name,
            "inputs": inputs or {},
            "outputs": {"value": output},
            "source": "compute.py",
            "parameters": {"x": {"choices": choices, "costs": costs}},
        }

    def request(self, action, payload, *, key=None):
        message = {"action": action, "payload": payload}
        if action != "plan":
            message["request_key"] = key or digest(uuid4().hex)
        return dispatch(self.workspace, message, self.directory)

    def begin(self):
        self.source.write_text(json.dumps(self.doc))
        response = self.request("run", {"project": "."})
        self.assertNotIn("error", response)
        return response["result"]

    def test_unknown_cheaper_candidate_prevents_optimality_claim(self):
        (self.directory / "oracle.py").write_text(
            "def check(values, parameters):\n    return None if values['output'] == 1 else True\n"
        )
        result = self.begin()
        self.assertEqual(
            [a["judgments"][0]["verdict"] for a in result["attempts"]], ["unknown", "supported"]
        )
        self.assertTrue(result["outputs"])
        self.assertIsNot(result["optimal"], True)

    def test_one_definition_processes_two_probes_with_independent_bindings(self):
        variable = {"bind": "probe"}
        readings = {}
        outputs = []
        for name, value in (("first", 2), ("second", 3)):
            subject = {"instance": "urn:probe:" + name}
            readings[name] = {"type": {"type": "reading", "subject": subject}, "file": name + ".json"}
            (self.directory / (name + ".json")).write_text(str(value))
            outputs.append({"type": "doubled", "name": name, "subject": subject})
        step = {
            "id": "double", "source": "compute.py",
            "inputs": {"input": {"type": "reading", "subject": variable}},
            "outputs": {"value": {"type": "doubled", "subject": variable}},
        }
        (self.directory / "compute.py").write_text(
            "def run(inputs, parameters):\n    return {'value': 2 * inputs['input']}\n"
        )
        self.doc.update(materials=readings, steps=[step], outputs=outputs, checks=[])
        result = self.begin()
        self.assertEqual(result["outputs"], {"first": digest(4), "second": digest(6)})
        calls = result["attempts"][0]["order"]
        self.assertEqual(len(set(calls)), 2)

    def test_exact_decimal_and_unit_contract_at_project_entry(self):
        mass = {"type": "input", "quantity_kind": "http://qudt.org/vocab/quantitykind/Temperature",
                "unit": "kg"}
        self.doc["materials"] = {"probe": {"type": mass, "file": "raw.json"}}
        (self.directory / "raw.json").write_text("1.0000000000000001")
        for unit in ("kg", "K"):
            mass.update(unit=unit, possible_output={"min": "0", "max": "1"})
            self.source.write_text(json.dumps(self.doc))
            response = self.request("plan", {"project": "."})
            self.assertEqual(response["error"]["code"], "interface_mismatch", response)

    def test_output_encoding_is_checked_before_acceptance(self):
        spec = {"type": "reading", "fields": {"/value": {"value": "number"}}}
        self.doc.update(steps=[{"id": "read", "inputs": {}, "outputs": {"value": spec},
                                "source": "compute.py"}], outputs=[spec], checks=[])
        (self.directory / "compute.py").write_text(
            "def run(inputs, parameters):\n    return {'value': b'plain text'}\n"
        )
        result = self.begin()
        self.assertFalse(result["outputs"])
        self.assertEqual(result["attempts"][0]["failure"]["kind"], "interface_mismatch")

    def test_holdout_copies_cannot_confirm_a_second_attempt(self):
        (self.directory / "alias.json").write_bytes((self.directory / "answer.json").read_bytes())
        check = self.doc["checks"][0]
        del check["reference"]
        check["holdouts"] = [{"file": f, "acquisition_id": "lab"} for f in ("answer.json", "alias.json")]
        self.source.write_text(json.dumps(self.doc))
        response = self.request("run", {"project": "."})
        if "error" in response:
            self.assertEqual(response["error"]["code"], "invalid_request")
            return
        attempts = response["result"]["attempts"]
        self.assertEqual(attempts[0]["judgments"][0]["verdict"], "refuted")
        self.assertNotIn("supported", [a["judgments"][0]["verdict"] for a in attempts])

    def test_supplying_new_holdout_starts_at_first_unused_reference(self):
        self.doc["steps"][0]["parameters"]["x"] = {"choices": [2], "costs": [1]}
        self.doc["checks"] = [{"id": "match", "output": "result"}]
        state = self.begin()
        self.assertEqual(state["judgments"][0]["verdict"], "unknown")
        claim = {
            "id": "match",
            "output": "result",
            "source": "oracle.py",
            "holdouts": [{"file": "answer.json", "acquisition_id": "lab"}],
        }
        payload = {"project_ref": state["project_ref"], "check": claim}
        key = digest("deliver independent reference")
        first = self.request("submit", payload, key=key)
        self.assertNotIn("error", first)
        self.assertEqual(self.request("submit", payload, key=key), first)
        self.assertEqual(json.loads(self.source.read_text())["checks"], [claim])
        run = self.request("resume", {"project_ref": state["project_ref"]})["result"]
        self.assertEqual(run["project_ref"], state["project_ref"])
        self.assertEqual(run["judgments"][0]["verdict"], "supported")
        self.assertEqual(self.request("run", {"project": "."})["result"]["status"], "succeeded")

    def test_joint_cost_and_new_composition_are_checked_together(self):
        self.doc["steps"] = [
            self.step("prepare", "part", choices=[1, 2], costs=[0, 4]),
            self.step("finish", "result", choices=[1, 3], costs=[0, 3], inputs={"first": "part"}),
            self.step("alternate", "result", choices=[5], costs=[9]),
        ]
        self.doc["constraints"] = [{"terms": {"prepare.x": 1, "finish.x": 1}, "op": "==", "rhs": 5}]
        (self.directory / "answer.json").write_text('{"expected":5}')
        result = self.begin()
        self.assertEqual(result["status"], "succeeded")
        self.assertIs(result["optimal"], True)
        attempt = next(a for a in result["attempts"] if a["outputs"] == result["outputs"])
        self.assertEqual(attempt["order"], ["prepare", "finish"])
        self.assertEqual(attempt["cost"], "7")
        self.assertEqual(attempt["parameters"], {"prepare": {"x": 2}, "finish": {"x": 3}})

    def test_named_measurements_keep_their_assignment_in_both_goal_orders(self):
        self.doc["materials"] = {
            name: {"type": "reading", "file": f"{name}.json"} for name in ("cold", "hot")
        }
        for name, value in (("cold", 2), ("hot", 9)):
            (self.directory / f"{name}.json").write_text(str(value))
        self.doc.update(steps=[], checks=[])
        for names in (("cold", "other"), ("other", "cold"), ("hot", "cold")):
            self.doc["outputs"] = [{"name": name, "type": "reading"} for name in names]
            self.source.write_text(json.dumps(self.doc))
            result = self.request("plan", {"project": "."})["result"]
            self.assertEqual(result["status"], "planned")
            chosen = result["search"]["selected"]["bindings"]
            self.assertEqual(
                [chosen[f"$goal/{i}"][1] for i in range(2)],
                ["hot" if name == "other" else name for name in names],
            )
        self.doc["outputs"] = [{"name": n, "type": "reading"} for n in ("left", "right")]
        self.source.write_text(json.dumps(self.doc))
        result = self.request("plan", {"project": "."})["result"]
        self.assertEqual(result["search"]["candidates"], 0)
        self.assertIn("ambiguity", {gap["kind"] for gap in result["gaps"]})

    def test_one_physical_resource_cannot_be_bound_twice_under_material_aliases(self):
        source = {
            "type": "sample",
            "resource": "consumable",
            "subject": {"instance": "urn:test:vial:a"},
        }
        self.doc["materials"] = {}
        for name, contents in (("first", "1"), ("second", "2")):
            (self.directory / f"{name}.json").write_text(contents)
            self.doc["materials"][name] = {"type": dict(source), "file": f"{name}.json"}
        required = {"type": "sample", "resource": "consumable"}
        self.doc["steps"] = [
            self.step(
                "combine", "result", choices=[1], costs=[0], inputs={"a": required, "b": required}
            )
        ]
        self.source.write_text(json.dumps(self.doc))
        result = self.request("plan", {"project": "."})["result"]
        self.assertEqual(result["search"]["candidates"], 0)
        self.doc["materials"]["second"]["type"]["subject"] = {"instance": "urn:test:vial:b"}
        self.source.write_text(json.dumps(self.doc))
        self.assertEqual(self.request("plan", {"project": "."})["result"]["status"], "planned")

    def test_register_call_uses_source_probe_and_actual_temperature_role(self):
        self.doc.update(
            steps=[
                {
                    "id": "convert",
                    "component": "ncap://local.noema/transforms/celsius_point_to_kelvin",
                    "inputs": {"value": "reading"},
                    "outputs": {"result": "converted"},
                }
            ],
            checks=[],
            outputs=["converted"],
        )
        actual = {
            "type": "reading",
            "quantity_kind": "http://qudt.org/vocab/quantitykind/Temperature",
            "unit": "Cel",
            "role": "point",
        }
        (self.directory / "temperature.json").write_text('{"value":10}')
        self.doc["materials"] = {"raw": {"type": actual, "file": "temperature.json"}}
        for bad in ({}, {"subject": {"instance": "urn:test:probe:a"}, "role": "difference"}):
            self.doc["materials"]["raw"]["type"] = dict(actual, **bad)
            result = self.begin()
            self.assertFalse(result["attempts"])
            self.assertIn("interface_mismatch", {gap["kind"] for gap in result["gaps"]})
        self.doc["materials"]["raw"]["type"] = dict(
            actual, subject={"instance": "urn:test:probe:a"}
        )
        self.doc["outputs"] = [
            {"name": "delivery", "type": "converted", "subject": {"instance": "urn:test:probe:a"}}
        ]
        result = self.begin()
        self.assertIn("delivery", result["outputs"])
        self.assertTrue(result["attempts"][0]["executions"])
        # The same published Celsius transform is also a separate invocation for probe B.
        (self.directory / "second.json").write_text('{"value":20}')
        self.doc["materials"]["second"] = {
            "file": "second.json",
            "type": dict(actual, subject={"instance": "urn:test:probe:b"}),
        }
        self.doc["outputs"].append(
            {"name": "other", "type": "converted", "subject": {"instance": "urn:test:probe:b"}}
        )
        result = self.begin()
        winning = next(a for a in result["attempts"] if a["outputs"] == result["outputs"])
        self.assertEqual(set(winning["calls"].values()), {"convert"})
        self.assertEqual(len(set(winning["executions"])), 2)
        self.assertNotEqual(result["outputs"]["delivery"], result["outputs"]["other"])
