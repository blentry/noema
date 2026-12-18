"""MCP transfer paths preserve pinned provenance without activating it."""

from copy import deepcopy
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import api, components, transfer
from noema.compiler import compile_component
from noema.ledger import Ledger
from noema.model import ContractError, FORMAT, digest


class TransferTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "source-project"
        self.project.mkdir()
        self.library = self.root / "library"
        self.runtime = self.project / "program.py"
        self.runtime.write_text("def run(inputs, parameters):\n    return b'raw-output'\n")
        self.definition = {
            "format": FORMAT, "id": "urn:test:byte-run", "version": "1",
            "title": "Byte run", "scope": "Produce one fixed byte object",
            "inputs": {"n": {"concept": "urn:test:Integer", "schema": {"type": "integer"}}},
            "process": [{"id": "produce", "op": "run", "effect": "pure",
                         "driver": {"kind": "python", "source": "program.py"},
                         "inputs": {"n": {"input": "n"}}}],
            "outputs": {"raw": {"concept": "urn:test:Bytes",
                "schema": {"type": "object", "required": ["artifact"],
                           "properties": {"artifact": {"type": "string"}}},
                "binding": {"step": "produce"}}},
            "claims": [], "dependencies": {}, "cases": [],
        }
        self.run = api.advance(str(self.project), request="produce", definition=self.definition,
                               inputs={"n": 1}, detail=True)
        self.ledger = Ledger(self.project)

    def test_run_bundle_exports_selected_snapshot_and_transitive_blobs(self):
        bundle = self.root / "bundle"
        manifest = transfer.export_bundle(self.ledger, destination=bundle, runs=[self.run["run"]])
        self.assertEqual(manifest["selected_runs"], [self.run["run"]])
        self.assertIn("library.json", manifest["files"])
        self.assertGreaterEqual(len(manifest["objects"]), 2)
        object_refs = set(manifest["objects"])
        self.assertIn(self.run["outputs"]["raw"]["artifact"], object_refs)
        record = json.loads((bundle / manifest["runs"][0]).read_bytes())
        self.assertEqual(record["run"]["id"], self.run["run"])
        self.assertTrue(record["events"])
        self.assertIn("$program", record["frames"])
        self.assertIn("source_project", record)

    def test_import_keeps_raw_records_retrievable_but_does_not_create_a_run(self):
        bundle = self.root / "bundle"
        transfer.export_bundle(self.ledger, destination=bundle, runs=[self.run["run"]])
        recipient = self.root / "recipient"
        recipient.mkdir()
        receiving_ledger = Ledger(recipient)
        result = transfer.import_bundle(receiving_ledger, bundle=bundle)
        self.assertFalse(result["active_evidence"])
        self.assertEqual(len(result["run_records"]), 1)
        source = result["run_records"][0]
        raw = Path(source["path"]).read_bytes()
        self.assertEqual(digest(raw), source["ref"])
        self.assertEqual(json.loads(raw)["run"]["id"], self.run["run"])
        snapshot = result["programs"][0]["program"]
        shutil.rmtree(self.project)
        for component in snapshot["components"].values():
            self.assertTrue(Path(component["directory"]).is_relative_to(recipient))
            for name, expected in component["assets"].items():
                self.assertEqual(digest((Path(component["directory"]) / name).read_bytes()), expected)
        with receiving_ledger.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) AS total FROM runs").fetchone()["total"], 0)
            self.assertEqual(db.execute("SELECT count(*) AS total FROM findings").fetchone()["total"], 0)

    def test_missing_run_artifact_blocks_export_without_partial_bundle(self):
        fake = "sha256:" + "0" * 64
        destination = self.root / "bundle"
        with self.assertRaises(ContractError):
            components.export_bundle(components.freeze(self.definition, self.project), destination,
                                     runs=[{"artifact": fake}])
        self.assertFalse(destination.exists())

    def test_extract_uses_the_pinned_program_and_copies_fixed_assets(self):
        destination = self.root / "extracted"
        result = transfer.extract(self.ledger, run=self.run["run"], open_inputs=["n"],
                                  destination=destination)
        self.assertEqual(result["source_run"], self.run["run"])
        self.assertFalse(result["published"])
        self.assertFalse(result["activated"])
        self.assertNotIn("default", result["definition"]["inputs"]["n"])
        self.assertEqual((destination / "program.py").read_bytes(), self.runtime.read_bytes())
        loaded = components.load(destination)
        self.assertEqual(loaded.revision, result["revision"])
        self.assertEqual(loaded.assets["program.py"], digest(self.runtime.read_bytes()))

    def test_extract_keeps_actual_fixed_inputs_unless_explicitly_opened(self):
        result = transfer.extract(self.ledger, run=self.run["run"])
        self.assertEqual(result["definition"]["inputs"]["n"]["default"], 1)
        original = self.ledger.frames(self.run["run"])["$program"]
        self.assertNotIn("default", original["components"][original["root"]]["definition"]["inputs"]["n"])

    def test_extract_carries_fixed_file_bytes_only_for_retained_inputs(self):
        self.runtime.write_text("def run(inputs, parameters):\n    return inputs['n'][::-1]\n")
        definition = deepcopy(self.definition)
        definition["inputs"]["n"] = {"concept": "urn:test:Bytes", "schema": {
            "type": "object", "required": ["artifact"], "properties": {"artifact": {"type": "string"}}}}
        (self.project / "raw.bin").write_bytes(b"sample")
        run = api.advance(str(self.project), request="bytes", definition=definition,
                          inputs={"n": {"file": "raw.bin"}})
        fixed = self.root / "fixed"
        opened = self.root / "opened"
        transfer.extract(self.ledger, run=run["run"], destination=fixed)
        saved = transfer.extract(self.ledger, run=run["run"])
        self.assertEqual(saved["revision"], components.load(fixed).revision)
        transfer.extract(self.ledger, run=run["run"], destination=opened, open_inputs=["n"])
        self.assertNotIn(digest(b"sample"), components.load(opened).assets.values())
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        result = api.advance(str(receiver), request="fixed-bytes", component=str(fixed), detail=True)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"raw": {"artifact": digest(b"elpmas")}}, result)
        self.assertEqual(Ledger(receiver).get(digest(b"sample")), b"sample")
        response = api.advance(str(receiver), request="new-bytes", component=str(opened))
        self.assertEqual(response["status"], "waiting")

    def test_reused_result_exports_its_original_source_run(self):
        revised = api.advance(str(self.project), request="again", action="revise", run=self.run["run"])
        self.assertTrue(revised["reused"], revised)
        manifest = transfer.export_bundle(self.ledger, destination=self.root / "bundle",
                                          runs=[revised["run"]])
        self.assertEqual(manifest["provenance_runs"], [self.run["run"]])
        self.assertEqual(len(manifest["runs"]), 2)

    def test_extract_opens_only_the_named_step_and_keeps_original_driver_bytes(self):
        definition = deepcopy(self.definition)
        definition["process"][0]["output_contract"] = {
            key: value for key, value in definition["outputs"]["raw"].items() if key != "binding"}
        result = api.advance(str(self.project), request="second", definition=definition,
                             inputs={"n": 2})
        extracted = transfer.extract(self.ledger, run=result["run"], open_methods=["produce"])
        step = extracted["definition"]["process"][0]
        self.assertEqual(step["op"], "call")
        self.assertNotIn("driver", step)
        self.assertEqual(step["slot"]["contract"]["original"]["driver"]["source"], "program.py")
        component = components.freeze(extracted["definition"], extracted["directory"])
        self.assertEqual(component.assets["program.py"], digest(self.runtime.read_bytes()))
        compiled = compile_component(component)
        self.assertEqual([item["step"] for item in compiled.unresolved], ["produce"])

    def test_export_requires_exact_explicit_run_ids(self):
        with self.assertRaises(ContractError):
            transfer.export_bundle(self.ledger, destination=self.root / "bundle", runs=["latest"])


if __name__ == "__main__":
    unittest.main()
