"""Public project actions, evidence revision and incremental checkpoint regression cases."""

import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from kernal import projects
from kernal.api import dispatch
from kernal.store import Store, digest


class ProjectRecoveryTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ws = self.root / "ws"
        self.log = self.root / "calls"
        self.checklog = self.root / "checks"
        self.doc = {
            "schema": "noema.project/2",
            "target": "Apply once",
            "outputs": ["report"],
            "materials": {},
            "steps": [
                {
                    "id": "apply",
                    "source": "apply.py",
                    "effects": "write",
                    "inputs": {},
                    "outputs": {"value": "report"},
                }
            ],
            "checks": [],
            "budget": {"expansions": 1000, "trials": 50, "wall_ms": 60000},
        }
        (self.root / "apply.py").write_text(
            "def run(inputs, parameters):\n"
            f"    with open({str(self.log)!r}, 'a') as log: log.write('call\\n')\n"
            "    return {'value': 2}\n"
        )
        (self.root / "oracle.py").write_text(
            "def check(inputs, parameters):\n"
            f"    with open({str(self.checklog)!r}, 'a') as log: log.write('check\\n')\n"
            "    return inputs['output'] == parameters['reference']\n"
        )
        (self.root / "yes.json").write_text("2")
        (self.root / "no.json").write_text("5")
        self.check = {
            "id": "matches",
            "output": "report",
            "source": "oracle.py",
            "reference": "yes.json",
        }

    def request(self, action, payload, *, key=None, base=None, **fields):
        request = dict(action=action, payload=payload, **fields)
        if action not in {"inspect", "discover", "plan"}:
            request["request_key"] = key or digest(uuid4().hex)
        return dispatch(self.ws, request, base or self.root)

    def begin(self):
        (self.root / "project.json").write_text(json.dumps(self.doc))
        result = self.request("run", {"project": "."})
        self.assertNotIn("error", result, result)
        return result["result"]

    def test_revising_criteria_reuses_delivery_and_stays_discoverable(self):
        self.doc["checks"] = [self.check, {"id": "deferred", "output": "report"}]
        initial = self.begin()
        self.assertEqual(initial["judgments"][0]["verdict"], "supported")
        payload = {"project_ref": initial["project_ref"]}
        changed = dict(self.check, reference="no.json")
        updated = self.request("submit", dict(payload, check=changed))["result"]
        self.assertEqual(updated["judgments"], [])
        todo = self.request("discover", {}, mode="waiting")["result"]
        self.assertIn(initial["project_ref"], [i["ref"] for i in todo["items"]])
        resumed = self.request("resume", payload)["result"]
        latest = {j["claim"]: j["verdict"] for j in resumed["judgments"]}
        self.assertEqual(latest["matches"], "refuted")
        self.assertNotEqual(initial["revision_ref"], resumed["revision_ref"])
        self.assertEqual(initial["outputs"], resumed["outputs"])
        self.assertEqual(self.log.read_text().splitlines(), ["call"])
        self.assertEqual(self.checklog.read_text().splitlines(), ["check", "check"])

    def test_interruption_after_receipt_and_after_completed_attempt_recovers(self):
        self.doc["checks"] = [self.check]
        for point in ("intent", "receipt", "attempt"):
            with self.subTest(point=point):
                key = digest(point)
                (self.root / "project.json").write_text(json.dumps(self.doc))
                original_save = projects._save
                from kernal import execution

                original_action = execution.run_action

                def interrupt_action(*args, **kwargs):
                    if point == "intent":

                        def stop(key):
                            raise KeyboardInterrupt

                        kwargs["run"] = stop
                    result = original_action(*args, **kwargs)
                    if point == "receipt":
                        raise KeyboardInterrupt
                    return result

                def interrupt_save(store, state):
                    original_save(store, state)
                    if point == "attempt" and state["attempts"] and "active" not in state:
                        raise KeyboardInterrupt

                with (
                    patch.object(execution, "run_action", interrupt_action),
                    patch.object(projects, "_save", interrupt_save),
                ):
                    with self.assertRaises(KeyboardInterrupt):
                        self.request("run", {"project": "."}, key=key)
                recovered = self.request("run", {"project": "."}, key=key)["result"]
                if point == "intent":
                    self.assertEqual(recovered["gaps"][0]["kind"], "outcome_unknown")
                    self.assertFalse(self.log.exists())
                else:
                    self.assertEqual(recovered["status"], "succeeded")
                    self.assertEqual(self.log.read_text().splitlines(), ["call"])
                    self.log.unlink()

    def test_observed_binary_result_preserves_bytes(self):
        port = {"type": "packet", "encoding": "bytes"}
        self.doc["steps"][0]["outputs"] = {"value": port}
        self.doc["outputs"] = [port]
        path = self.root / "apply.py"
        path.write_text(path.read_text().replace("return {'value': 2}", "raise OSError('lost')"))
        paused = self.begin()
        self.assertEqual(paused["gaps"][0]["kind"], "outcome_unknown")
        store = Store(self.ws)
        try:
            ref = store.blob(bytes.fromhex("ff00"))
        finally:
            store.close()
        result = self.request(
            "resume",
            {
                "project_ref": paused["project_ref"],
                "observed_action": {
                    "action_key": paused["gaps"][0]["action_key"],
                    "outputs": {"value": ref},
                },
            },
        )["result"]
        self.assertEqual(result["outputs"], {"packet": ref})
        self.assertEqual(self.log.read_text().splitlines(), ["call"])

    def test_request_identity_uses_resolved_project_directory(self):
        (self.root / "project.json").write_text(json.dumps(self.doc))
        other = self.root / "other"
        other.mkdir()
        key = digest("a single operation")
        first = self.request("run", {"project": "."}, key=key)
        self.assertIn("result", first)
        other_run = self.request("run", {"project": "."}, key=key, base=other)
        self.assertEqual(other_run["error"]["code"], "key_conflict")

    def test_explicit_effect_trial_limit_and_linear_checkpoint_growth(self):
        self.doc["steps"][0]["parameters"] = {"x": {"choices": [1, 2, 3]}}
        self.doc["checks"] = [dict(self.check, reference="no.json")]
        self.assertEqual(len(self.begin()["attempts"]), 1)
        self.doc["effect_trials"] = 2
        self.assertEqual(len(self.begin()["attempts"]), 2)
        self.assertEqual(len(self.log.read_text().splitlines()), 3)
        self.doc["steps"][0]["effects"] = "pure"
        sizes = []
        for n in (10, 20, 40):
            self.doc["steps"][0]["parameters"] = {"x": {"choices": list(range(n))}}
            result = self.begin()
            self.assertEqual(len(result["attempts"]), n)
            with sqlite3.connect(self.ws / "library.sqlite3") as conn:
                refs = conn.execute(
                    "SELECT ref FROM project_records WHERE project=?", (result["project_ref"],)
                )
                sizes.append(sum((self.ws / "objects" / ref[7:]).stat().st_size for (ref,) in refs))
        for smaller, larger in zip(sizes, sizes[1:]):
            self.assertLess(larger, 2.4 * smaller)

    def test_budget_overtime_preserves_output_and_deadline_verdict(self):
        source = self.root / "apply.py"
        source.write_text(
            source.read_text().replace(
                "return {'value': 2}", "import time\n    time.sleep(0.7)\n    return {'value': 2}"
            )
        )
        self.doc["budget"]["wall_ms"] = 400
        self.doc["deadline_ms"] = 150
        result = self.begin()
        self.assertIn("report", result["outputs"])
        self.assertGreater(result["timing"]["overtime_ms"], 0)
        self.assertFalse(result["timing"]["deadline_met"])
        self.assertIn("deadline_missed", {g["kind"] for g in result["gaps"]})

    def test_registered_postcondition_failure_retains_receipt_and_locks_trial(self):
        from kernal.workspace import initialize_workspace
        from tests.vocabulary_fixtures import register

        register(self.ws, artifacts=["comparison"])
        store = Store(self.ws)
        try:
            initialize_workspace(store)
            source = store.blob((self.root / "apply.py").read_bytes())
            vocabulary = store.get(store.snapshot())["vocabularies"]
        finally:
            store.close()
        identifier = "ncap://local.test/lab/apply"
        component = {
            "schema": "noema.component/3",
            "id": identifier,
            "version": "1.0.0",
            "title": "Apply test",
            "summary": "Apply and inspect result",
            "status": "draft",
            "license": "MIT",
            "provenance": {"ref": source},
            "vocabulary_refs": vocabulary,
            "effects": ["write"],
            "interface": {
                "inputs": [],
                "outputs": [
                    {"name": "value", "direction": "out", "type": "urn:noema:type:comparison"}
                ],
            },
            "contract": {
                "pre": [],
                "post": [
                    {
                        "check_ref": "urn:noema:check:output.interval",
                        "parameters": {"port": "value", "min": "1", "max": "1"},
                    }
                ],
            },
            "realizations": [
                {
                    "id": "test",
                    "kind": "bound",
                    "executor_digest": source,
                    "binding": {"type": "python"},
                }
            ],
        }
        prepared = self.request("plan", {"component": component}, mode="validate")
        self.assertIn("result", prepared, prepared)
        response = self.request(
            "register", {"component": prepared["result"]["component"]}, mode="component"
        )
        self.assertNotIn("error", response, response)
        self.doc["steps"] = [
            {"id": name, "component": identifier, "inputs": {}, "outputs": {"value": "report"}}
            for name in ("first", "alternative")
        ]
        state = self.begin()
        self.assertEqual(state["status"], "blocked")
        self.assertEqual(len(state["attempts"]), 1)
        trial = state["attempts"][0]
        self.assertEqual(trial["failure"]["kind"], "guarantee_shortfall")
        self.assertEqual(len(trial["executions"]), 1)
        self.assertEqual(len(state["actions"]), 1)
        self.assertEqual(state["actions"][0]["status"], "completed")
        self.assertEqual(self.log.read_text().splitlines(), ["call"])

    def test_pure_candidates_are_compared_before_effects_and_budget_pauses_selection(self):
        self.doc["checks"] = [self.check]
        write = self.doc["steps"][0]
        pure = dict(write, id="compute", effects="pure", source="pure.py", cost=1)
        write["cost"] = 1
        self.doc.update(steps=[write, pure], optimize="cost")
        (self.root / "pure.py").write_text("def run(inputs, parameters): return {'value': 2}\n")
        state = self.begin()
        self.assertEqual([a["order"] for a in state["attempts"]], [["compute"]])
        self.assertTrue(state["optimal"])
        self.assertFalse(self.log.exists())

        (self.root / "pure.py").write_text("def run(inputs, parameters): return {'value': 3}\n")
        state = self.begin()
        self.assertEqual([a["order"] for a in state["attempts"]], [["compute"], ["apply"]])
        self.assertEqual(self.log.read_text().splitlines(), ["call"])
        self.log.unlink()

        self.doc["steps"] = [write, dict(write, id="other")]
        self.doc["budget"]["expansions"] = 3
        state = self.begin()
        self.assertEqual(state["status"], "unknown")
        self.assertGreater(state["search"]["pending"], 0)
        self.assertGreater(state["search"]["candidates"], 0)
        self.assertFalse(self.log.exists())

    def test_evidence_rule_change_opens_new_revision_without_replaying_write(self):
        self.doc["checks"] = [self.check]
        state = self.begin()
        payload = {"project_ref": state["project_ref"]}
        from kernal import eligibility

        with patch.object(eligibility, "epoch", return_value=digest("changed rules")):
            waiting = self.request("discover", {}, mode="waiting")["result"]["items"]
            self.assertIn(state["project_ref"], [i["ref"] for i in waiting])
            current = self.request("inspect", payload, projection="project")["result"]
            self.assertEqual(current["status"], "ready")
            self.assertEqual(current["judgments"], [])
            resumed = self.request("resume", payload)["result"]
        self.assertEqual(resumed["status"], "succeeded")
        self.assertNotEqual(state["revision_ref"], resumed["revision_ref"])
        self.assertEqual(len(self.checklog.read_text().splitlines()), 2)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
