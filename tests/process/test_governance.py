"""Exercise workspace impact, withdrawal and delivery through public operations."""

from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from noema import api, components
from noema.ledger import Ledger
from noema.model import ContractError, FORMAT, canonical, digest


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.project = self.root / "project-a"
        self.other = self.root / "project-b"
        self.project.mkdir()
        self.other.mkdir()
        api.open_project(str(self.project), workspace=str(self.workspace))
        api.open_project(str(self.other), workspace=str(self.workspace))
        (self.project / "compute.py").write_text(
            "def run(inputs, parameters):\n return {'value': inputs['number'] * 2}\n")
        (self.project / "check.py").write_text(
            "def check(inputs, parameters):\n return inputs['value'] <= parameters['limit']\n")
        self.definition = {
            "format": FORMAT,
            "id": "urn:test:governance",
            "version": "1",
            "title": "Governance test",
            "scope": "A deterministic arithmetic check",
            "inputs": {"number": {"concept": "urn:test:Integer",
                                    "schema": {"type": "integer"}}},
            "process": [
                {"id": "compute", "op": "run", "effect": "pure",
                 "driver": {"kind": "python", "source": "compute.py"},
                 "inputs": {"number": {"input": "number"}}},
                {"id": "check", "op": "run", "effect": "pure",
                 "driver": {"kind": "python", "source": "check.py", "function": "check",
                            "parameters": {"limit": 10}},
                 "inputs": {"value": {"step": "compute", "pointer": "/value"}}},
            ],
            "outputs": {"result": {"concept": "urn:test:Integer", "schema": {"type": "integer"},
                                      "binding": {"step": "compute", "pointer": "/value"}}},
            "claims": [{"id": "bounded", "checks": ["check"], "expected": "pass",
                        "arguments": {"number": {"input": "number"}}}],
        }

    def test_withdrawal_recheck_is_workspace_scoped_and_does_not_rewrite_findings(self):
        first = api.advance(str(self.project), detail=True, request="first",
                            definition=self.definition, inputs={"number": 3},
                            sources={"number": {"source": "urn:test:measurement-a"}})
        original = api.inspect(str(self.project), run=first["run"])["judgments"]
        ledger = Ledger(self.other, self.workspace)
        workspace_before = ledger.workspace_database.read_bytes()
        project_before = (self.project / ".noema" / "ledger.sqlite3").read_bytes()
        impact = api.operate(str(self.other), operation="impact", arguments={
            "identity": "urn:test:measurement-a"})
        self.assertEqual(impact["total"], 1, impact)
        self.assertEqual(impact["matches"][0]["run"], first["run"])
        self.assertTrue(any(item["record"] in {"events", "frames"}
                            for item in impact["matches"][0]["locations"]))
        self.assertEqual(ledger.workspace_database.read_bytes(), workspace_before)
        self.assertEqual((self.project / ".noema" / "ledger.sqlite3").read_bytes(), project_before)

        withdrawn = api.operate(str(self.other), operation="withdraw", arguments={
            "identity": "urn:test:measurement-a", "reason": "Calibration source was corrected"})
        current = api.inspect(str(self.project), run=first["run"], current=True)["current"]
        self.assertFalse(current["integrity"]["ok"], current)
        self.assertEqual(current["now"][0]["verdict"], "unknown")
        self.assertEqual(api.inspect(str(self.project), run=first["run"])["judgments"], original)
        explicit = api.operate(str(self.project), operation="recheck", arguments={"run": first["run"]})
        self.assertFalse(explicit["integrity"]["ok"], explicit)
        self.assertEqual(explicit["now"][0]["verdict"], "unknown")
        blocked = api.advance(str(self.project), detail=True, request="blocked", definition=self.definition,
                              inputs={"number": 3},
                              sources={"number": {"source": "urn:test:measurement-a"}})
        self.assertEqual(blocked["status"], "failed", blocked)
        self.assertEqual(blocked["work"], [], blocked)
        unused = deepcopy(self.definition)
        unused["inputs"]["annotation"] = {"concept": "urn:test:Annotation",
                                           "schema": {"type": "string"}}
        unaffected = api.advance(str(self.project), detail=True, request="unused-identity",
                                  definition=unused,
                                  inputs={"number": 3, "annotation": "urn:test:measurement-a"})
        self.assertEqual(unaffected["status"], "completed", unaffected)

        restored = api.operate(str(self.other), operation="restore", arguments={
            "withdrawal_id": withdrawn["id"], "reason": "Corrected calibration is verified"})
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(api.operate(str(self.project), operation="recheck",
                                     arguments={"run": first["run"]})["now"][0]["verdict"], "pass")
        history = api.operate(str(self.other), operation="withdrawals", arguments={})
        self.assertEqual([event["action"] for event in history["items"][0]["events"]], ["withdraw", "restore"])

    def test_delivery_records_pin_exact_revision_and_are_idempotent(self):
        source = self.root / "component-source"
        source.mkdir()
        (source / "compute.py").write_text(
            "def run(inputs, parameters):\n return {'value': inputs['number'] + 1}\n")
        (source / "check.py").write_text(
            "def check(inputs, parameters):\n return inputs['value'] <= parameters['limit']\n")
        (source / "LICENSE").write_text("Example license\n")
        definition = deepcopy(self.definition)
        definition.update(id="urn:test:delivered", delivery={"python": {
            "entry": "compute.py", "license": "LICENSE",
            "files": {"compute.py": "compute.py", "LICENSE": "LICENSE"}}})
        component = components.freeze(definition, source)
        library = self.root / "library"
        components.publish(component, library)
        api.open_project(str(self.project), libraries=[str(library)], workspace=str(self.workspace))
        arguments = {"component": {"id": component.id, "revision": component.revision},
                     "destination": str(self.root / "delivery"), "group": "python"}
        first = api.operate(str(self.project), operation="deliver", arguments=arguments)
        repeated = api.operate(str(self.project), operation="deliver", arguments=arguments)
        delivery = first["delivery_record"]
        self.assertEqual(delivery, repeated["delivery_record"])
        self.assertEqual(delivery["component"], {"id": component.id, "revision": component.revision})
        manifest = {key: value for key, value in first.items() if key != "delivery_record"}
        self.assertEqual(delivery["manifest_digest"], digest(canonical(manifest)))
        self.assertEqual(delivery["components"], manifest["components"])
        records = api.operate(str(self.project), operation="delivery_records", arguments={})
        self.assertEqual(records["items"], [delivery])

        impact_before = api.operate(str(self.other), operation="impact", arguments={
            "identity": component.revision,
        })
        self.assertEqual(impact_before["total"], 1, impact_before)
        self.assertEqual(impact_before["matches"][0]["kind"], "delivery")
        self.assertEqual(impact_before["matches"][0]["delivery"], delivery["id"])

        withdrawn = api.operate(str(self.other), operation="withdraw", arguments={
            "identity": component.revision, "reason": "The delivered revision requires review",
        })
        blocked_destination = self.root / "blocked-delivery"
        blocked = {**arguments, "destination": str(blocked_destination)}
        with self.assertRaises(ContractError):
            api.operate(str(self.project), operation="deliver", arguments=blocked)
        self.assertFalse(blocked_destination.exists())

        api.operate(str(self.other), operation="restore", arguments={
            "withdrawal_id": withdrawn["id"], "reason": "The revision was checked",
        })
        allowed = api.operate(str(self.project), operation="deliver", arguments=blocked)
        self.assertNotEqual(allowed["delivery_record"]["id"], delivery["id"])
        self.assertTrue(blocked_destination.joinpath("delivery.json").is_file())
        history = api.operate(str(self.project), operation="delivery_records", arguments={})
        self.assertEqual(len(history["items"]), 2)
        impact_after = api.operate(str(self.other), operation="impact", arguments={
            "identity": component.revision,
        })
        self.assertEqual(impact_after["total"], 2, impact_after)
        self.assertEqual({item["delivery"] for item in impact_after["matches"]},
                         {item["id"] for item in history["items"]})

        revised_definition = deepcopy(definition)
        revised_definition["scope"] = "The same delivery method at a revised component identity"
        revised_component = components.freeze(revised_definition, source)
        components.publish(revised_component, library)
        revised_arguments = {
            **arguments,
            "component": {"id": revised_component.id, "revision": revised_component.revision},
            "destination": str(self.root / "revised-delivery"),
        }
        revised = api.operate(str(self.project), operation="deliver", arguments=revised_arguments)
        old_revision = api.operate(str(self.other), operation="impact", arguments={
            "identity": component.revision,
        })
        new_revision = api.operate(str(self.other), operation="impact", arguments={
            "identity": revised_component.revision,
        })
        self.assertEqual(old_revision["total"], 2, old_revision)
        self.assertEqual(new_revision["total"], 1, new_revision)
        self.assertEqual(new_revision["matches"][0]["delivery"], revised["delivery_record"]["id"])
        self.assertEqual(len(api.operate(str(self.project), operation="delivery_records",
                                         arguments={})["items"]), 3)

        ledger = Ledger(self.project, self.workspace)
        with self.assertRaises(sqlite3.IntegrityError):
            with ledger.atomic() as db:
                db.execute("UPDATE delivery_records SET result = '{}' WHERE operation_key = ?",
                           (digest({"component": delivery["component"], "group": "python",
                                    "destination": str((self.root / "delivery").resolve())}),))
        with self.assertRaises(sqlite3.IntegrityError):
            with ledger.atomic() as db:
                db.execute("DELETE FROM delivery_records")


if __name__ == "__main__":
    unittest.main()
