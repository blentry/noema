"""Author a local component, publish, search, pin, stream and resume via the public API."""

from base64 import b64decode
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from kernal.store import digest
from tests.vocabulary_fixtures import ARTIFACTS, TYPE, register


class LocalProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.workspace = self.base / "workspace"
        register(self.workspace, artifacts=ARTIFACTS)

    def call(self, action, payload, *, mode=None, projection=None, key=None, **extra):
        message = dict(action=action, payload=payload, **extra)
        if mode:
            message["mode"] = mode
        if projection:
            message["projection"] = projection
        if key or action in {"run", "resume", "submit", "register"} or mode in {"freeze", "change"}:
            message["request_key"] = digest(key or message)
        return dispatch(self.workspace, message, self.base)

    def result(self, *args, **kwargs):
        envelope = self.call(*args, **kwargs)
        self.assertNotIn("error", envelope, envelope)
        return envelope["result"]

    def test_local_definition_publication_and_run(self):
        source = self.base / "measure.py"
        source.write_text("def run(inputs, parameters):\n    return {'width': 12}\n")
        code = self.result(
            "submit",
            {
                "file": source.name,
                "port": {"name": "code", "direction": "out", "type": TYPE + "python_source"},
            },
        )
        checked = {
            "check_ref": "urn:noema:check:output.present",
            "parameters": {"port": "width"},
        }
        port = {"name": "width", "type": TYPE + "measured_width", "direction": "out"}
        draft = {
            "schema": "noema.component/3",
            "id": "ncap://personal.lab/geometry/width",
            "version": "1.0.0",
            "title": "Measure width",
            "summary": "Width result for a fixed sample",
            "status": "draft",
            "interface": {"inputs": [], "outputs": [port]},
            "contract": {"pre": [], "post": [checked]},
            "license": "LicenseRef-Local",
            "provenance": {"ref": code["blob_ref"]},
            "effects": ["exec"],
            "realizations": [
                {
                    "id": "measure",
                    "kind": "bound",
                    "binding": {"type": "python", "function": "run"},
                    "executor_digest": code["blob_ref"],
                }
            ],
        }
        approved = self.result("plan", {"component": draft}, mode="validate")["component"]
        old = self.result("discover", {}, mode="describe")["registry_key"]
        first = self.result("register", {"component": approved}, mode="component", key="publish")
        self.assertEqual(
            first, self.result("register", {"component": approved}, mode="component", key="publish")
        )
        changed = dict(approved, version="1.1.0")
        self.assertEqual(
            self.call("register", {"component": changed}, mode="component", key="publish")["error"][
                "code"
            ],
            "key_conflict",
        )
        self.assertEqual(
            self.call("register", {"component": changed}, mode="component")["error"]["code"],
            "guarantee_shortfall",
        )
        self.assertEqual(
            self.result(
                "discover", {"registry_key": old, "output_type": TYPE + "measured_width"}, mode="search"
            )["cards"],
            [],
        )
        (card,) = self.result(
            "discover", {"query": "width", "output_type": TYPE + "measured_width"}, mode="search"
        )["cards"]
        self.assertEqual(card["ref"], first["component_ref"])
        doc = self.result("discover", {"ref": card["ref"]}, mode="describe")["component"]
        self.assertEqual(doc, approved)
        goal = {
            "target": "Measure the sample",
            "outputs": [port],
            "acceptance": [dict(checked, evidence_kind="test", min_grade=2)],
        }
        standard = self.result("plan", {"goal": goal}, mode="component")
        self.assertEqual(standard["status"], "blocked")
        self.assertIn("guarantee_shortfall", [gap["kind"] for gap in standard["gaps"]])
        report = self.result("plan", {"goal": goal, "exploratory": True}, mode="component")
        self.assertEqual(report["purpose"], "exploratory")
        frozen = self.result(
            "plan",
            {
                "plan_ref": report["plan_ref"],
                "report_ref": report["report_ref"],
                "budget": {"expansions": 10, "wall_ms": 5000},
            },
            mode="freeze",
        )
        job = self.result("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        status = self.result("inspect", job, projection="status")
        self.assertEqual(status["status"], "succeeded", status)
        artifact = self.result(
            "inspect", {"artifact_ref": status["artifact_refs"][0]}, projection="artifact"
        )
        self.assertEqual(json.loads(b64decode(artifact["data_base64"])), 12)
        recent = self.result("discover", {}, mode="describe")["recent"]
        self.assertIn({"kind": "execution", "ref": job["execution_ref"]}, recent)

    def test_partial_fallback_explains_rejected_complete_system(self):
        goal = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/science/cartpole.goal.json"
            ).read_text()
        )
        file = self.base / "direction.json"
        file.write_text('{"sign":1}')
        source = {"name": "calibration", "direction": "out", "type": TYPE + "voltmeter"}
        upload = self.result("submit", {"file": file.name, "port": source})
        payload = {"goal": goal, "material_refs": [upload["artifact_ref"]], "exploratory": True}
        report = self.result("plan", payload, mode="component", options={"default_report_budget": 32768})
        self.assertEqual(report["status"], "partial")
        self.assertIn("missing_material", [gap["kind"] for gap in report["gaps"]])
        (reason,) = report["alternative_rejections"]
        self.assertEqual((reason["port"], reason["kind"]), ("calibration", "interface_mismatch"))
        self.assertIn("sensor_calibration", reason["detail"])
        self.assertIn("voltmeter", reason["detail"])
        provider = self.result("discover", {"ref": reason["component_ref"]}, mode="describe")[
            "component"
        ]
        self.assertTrue(provider["id"].endswith("/cartpole"))

        from kernal.store import encode

        compact_bytes = len(
            encode({k: v for k, v in report.items() if k != "alternative_rejections"})
        )
        summary = self.result(
            "plan", payload, mode="component", options={"default_report_budget": compact_bytes}
        )
        self.assertNotIn("alternative_rejections", summary)
        self.assertTrue(summary["more_details"])
        detailed = self.result(
            "inspect", {"report_ref": summary["report_ref"]}, projection="report"
        )
        self.assertEqual(report, detailed)

        strict = self.result("plan", dict(payload, component=provider), mode="component")
        self.assertEqual(strict["status"], "blocked")
        self.assertNotIn("alternative_rejections", strict)
        fixed = self.result(
            "submit",
            {"file": file.name, "port": dict(source, type="urn:noema:type:sensor_calibration")},
        )
        resolved = self.result(
            "plan", {"goal": goal, "material_refs": [fixed["artifact_ref"]], "exploratory": True}, mode="component"
        )
        self.assertIn(resolved["status"], {"planned", "partial"})
        self.assertNotIn("alternative_rejections", resolved)

    def test_protocol_diagnostics_and_snapshot_pagination(self):
        self.assertEqual(
            dispatch(self.workspace, {"action": "future"})["error"]["code"], "unknown_action"
        )
        page = self.result("discover", {}, mode="list")
        second = self.result("discover", {"cursor": page["next_cursor"]}, mode="list")
        self.assertEqual(second["registry_key"], page["registry_key"])
        self.assertFalse({c["ref"] for c in page["cards"]} & {c["ref"] for c in second["cards"]})
        self.assertIn(
            "error",
            self.call("discover", {"cursor": page["next_cursor"], "category": "math"}, mode="list"),
        )

    def test_unknown_material_and_semantic_goal_scope(self):
        goal = {
            "target": "Obtain a result",
            "outputs": [
                {"name": "result", "type": TYPE + "unavailable_result", "direction": "out"}
            ],
            "acceptance": [
                {
                    "check_ref": "urn:noema:check:output.present",
                    "min_grade": 1,
                    "evidence_kind": "test",
                }
            ],
        }
        partial = self.result(
            "plan", {"goal": goal, "budget": {"expansions": 1, "wall_ms": 5000}}, mode="component"
        )
        self.assertEqual(partial["status"], "unknown")
        full = self.result(
            "plan",
            {
                "report_ref": partial["report_ref"],
                "delta": {
                    "op": "more_search",
                    "additional_budget": {"expansions": 200, "wall_ms": 5000},
                },
            },
            mode="component",
        )
        self.assertEqual(full["gaps"][0]["kind"], "missing_capability")
        gap = self.result(
            "inspect",
            {"report_ref": full["report_ref"], "gap_ref": full["gaps"][0]["gap_ref"]},
            projection="gap",
        )
        self.assertEqual(gap["scope"]["search_state"], "complete")
        self.assertIn("error", self.call("submit", {"file": "no-file", "port": goal["outputs"][0]}))
        self.assertIn(
            "error",
            self.call("plan", {"goal": goal, "method_refs": [digest("unknown")]}, mode="component"),
        )

    def test_budget_extension_resumes_committed_nodes_once(self):
        goal = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/science/misra1a.goal.json").read_text()
        )
        report = self.result("plan", {"goal": goal, "exploratory": True}, mode="component")
        frozen = self.result(
            "plan",
            {
                "plan_ref": report["plan_ref"],
                "report_ref": report["report_ref"],
                "budget": {"expansions": 1, "wall_ms": 5000},
            },
            mode="freeze",
        )
        job = self.result("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        paused = self.result("inspect", job, projection="status")
        self.assertEqual(paused["stop_reason"], "budget_exhausted")
        resume = dict(**job, additional_budget={"expansions": 4, "wall_ms": 5000})
        self.assertEqual(job, self.result("resume", resume, key="resume"))
        after = self.result("inspect", job, projection="status")
        self.assertEqual(after["status"], "succeeded")
        self.assertEqual(job, self.result("resume", resume, key="resume"))
        self.assertEqual(after, self.result("inspect", job, projection="status"))

    def test_edit_one_call_in_project_without_changing_catalog(self):
        goal = json.loads(
            (
                Path(__file__).resolve().parents[1] / "examples/science/cartpole.goal.json"
            ).read_text()
        )
        first = self.result("plan", {"goal": goal, "exploratory": True}, mode="component")
        full = self.result("inspect", {"report_ref": first["report_ref"]}, projection="report")
        root = self.result("discover", {"ref": full["cards"][0]["ref"]}, mode="describe")[
            "component"
        ]
        sensor = next(
            pin for pin in root["realizations"][0]["children"] if pin["call_id"] == "sensor"
        )
        original = self.result("discover", {"ref": sensor["digest"]}, mode="describe")["component"]
        replacement = dict(
            original,
            status="draft",
            id="ncap://project.lab/control/revised_sensor",
            title="Project calibration",
        )
        edited = self.result(
            "plan",
            {
                "report_ref": first["report_ref"],
                "exploratory": True,
                "delta": {
                    "op": "replace_subgraph",
                    "node_id": "root/sensor",
                    "component": replacement,
                },
            },
            mode="component",
        )
        self.assertEqual(edited["scope"]["registry_key"], first["scope"]["registry_key"])
        self.assertNotEqual(edited["plan_ref"], first["plan_ref"])
        frozen = self.result(
            "plan",
            {
                "report_ref": edited["report_ref"],
                "plan_ref": edited["plan_ref"],
                "budget": {"expansions": 30, "wall_ms": 5000},
            },
            mode="freeze",
        )
        run = self.result("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        trace = self.result(
            "inspect",
            {"execution_ref": run["execution_ref"], "step_id": "root/sensor"},
            projection="trace",
        )
        self.assertEqual(trace["trace"]["component_id"], replacement["id"])
        hits = self.result("discover", {"query": "revised_sensor"}, mode="search")["cards"]
        self.assertNotIn(replacement["id"], [c["id"] for c in hits])

    def test_display_text_cannot_change_the_scientific_judgment(self):
        goal = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/science/misra1a.goal.json").read_text()
        )
        goal["target"] = "The sensor on a real vehicle is calibrated"
        goal["acceptance"][0]["evidence_kind"] = "empirical"
        report = self.result("plan", {"goal": goal}, mode="component")
        if report["status"] == "blocked":
            self.assertEqual(report["gaps"][0]["kind"], "guarantee_shortfall")
            return
        frozen = self.result(
            "plan",
            {
                "report_ref": report["report_ref"],
                "plan_ref": report["plan_ref"],
                "budget": {"expansions": 10, "wall_ms": 5000},
            },
            mode="freeze",
        )
        run = self.result("run", {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        self.assertNotEqual(self.result("inspect", run, projection="status")["status"], "succeeded")

    def test_unrelated_invalid_draft_leaves_the_published_index_intact(self):
        report = self.result(
            "discover", {"output_type": TYPE + "square_area"}, mode="search"
        )
        self.assertEqual(report["cards"], [])
        roots = self.result(
            "discover", {"output_type": "urn:noema:type:cartpole_report"}, mode="search"
        )["cards"]
        ref = roots[0]["ref"]
        component = self.result("discover", {"ref": ref}, mode="describe")["component"]
        draft = dict(
            component,
            status="draft",
            id="ncap://personal.lab/model/broken",
            provenance={"ref": digest("missing file")},
        )
        err = self.call("plan", {"component": draft}, mode="validate")
        self.assertEqual(err["error"]["code"], "reference_unavailable")
        self.assertEqual(
            self.result(
                "discover", {"output_type": "urn:noema:type:cartpole_report"}, mode="search"
            )["cards"],
            roots,
        )

    def test_reused_upload_key_detects_new_bytes_at_the_same_path(self):
        path = self.base / "reading.txt"
        payload = {
            "file": path.name,
            "port": {"name": "sample", "type": TYPE + "text", "direction": "out"},
        }
        path.write_text("first")
        first = self.result("submit", payload, key="same capture")
        self.assertEqual(first, self.result("submit", payload, key="same capture"))
        path.write_text("changed")
        self.assertEqual(
            self.call("submit", payload, key="same capture")["error"]["code"], "key_conflict"
        )
        self.assertNotEqual(
            first["artifact_ref"], self.result("submit", payload, key="new capture")["artifact_ref"]
        )
