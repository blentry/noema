"""Check the blind evaluator's provenance and trace attribution without running a solver."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workbench.blind.v1 import score as scorer


def event(action, payload, response, **fields):
    return {
        "request": {"action": action, "payload": payload, **fields},
        "response": {"result": response},
    }


class BlindScoringTests(unittest.TestCase):
    def test_scale_score_checks_raw_codes_against_calibration(self):
        from kernal_library.beam_scale.simulate import weigh

        base = Path(__file__).resolve().parents[1] / "library/kernal_library/beam_scale/fixtures"
        files = {p.stem: json.loads(p.read_bytes()) for p in base.glob("*.json")}
        report = weigh(files, {})["scale_report"]
        outputs = {"cantilever_response": files["bending"],
                   "strain_bridge_response": files["bridge_result"],
                   "adc_measurement": files["measurement"], "scale_report": report}
        with patch.object(scorer, "_output", side_effect=lambda w, t, k, **kw: outputs[k]), \
             patch.object(scorer, "_root_input", side_effect=lambda w, t, k: files[k]):
            self.assertTrue(scorer._score_scale(None, None)["gates"]["adc_units_and_samples"])
            # Changing both copies of the codes preserves their equality. A new
            # engineering-unit decode must still reject their old mass readings.
            codes = files["measurement"]["adc_code"]
            codes[:] = [0] * len(codes)
            report["adc_codes"] = codes[1::2]
            self.assertFalse(scorer._score_scale(None, None)["gates"]["adc_units_and_samples"])

    def test_absence_of_participant_transcript_is_unrun(self):
        with TemporaryDirectory() as where:
            root = Path(where)
            (root / "session.json").write_text('{"actor":"external_ai","model":"model"}')
            (root / "water-loop").mkdir()
            (root / "water-loop/calls.jsonl").touch()
            self.assertIsNone(scorer.score(root)["passed"])
            self.assertEqual(scorer.score(root)["real_ai_evaluation"], "unrun")

    def test_trace_uses_execution_ref_and_handoffs_cannot_move_between_executions(self):
        job, other = "job1", "job2"
        root = "ncap://suite/test/system"
        calls = [
            event("plan", {}, {"report_ref": "r", "status": "partial"}, mode="component"),
            event("plan", {"report_ref": "r"}, {"frozen_plan_ref": "f"}, mode="freeze"),
            event("run", {"frozen_plan_ref": "f"}, {"execution_ref": job}),
            event(
                "inspect",
                {"execution_ref": job},
                {"execution_ref": job, "status": "waiting", "pending_step": "sample"},
                projection="status",
            ),
            event("submit", {"execution_ref": other}, {"step_id": "sample", "verdict": "pass"}),
            event(
                "inspect",
                {"execution_ref": job},
                {"execution_ref": other, "trace": {"step_id": "root", "component_id": root}},
                projection="trace",
            ),
        ]
        spec = {"root": "unrelated prepared assembly", "withheld": "sample"}
        self.assertFalse(scorer._jobs(calls, spec))
        calls.append(
            event(
                "inspect",
                {"execution_ref": job},
                {"execution_ref": job, "trace": {"step_id": "root", "component_id": root}},
                projection="trace",
            )
        )
        (record,) = scorer._jobs(calls, spec)
        self.assertEqual(record["report"]["status"], "partial")
        self.assertEqual(record["delivery_times"], [])

    def test_exact_issued_bytes_follow_the_execution_reference(self):
        with TemporaryDirectory() as where:
            where = Path(where)
            (where / "objects").mkdir()

            def store(raw):
                key = sha256(raw).hexdigest()
                (where / "objects" / key).write_bytes(raw)
                return "sha256:" + key

            blob = store(b'{"scale":1}')
            ref = store(json.dumps({"kind": "material", "blob_ref": blob}).encode())
            trace = {"inputs": {"input": ref}}
            (where / "issued.json").write_bytes(b'{"scale":1}')
            self.assertTrue(
                scorer._used_issued_inputs(where, trace, {"input": "issued.json"}, where)
            )
            (where / "issued.json").write_bytes(b'{"scale":1.0}')
            self.assertFalse(
                scorer._used_issued_inputs(where, trace, {"input": "issued.json"}, where)
            )

    def test_deliverable_is_selected_by_artifact_type_across_arbitrary_call_paths(self):
        from kernal.store import Store

        with TemporaryDirectory() as where:
            workspace = Path(where)
            store = Store(workspace)
            self.addCleanup(store.close)
            ref = store.put(
                {
                    "kind": "material",
                    "blob_ref": store.put({"value": 4}),
                    "port": {"type": "urn:noema:type:adc_measurement"},
                }
            )
            leaf = {"step_id": "root/alternative/renamed", "outputs": {"other_name": ref}}
            trace = {"step_id": "root", "component_id": "new assembly", "children": [leaf]}
            self.assertEqual(scorer._output(workspace, trace, "adc_measurement"), {"value": 4})
            with self.assertRaises(scorer.ScoreError):
                scorer._output(workspace, trace, "adc_measurement", root_only=True)
