"""Cross-project impact queries use only explicitly connected raw ledgers."""

from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import unittest
from unittest.mock import patch

from noema import delivery_records, evidence, impact
from noema.ledger import Ledger
from noema.model import Component


class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.project_a = self.root / "project-a"
        self.project_b = self.root / "project-b"
        self.ledger_a = Ledger(self.project_a, self.workspace)
        self.ledger_b = Ledger(self.project_b, self.workspace)

    def add_run(self, ledger, run_name, identity):
        component = Component("urn:test:component", "sha256:revision", {}, ".")
        run = ledger.start(component, {"source": identity})["id"]
        ledger.event(run, "source_used", {"source": identity})
        ledger.save_frame(run, "root", {"sources": {"input:value": {"id": identity}}})
        ledger.finding(run, {
            "id": run_name,
            "proposition": "urn:test:proposition",
            "verdict": "pass",
            "evidence": [{"event": "event:" + identity}],
        })
        ledger.update_run(run, "completed", {"outputs": {"value": identity}})
        return run

    def test_exact_identity_reports_pointers_without_returning_field_values(self):
        identity = "urn:test:source/one"
        run_a = self.add_run(self.ledger_a, "a", identity)
        run_b = self.add_run(self.ledger_b, "b", identity)
        before_a = self.ledger_a.run(run_a)
        before_b = self.ledger_b.run(run_b)
        database_hashes = {
            path: sha256(path.read_bytes()).hexdigest()
            for path in (self.ledger_a.database, self.ledger_b.database,
                         self.ledger_a.workspace_database)
        }
        result = impact.query(self.ledger_a, identity)

        self.assertEqual(result["projects_scanned"], 2)
        self.assertEqual(result["runs_scanned"], 2)
        self.assertEqual(result["total"], 2)
        self.assertEqual({row["run"] for row in result["matches"]}, {run_a, run_b})
        self.assertTrue(any(location["pointer"] == "/inputs/source"
                            for location in result["matches"][0]["locations"]))
        self.assertTrue(all("value" not in row for row in result["matches"]))
        self.assertEqual(self.ledger_a.run(run_a), before_a)
        self.assertEqual(self.ledger_b.run(run_b), before_b)
        self.assertEqual(database_hashes, {path: sha256(path.read_bytes()).hexdigest()
                                           for path in database_hashes})

    def test_finding_support_identity_is_reported_without_scanning_component_code(self):
        run = self.add_run(self.ledger_a, "claim", "urn:test:source")
        finding = self.ledger_a.findings(run)[0]
        support = evidence.support_identity(finding)
        with patch("noema.drivers.execute", side_effect=AssertionError("Executed a driver")):
            result = impact.query(self.ledger_a, support)
        self.assertEqual(result["total"], 1)
        self.assertTrue(any(location["kind"] == "support_identity"
                            for location in result["matches"][0]["locations"]))

    def test_delivery_receipt_matches_exact_values_and_object_keys(self):
        root_component = {"id": "urn:test:component", "revision": "sha256:" + "c" * 64}
        dependency = {"id": "urn:test:dependency", "revision": "sha256:" + "d" * 64}
        manifest = {"files": {"src/compute.py": "sha256:" + "a" * 64,
                              "data/result.json": "sha256:" + "b" * 64},
                    "components": [root_component, dependency]}
        receipt = delivery_records.record(
            self.ledger_a,
            component=root_component,
            group="python",
            destination=str(self.root / "delivery"),
            manifest=manifest,
        )
        cases = [
            (receipt["id"], "/id", "value"),
            ("urn:test:component", "/component/id", "value"),
            ("sha256:" + "c" * 64, "/component/revision", "value"),
            ("python", "/group", "value"),
            (str(self.root / "delivery"), "/destination", "value"),
            (receipt["manifest_digest"], "/manifest_digest", "value"),
            (receipt["recorded_at"], "/recorded_at", "value"),
            ("src/compute.py", "/files/src~1compute.py", "key"),
            ("sha256:" + "a" * 64, "/files/src~1compute.py", "value"),
            ("urn:test:dependency", "/components/1/id", "value"),
            ("sha256:" + "d" * 64, "/components/1/revision", "value"),
        ]
        for identity, pointer, kind in cases:
            with self.subTest(identity=identity):
                result = impact.query(self.ledger_a, identity)
                self.assertEqual(result["total"], 1)
                self.assertEqual(result["delivery_records_scanned"], 1)
                match, = result["matches"]
                self.assertEqual(match["kind"], "delivery")
                self.assertEqual(match["delivery"], receipt["id"])
                self.assertIn({"record": "delivery", "pointer": pointer, "kind": kind},
                              match["locations"])
                self.assertNotIn("files", match)
        self.assertEqual(impact.query(self.ledger_a, "sha256:" + "a" * 63 + "b")["total"], 0)

    def test_same_delivery_key_rejects_a_changed_manifest(self):
        component = {"id": "urn:test:component", "revision": "sha256:" + "7" * 64}
        payload = {
            "component": component,
            "group": "python",
            "destination": str(self.root / "delivery"),
        }
        first_manifest = {"components": [component], "files": {"code.py": "sha256:" + "8" * 64}}
        delivery_records.record(self.ledger_a, **payload, manifest=first_manifest)
        changed_manifest = {"components": [component], "files": {"code.py": "sha256:" + "9" * 64}}
        with self.assertRaisesRegex(ValueError, "another manifest"):
            delivery_records.record(self.ledger_a, **payload, manifest=changed_manifest)

    def test_delivery_project_filter_uses_only_selected_registered_projects(self):
        identity = "sha256:" + "2" * 64
        first = delivery_records.record(
            self.ledger_a,
            component={"id": "urn:test:component-a", "revision": "sha256:" + "3" * 64},
            group="python", destination=str(self.root / "delivery-a"),
            manifest={"files": {"code.py": identity}},
        )
        second = delivery_records.record(
            self.ledger_b,
            component={"id": "urn:test:component-b", "revision": "sha256:" + "4" * 64},
            group="python", destination=str(self.root / "delivery-b"),
            manifest={"files": {"code.py": identity}},
        )
        result = impact.query(self.ledger_a, identity, projects=[self.project_b])
        self.assertEqual(result["projects_scanned"], 1)
        self.assertEqual(result["delivery_records_scanned"], 1)
        self.assertEqual([item["delivery"] for item in result["matches"]], [second["id"]])
        self.assertEqual(result["matches"][0]["project"], str(self.project_b))
        self.assertNotEqual(first["id"], second["id"])

    def test_delivery_and_run_matches_share_ordering_and_pagination(self):
        identity = "urn:test:shared-impact"
        run = self.add_run(self.ledger_a, "run", identity)
        receipt = delivery_records.record(
            self.ledger_a,
            component={"id": "urn:test:component", "revision": "sha256:" + "d" * 64},
            group="python",
            destination=identity,
            manifest={"files": {"output.bin": "sha256:" + "e" * 64}},
        )
        all_results = impact.query(self.ledger_a, identity)
        self.assertEqual(all_results["total"], 2)
        self.assertEqual(all_results["runs_scanned"], 1)
        self.assertEqual(all_results["delivery_records_scanned"], 1)
        self.assertEqual({item["kind"] for item in all_results["matches"]}, {"run", "delivery"})

        first = impact.query(self.ledger_a, identity, limit=1)
        second = impact.query(self.ledger_a, identity, offset=1, limit=1)
        self.assertEqual(first["next_offset"], 1)
        self.assertIsNone(second["next_offset"])
        self.assertEqual({first["matches"][0]["kind"], second["matches"][0]["kind"]},
                         {"run", "delivery"})
        self.assertEqual(impact.query(self.ledger_a, identity)["matches"], all_results["matches"])
        self.assertEqual({item.get("run") for item in all_results["matches"] if item["kind"] == "run"},
                         {run})
        self.assertEqual({item.get("delivery") for item in all_results["matches"]
                          if item["kind"] == "delivery"}, {receipt["id"]})

    def test_delivery_query_skips_missing_table_and_preserves_database_bytes(self):
        project_without_delivery = self.root / "project-without-delivery"
        ledger = Ledger(project_without_delivery, self.workspace)
        receipt = delivery_records.record(
            self.ledger_a,
            component={"id": "urn:test:component", "revision": "sha256:" + "f" * 64},
            group="python",
            destination=str(self.root / "target"),
            manifest={"files": {"code.py": "sha256:" + "1" * 64}},
        )
        databases = [self.ledger_a.database, ledger.database, self.ledger_a.workspace_database]
        before = {path: path.read_bytes() for path in databases}
        result = impact.query(self.ledger_a, receipt["id"])
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["projects_scanned"], 3)
        self.assertEqual({path: path.read_bytes() for path in databases}, before)

    def test_answer_sources_are_located_without_exposing_answer_values(self):
        identity = "urn:test:operator-log"
        run = self.add_run(self.ledger_a, "answered", "urn:test:unrelated")
        question = self.ledger_a.question(run, "source", {"prompt": "Observation source"})
        self.ledger_a.answer(question["id"], {
            "value": 17, "source": identity, "basis": "Observed locally"})

        result = impact.query(self.ledger_a, identity)
        self.assertEqual(result["total"], 1)
        self.assertTrue(any(location["record"] == "questions"
                            for location in result["matches"][0]["locations"]))
        self.assertNotIn("Observed locally", repr(result))
        self.assertNotIn('"value": 17', repr(result))

    def test_search_is_exact_and_does_not_scan_unregistered_project_directories(self):
        self.add_run(self.ledger_a, "a", "urn:test:source")
        self.add_run(self.ledger_b, "b", "urn:test:source/child")
        disconnected = Ledger(self.root / "unconnected")
        self.add_run(disconnected, "hidden", "urn:test:source")

        result = impact.query(self.ledger_a, "urn:test:source")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["projects_scanned"], 2)
        self.assertNotIn(str(disconnected.project), {row["project"] for row in self.ledger_a.workspace_projects()})
        with self.assertRaises(ValueError):
            impact.query(self.ledger_a, "urn:test:source", projects=[disconnected.project])

    def test_project_filter_and_pages_are_stable(self):
        identity = "urn:test:repeat"
        self.add_run(self.ledger_a, "a", identity)
        second = self.add_run(self.ledger_a, "b", identity)
        self.add_run(self.ledger_b, "c", identity)

        first = impact.query(self.ledger_a, identity, projects=[self.project_a], limit=1)
        next_page = impact.query(self.ledger_a, identity, projects=[self.project_a], offset=1, limit=1)
        self.assertEqual(first["total"], 2)
        self.assertEqual(first["next_offset"], 1)
        self.assertEqual(next_page["matches"][0]["run"], second)
        self.assertIsNone(next_page["next_offset"])

    def test_rejects_invalid_identity_paging_and_unconnected_paths(self):
        with self.assertRaises(ValueError):
            impact.query(self.ledger_a, " ")
        with self.assertRaises(ValueError):
            impact.query(self.ledger_a, "urn:test:x", offset=-1)
        with self.assertRaises(ValueError):
            impact.query(self.ledger_a, "urn:test:x", limit=101)
        with self.assertRaises(TypeError):
            impact.query(self.ledger_a, "urn:test:x", projects=str(self.project_a))

    def test_missing_registered_project_is_reported_without_directory_search(self):
        self.add_run(self.ledger_a, "a", "urn:test:source")
        missing = self.root / "removed-project"
        with self.ledger_a.atomic() as db:
            db.execute("INSERT INTO workspace.projects VALUES (?, ?, ?)",
                       (str(missing), str(missing / ".noema" / "ledger.sqlite3"), "now"))
        result = impact.query(self.ledger_a, "urn:test:source")
        self.assertEqual(result["unavailable_projects"], [str(missing)])

    def test_project_moved_to_another_configured_workspace_is_not_included(self):
        self.add_run(self.ledger_a, "a", "urn:test:source")
        self.add_run(self.ledger_b, "b", "urn:test:source")
        for ledger, suffix in ((self.ledger_a, "a"), (self.ledger_b, "b")):
            delivery_records.record(
                ledger,
                component={"id": "urn:test:component", "revision": "sha256:" + suffix * 64},
                group="python", destination="urn:test:source",
                manifest={"files": {"code.py": "sha256:" + "5" * 64}},
            )
        config = self.project_b / ".noema" / "project.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"format":"noema.project/1","workspace":"' +
                          str(self.root / "elsewhere") + '"}')
        result = impact.query(self.ledger_a, "urn:test:source")
        self.assertEqual(result["projects_scanned"], 1)
        self.assertEqual(result["total"], 2)
        self.assertEqual({item["kind"] for item in result["matches"]}, {"run", "delivery"})
        self.assertEqual({item["project"] for item in result["matches"]}, {str(self.project_a)})
        self.assertEqual(result["delivery_records_scanned"], 1)
