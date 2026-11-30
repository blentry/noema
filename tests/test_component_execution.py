"""Exercise the installed public requests, use-scoped judgments and restart boundaries."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kernal.api import dispatch
from kernal.store import Store, digest
from tests.vocabulary_fixtures import ARTIFACTS, TYPE, register


def port(name, kind, direction="out"):
    identifier = kind if ":" in kind else TYPE + kind
    return {"name": name, "type": identifier, "direction": direction}


def control_goal(subject):
    return {
        "target": f"Evaluate the {subject} model.",
        "outputs": [
            dict(
                port("report", subject + "_report"),
                subject={"type": "urn:noema:subject:" + subject},
            )
        ],
        "acceptance": [
            json.loads((Path(__file__).parents[1] / "examples/science" / (subject+".goal.json")).read_text())["acceptance"][0]
        ],
    }


class ComponentExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.workspace = self.directory / "library"
        register(self.workspace, artifacts=ARTIFACTS)

    def message(self, action, payload, **fields):
        req = {"action": action, "payload": payload, **fields}
        if action in {"run", "freeze", "submit", "register"} or fields.get("mode") == "change":
            req["request_key"] = digest(req)
        return dispatch(self.workspace, req, self.directory)

    def send(self, action, payload, **fields):
        response = self.message(action, payload, **fields)
        self.assertNotIn("error", response, response)
        return response["result"]

    def plan_and_freeze(self, goal, **options):
        report = self.send("check", {"goal": goal, "exploratory": True, **options}, mode="plan")
        result = self.send(
            "freeze",
            {
                "report_ref": report["report_ref"],
                "plan_ref": report["plan_ref"],
                "budget": {"expansions": 50, "wall_ms": 30000},
            },
        )
        return report, result["frozen_plan_ref"]

    def submit_calibration(self, ref, sign, kind="sensor_calibration"):
        file = f"{kind}-{sign}.json"
        (self.directory / file).write_text(json.dumps({"sign": sign}))
        return self.send(
            "submit",
            {
                "file": file,
                "port": port("calibration", kind),
                "execution_ref": ref,
                "step_id": "calibration",
            },
        )

    def test_partial_resume_shared_binding_distinct_judgments_and_negative_control(self):
        shared = []
        judgments = []
        for name, sign in (("line_follower", 1), ("cartpole", 1), ("cartpole", -1)):
            goal = control_goal(name)
            goal["target"] += f" Test direction {sign}."
            _, frozen = self.plan_and_freeze(goal)
            ref = self.send("run", {"frozen_plan_ref": frozen})["execution_ref"]
            status = self.send("inspect", {"execution_ref": ref}, projection="status")
            self.assertEqual(status["completed_steps"], ["root/plant"])
            self.assertEqual(status["pending_step"], "calibration")
            first = self.send("inspect", {"execution_ref": ref}, projection="trace")["trace"][
                "children"
            ][0]
            self.assertEqual(
                self.submit_calibration(ref, sign, "python_source")["verdict"], "fail"
            )
            self.assertEqual(self.submit_calibration(ref, sign)["verdict"], "pass")
            self.send("run", {"execution_ref": ref})
            trace = self.send("inspect", {"execution_ref": ref}, projection="trace")["trace"]
            self.assertEqual(trace["children"][0], first)
            self.assertEqual(trace["execution_status"], "succeeded" if sign == 1 else "failed")
            sensor = next(node for node in trace["children"] if node["step_id"] == "root/sensor")
            shared.append(sensor["component_ref"])
            claims = self.send("inspect", {"execution_ref": ref}, projection="verdict")["claims"]
            judgments.append({c["judgment_ref"] for c in claims})
            self.assertEqual(any(c["verdict"] == "fail" for c in claims), sign == -1)
        self.assertEqual(len(set(shared)), 1)
        self.assertFalse(judgments[0] & judgments[1] | judgments[1] & judgments[2])

    def test_frozen_execution_rejects_changed_semantic_rules(self):
        _, frozen_ref = self.plan_and_freeze(control_goal("cartpole"))
        store = Store(self.workspace)
        try:
            frozen = store.get(frozen_ref)
            self.assertRegex(frozen["semantic_rules_ref"], r"^sha256:[0-9a-f]{64}$")
            manifest = store.get(frozen["semantic_rules_ref"])
            self.assertIn("schemas/port.schema.json", manifest["sources"])
            self.assertIn("planner.py", manifest["sources"])
        finally:
            store.close()
        with patch("kernal.semantics.rules_ref", return_value=digest("changed rules")):
            error = self.message("run", {"frozen_plan_ref": frozen_ref})
        self.assertEqual(error["error"]["code"], "environment")
        self.assertIn("new plan", error["error"]["message"])

    def test_process_interruption_after_committed_node_restores_same_job(self):
        from kernal import execution

        (self.directory / "calibration.json").write_text('{"sign":1}')
        material = self.send(
            "submit",
            {"file": "calibration.json", "port": port("calibration", "sensor_calibration")},
        )
        _, frozen = self.plan_and_freeze(
            control_goal("cartpole"), material_refs=[material["artifact_ref"]]
        )
        req = {"frozen_plan_ref": frozen}
        advance = execution.Evaluator._budget

        def interrupt_after_plant(runner):
            if runner.state["remaining_budget"]["expansions"] < 50:
                raise KeyboardInterrupt("simulate process exit after a committed node")
            advance(runner)

        with patch.object(execution.Evaluator, "_budget", new=interrupt_after_plant):
            with self.assertRaises(KeyboardInterrupt):
                self.send("run", req)
        job = self.send("run", req)
        self.assertEqual(self.send("run", req), job)
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "succeeded")
        store = Store(self.workspace)
        try:
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM executions WHERE frozen=?", (frozen,)).fetchone()[0], 1)
            self.assertEqual(
                store.db.execute(
                    "SELECT COUNT(*) FROM execution_events WHERE job=? AND step='root/plant' AND event='finished'",
                    (job["execution_ref"],)
                ).fetchone()[0],
                1,
            )
        finally:
            store.close()

    def test_child_withdrawal_prevents_fresh_execution_and_preserves_history(self):
        _, frozen = self.plan_and_freeze(control_goal("cartpole"))
        job = self.send("run", {"frozen_plan_ref": frozen})
        self.submit_calibration(job["execution_ref"], 1)
        self.send("run", job)
        trace = self.send("inspect", {"execution_ref": job["execution_ref"]}, projection="trace")
        child = trace["trace"]["children"][1]["component_ref"]
        self.send("register", {"component_ref": child, "status": "withdrawn",
                               "reason": "Calibration no longer supported", "scope": {}},
                  mode="component")
        fresh = dispatch(
            self.workspace,
            {
                "action": "run",
                "request_key": digest(["second"]),
                "payload": {"frozen_plan_ref": frozen},
            },
        )["result"]
        self.assertEqual(self.send("inspect", fresh, projection="status")["completed_steps"], [])
        self.assertEqual(
            self.send("inspect", {"execution_ref": job["execution_ref"]}, projection="trace"), trace
        )

    def test_unavailable_execution_environment_can_be_repaired(self):
        from kernal.store import Problem

        goal = control_goal("cartpole")
        (self.directory / "calibration.json").write_text('{"sign":1}')
        material = self.send(
            "submit",
            {"file": "calibration.json", "port": port("calibration", "sensor_calibration")},
        )
        _, frozen = self.plan_and_freeze(goal, material_refs=[material["artifact_ref"]])
        with patch("kernal.execution._bound", side_effect=Problem("environment", "missing tool")):
            job = self.send("run", {"frozen_plan_ref": frozen})
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "waiting")
        self.send("run", job)
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "succeeded")

    def test_goal_evidence_requirements_are_scoped_to_real_outputs(self):
        goal = control_goal("line_follower")
        goal["acceptance"][0]["evidence_kind"] = "empirical"
        report = self.send("check", {"goal": goal}, mode="plan")
        if "plan_ref" not in report:
            self.assertIn("guarantee_shortfall", [g["kind"] for g in report["gaps"]])
            return
        _, frozen = self.plan_and_freeze(goal)
        job = self.send("run", {"frozen_plan_ref": frozen})
        self.submit_calibration(job["execution_ref"], 1)
        self.send("run", job)
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "failed")
        claims = self.send("inspect", job, projection="verdict")["claims"]
        self.assertIn("unknown", [c["verdict"] for c in claims])

    def test_new_goal_aborts_pending_old_execution(self):
        goal = control_goal("cartpole")
        report, frozen = self.plan_and_freeze(goal)
        job = self.send("run", {"frozen_plan_ref": frozen})
        self.send(
            "check",
            {
                "parent_goal_ref": report["goal_ref"],
                "goal": control_goal("line_follower"),
                "reason": "Changed product",
            },
            mode="change",
        )
        self.assertEqual(self.message("run", job)["error"]["code"], "goal_changed")
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "aborted")

    def test_local_python_bytes_and_checker_used_by_new_component(self):
        source = b"def run(inputs, parameters):\n    return {'calibration': {'sign': 1}}\n"
        checker = (
            b"def check(outputs, parameters):\n    return outputs['calibration']['sign'] == 1\n"
        )
        refs = []
        for name, raw in (("generate", source), ("calibration_check", checker)):
            (self.directory / (name + ".py")).write_bytes(raw)
            uploaded = self.send(
                "submit", {"file": name + ".py", "port": port(name, "python_source")}
            )
            refs.append(uploaded["blob_ref"])
        store = Store(self.workspace)
        try:
            vocabulary_refs = store.get(store.snapshot())["vocabularies"]
        finally:
            store.close()
        component = {
            "schema": "noema.component/3",
            "id": "ncap://local.test/control/cal",
            "version": "1.0.0",
            "title": "Calibration",
            "summary": "Test calibration",
            "interface": {"inputs": [], "outputs": [port("calibration", "sensor_calibration")]},
            "contract": {
                "pre": [],
                "post": [{"check_ref": "urn:noema:check:sha256:" + refs[1][7:]}],
            },
            "effects": ["exec"],
            "provenance": {"ref": refs[0]},
            "vocabulary_refs": vocabulary_refs,
            "license": "LicenseRef-Local",
            "status": "draft",
            "realizations": [
                {
                    "id": "local",
                    "kind": "bound",
                    "executor_digest": refs[0],
                    "binding": {"type": "python", "function": "run"},
                }
            ],
        }
        _, frozen = self.plan_and_freeze(control_goal("line_follower"))
        job = self.send("run", {"frozen_plan_ref": frozen})
        delivery = self.send("submit", {**job, "step_id": "calibration", "component": component})
        self.assertEqual(delivery["verdict"], "pass")
        self.send("run", job)
        self.assertEqual(self.send("inspect", job, projection="status")["status"], "succeeded")
        trace = self.send("inspect", {"execution_ref": job["execution_ref"]}, projection="trace")[
            "trace"
        ]
        producer = trace["deliveries"][0]["producer_execution_ref"]
        self.assertEqual(
            self.send("inspect", {"execution_ref": producer}, projection="trace")["trace"][
                "component_id"
            ],
            component["id"],
        )


if __name__ == "__main__":
    unittest.main()
