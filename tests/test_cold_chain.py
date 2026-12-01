"""Independent cold-chain references and the plain Python control for project acceptance."""

from copy import deepcopy
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import json
import shutil
import unittest

from kernal.contracts import validate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/cold-chain"


class ColdChainTests(unittest.TestCase):
    def setUp(self):
        self.solve = run_path(str(EXAMPLE / "direct.py"))["solve"]
        self.checks = run_path(str(EXAMPLE / "reference.py"))
        self.policy = json.loads((EXAMPLE / "policy.json").read_bytes())
        self.timeline = json.loads((EXAMPLE / "heldout.json").read_bytes())

    def test_manifest_is_an_open_project_with_a_separate_handoff(self):
        project = json.loads((EXAMPLE / "project.json").read_bytes())
        validate("project", project)
        handoff = json.loads((EXAMPLE / "handoff.json").read_bytes())
        validate("project", handoff, "step")
        available = {
            p if isinstance(p, str) else p["type"]
            for step in project["steps"]
            for p in step["outputs"].values()
        }
        self.assertNotIn("missing_ticks", available)
        self.assertEqual(set(handoff["outputs"].values()), {"missing_ticks"})
        self.assertFalse(any("heldout" in item["file"] for item in project["materials"].values()))

    def test_history_and_all_three_configurations(self):
        result = self.solve(EXAMPLE)
        history = result["outputs"]["history"]
        self.assertEqual(history["missing_ticks"], [30, 40, 50])
        self.assertEqual(history["continuous_excursion"], "unknown")
        self.assertEqual(
            [s["threshold_status"] for s in history["samples"]],
            ["within", "unknown", "above", "within"],
        )
        self.assertEqual(
            [c["verdict"] for c in result["candidates"]], ["conditional", "conditional", "refuted"]
        )
        self.assertEqual(result["outputs"]["configuration"]["period_ticks"], 20)
        for case in result["candidates"]:
            counterexample = self.checks["heldout"](case["output"], self.timeline, self.policy)
            self.assertEqual(counterexample["passed"], case["period_ticks"] in {15, 20})

    def test_boundary_and_missing_clock_or_loss_bound(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            shutil.copytree(EXAMPLE, project)
            records = json.loads((project / "readings.json").read_bytes())
            records[2]["temperature"] = "281.35"
            (project / "readings.json").write_text(json.dumps(records))
            result = self.solve(project)
            self.assertEqual(
                result["outputs"]["history"]["samples"][2]["threshold_status"], "unknown"
            )
            for key in ("maximum_tick_s", "maximum_consecutive_drops", "covers_event_ends"):
                policy = deepcopy(self.policy)
                del policy[key]
                (project / "policy.json").write_text(json.dumps(policy))
                result = self.solve(project)
                self.assertIsNone(result["outputs"]["configuration"])
                self.assertEqual({c["verdict"] for c in result["candidates"]}, {"unknown"})

    def test_counterbalanced_sessions_score_both_variants_and_preserve_unobserved_time(self):
        tool = run_path(str(EXAMPLE / "crossover.py"))
        with TemporaryDirectory() as tmp:
            suite = Path(tmp) / "comparison"
            tool["issue"](suite)
            self.assertEqual(tool["grade"](suite)["status"], "unmeasured")
            expected = {}
            for variant, optimal in (("A", 20), ("B", 15)):
                local = Path(tmp) / variant
                shutil.copytree(EXAMPLE, local)
                if variant == "B":
                    for name, data in json.loads((EXAMPLE / "variant-b.json").read_bytes()).items():
                        (local / name).write_text(json.dumps(data))
                outputs = self.solve(local)["outputs"]
                self.assertEqual(outputs["configuration"]["period_ticks"], optimal)
                expected[variant] = outputs
            for index, (variant, method) in enumerate(tool["ORDER"], 1):
                site = suite / str(index)
                row = json.loads((site / "record.json").read_bytes())
                row.update(actor="test fixture", session_id=f"fixture-{index}")
                (site / "record.json").write_text(json.dumps(row))
                (site / "outputs.json").write_text(json.dumps(expected[variant]))
                (site / "transcript.jsonl").write_text(json.dumps({"fixture": index}))
            graded = tool["grade"](suite)
            self.assertEqual(graded["status"], "complete")
            self.assertTrue(all(row["science"]["passed"] for row in graded["rounds"]))
            self.assertIsNone(graded["correct_delivery_seconds"]["B"]["python"])
            (suite / "2/outputs.json").write_text(json.dumps(expected["A"]))
            self.assertFalse(tool["grade"](suite)["rounds"][1]["science"]["passed"])
