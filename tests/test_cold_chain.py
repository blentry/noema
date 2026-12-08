"""Independent cold-chain references and the plain Python control for project acceptance."""

from hashlib import sha256
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import json
import unittest

from pyoxigraph import RdfFormat, parse

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/cold-chain"


class ColdChainTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((EXAMPLE / "policy.json").read_bytes())

    def test_native_goal_pins_the_check_and_keeps_holdout_out_of_solver_inputs(self):
        doc = json.loads((EXAMPLE / "project.json").read_bytes())
        self.assertTrue(list(parse(json.dumps(doc), format=RdfFormat.JSON_LD)))
        states = {s["@type"]: s for s in doc["@graph"]}
        self.assertEqual(states["External"]["resultKey"], "missing")
        self.assertEqual(
            states["Data"]["source"]["@id"],
            "urn:noema:blob:sha256:" + sha256((EXAMPLE / "heldout.json").read_bytes()).hexdigest(),
        )
        goal = json.loads((EXAMPLE / "goal.json").read_text())["@graph"][0]
        self.assertEqual(goal["requiresCheck"]["@id"], states["Check"]["@id"])
        self.assertNotIn("heldout", [p["dataKey"] for p in states["Bound"]["input"]])
        self.assertEqual(
            states["Bound"]["source"]["@id"],
            "urn:noema:blob:sha256:" + sha256((EXAMPLE / "chart.py").read_bytes()).hexdigest(),
        )

    def test_period_choices_and_missing_bounds(self):
        configure = run_path(str(EXAMPLE / "analysis.py"))["configure"]
        task = json.loads((EXAMPLE / "task.json").read_bytes())
        for period, expected in zip(
            task["period_ticks"]["choices"], ["conditional", "conditional", "refuted"], strict=True
        ):
            config = configure({"policy": self.policy}, {"period_ticks": period})["configuration"]
            self.assertEqual(config["assurance"], expected)
        for key in ("maximum_tick_s", "maximum_consecutive_drops", "covers_event_ends"):
            policy = {k: v for k, v in self.policy.items() if k != key}
            config = configure({"policy": policy}, {"period_ticks": 20})["configuration"]
            self.assertEqual(config["assurance"], "unknown")

    def test_closed_interval_is_cut_by_safe_sample_at_endpoint(self):
        history = run_path(str(EXAMPLE / "analysis.py"))["history"]
        inputs = {
            "records": [{"tick": 0, "temperature": "278.15", "unit": "K"}],
            "utc": [{"value": 0}],
            "anchor": {"seconds_per_tick": 1, "utc_seconds": 0, "base_ticks": 0},
            "policy": dict(self.policy, first_tick=0, last_tick=45, event_duration_s=45),
            "kelvin": [],
            "missing": [],
        }
        self.assertEqual(history(inputs, {})["history"]["continuous_excursion"], "refuted")
        inputs["records"][0]["temperature"] = "281.35"
        self.assertEqual(history(inputs, {})["history"]["continuous_excursion"], "unknown")

    def test_crossover_issues_eight_phases_and_keeps_unobserved_costs_unknown(self):
        tool = run_path(str(EXAMPLE / "crossover.py"))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "experiment"
            tool["issue"](path)
            report = tool["grade"](path)
            self.assertEqual(report["status"], "unmeasured")
            self.assertEqual(len(report["rounds"]), 8)
            self.assertTrue(all(row["total_s"] is None for row in report["rounds"]))
            for num, phase, variant, method, site in tool["schedule"](path):
                record = json.loads((site / "record.json").read_bytes())
                self.assertEqual(
                    (phase, variant, method), (record["phase"], record["variant"], record["method"])
                )
                self.assertNotIn("heldout.json", {p.name for p in (path / variant).iterdir()})
