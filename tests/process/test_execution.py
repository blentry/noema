"""Exercise the same explicit process interface used by local authors."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema import api
from noema.ledger import Ledger
from noema.model import FORMAT, ContractError
import json


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "compute.py").write_text(
            "def run(inputs, parameters):\n return {'value': inputs['number'] * 2}\n")
        (self.root / "check.py").write_text(
            "def check(inputs, parameters):\n return inputs['value'] <= parameters['limit']\n")
        self.definition = {
            "format": FORMAT, "id": "urn:test:double", "version": "1", "title": "Double",
            "scope": "Integer calculation with a separately selected upper limit",
            "inputs": {"number": {"concept": "urn:test:Integer", "schema": {"type": "integer"}}},
            "process": [
                {"id": "compute", "op": "run", "effect": "pure", "driver": {
                    "kind": "python", "source": "compute.py"},
                    "inputs": {"number": {"input": "number"}}},
                {"id": "check", "op": "run", "effect": "pure", "driver": {
                    "kind": "python", "source": "check.py", "function": "check",
                    "parameters": {"limit": 10}},
                    "inputs": {"value": {"step": "compute", "pointer": "/value"}}},
            ],
            "outputs": {"result": {"concept": "urn:test:Integer", "schema": {"type": "integer"},
                                    "binding": {"step": "compute", "pointer": "/value"}}},
            "claims": [{"id": "bounded", "checks": ["check"], "expected": "pass",
                        "arguments": {"number": {"input": "number"}}}],
        }

    def start(self, request="first", **kwargs):
        return api.advance(str(self.root), detail=True, request=request, definition=self.definition,
                           inputs={"number": 3}, **kwargs)

    def test_real_execution_and_request_replay(self):
        first = self.start()
        self.assertEqual(first["status"], "completed", first)
        self.assertEqual(first["outputs"], {"result": 6})
        self.assertEqual(first["acceptance"]["status"], "satisfied")
        self.assertEqual(self.start(), first)
        self.assertEqual(len(first["work"]), 2)

    def test_revised_criterion_reuses_computation_and_keeps_old_judgment(self):
        first = self.start()
        revised = deepcopy(self.definition)
        revised["process"][1]["driver"]["parameters"]["limit"] = 4
        second = api.advance(str(self.root), detail=True, request="changed-limit", action="revise",
                             run=first["run"], definition=revised)
        self.assertEqual(second["status"], "completed", second)
        self.assertEqual(len(second["work"]), 1)
        self.assertEqual(len(second["reused"]), 1)
        self.assertEqual(second["acceptance"]["status"], "violated")
        self.assertEqual(api.inspect(str(self.root), run=first["run"])["judgments"][0]["verdict"], "pass")

    def test_changed_input_recomputes_affected_steps(self):
        first = self.start()
        second = api.advance(str(self.root), detail=True, request="changed-input", action="revise",
                             run=first["run"], change={"number": 7})
        self.assertEqual(second["outputs"], {"result": 14}, second)
        self.assertEqual(len(second["work"]), 2)

    def test_typed_question_resume_does_not_repeat_completed_work(self):
        definition = deepcopy(self.definition)
        definition["process"].insert(1, {"id": "choice", "op": "ask", "purpose": "choice",
            "question": "Which report label should be used?", "answer": {"schema": {"type": "string"}}})
        first = api.advance(str(self.root), detail=True, request="question", definition=definition,
                            inputs={"number": 3})
        self.assertEqual(first["status"], "waiting", first)
        question = first["questions"][0]["id"]
        answer = {"question": question, "value": "bench", "source": "urn:test:engineer",
                  "basis": "Selected test bench", "conditions": []}
        second = api.advance(str(self.root), detail=True, request="answer", action="resume", run=first["run"],
                             answers=[answer])
        self.assertEqual(second["status"], "completed", second)
        self.assertEqual(len(second["work"]), 1)
        self.assertEqual(second["acceptance"]["status"], "satisfied")

    def test_preview_has_no_scientific_execution(self):
        result = self.start(mode="preview")
        self.assertFalse(result["executed"])
        self.assertEqual(api.open_project(str(self.root))["recent"], [])

    def test_preview_checks_supplied_values_and_exposes_missing_inputs(self):
        with self.assertRaises(ContractError):
            api.advance(str(self.root), detail=True, request="bad-preview", definition=self.definition,
                        inputs={"number": "three"}, mode="preview")
        preview = api.advance(str(self.root), detail=True, request="missing-preview", definition=self.definition, mode="preview")
        self.assertEqual(preview["unresolved"][0]["name"], "number")
        self.assertEqual(api.open_project(str(self.root))["recent"], [])

    def test_changed_payload_cannot_rebind_request(self):
        self.start()
        with self.assertRaises((ValueError, ContractError)):
            api.advance(str(self.root), detail=True, request="first", definition=self.definition, inputs={"number": 4})

    def test_pinned_sources_survive_editing_author_files(self):
        first = self.start()
        (self.root / "compute.py").write_text("raise RuntimeError('changed')\n")
        revised = api.advance(str(self.root), detail=True, request="new-input-pinned", action="revise",
                              run=first["run"], change={"number": 4})
        self.assertEqual(revised["outputs"], {"result": 8}, revised)

    def test_a_cache_value_is_checked_against_its_actual_completed_action(self):
        first = self.start()
        ledger = Ledger(self.root)
        with ledger.connection() as db:
            for row in db.execute("SELECT key,record FROM cache").fetchall():
                record = json.loads(row["record"])
                if isinstance(record["value"], dict):
                    record["value"]["value"] = 0
                    db.execute("UPDATE cache SET record=? WHERE key=?", (json.dumps(record), row["key"]))
        revised = api.advance(str(self.root), detail=True, request="after-corruption", action="revise", run=first["run"])
        self.assertEqual(revised["outputs"], {"result": 6}, revised)
        self.assertIn("root/compute", {item["step"] for item in revised["work"]})
        self.assertTrue(any(event["kind"] == "cache_unavailable" for event in ledger.events(revised["run"])))

    def test_an_unfinished_run_cannot_supply_a_new_runs_check_evidence(self):
        paused = self.start(limits={"steps": 1})
        self.assertEqual(paused["status"], "limit", paused)
        result = self.start(request="separate")
        self.assertEqual(result["acceptance"]["status"], "satisfied", result)
        self.assertEqual(len(result["work"]), 2)
        self.assertEqual(result["reused"], [])

    def test_equal_values_with_different_explicit_sources_remain_distinct(self):
        first = self.start(sources={"number": {"source": "urn:test:experiment-a"}})
        other = api.advance(str(self.root), detail=True, request="other-source", action="revise", run=first["run"],
                            sources={"number": {"source": "urn:test:experiment-b"}})
        self.assertEqual(len(other["work"]), 2, other)
        again = api.advance(str(self.root), detail=True, request="same-source", action="revise", run=first["run"])
        self.assertEqual(again["work"], [], again)
        self.assertEqual(len(again["reused"]), 2, again)

    def test_independent_check_is_reexecuted_when_computation_source_changes(self):
        definition = deepcopy(self.definition)
        definition["process"][1]["independent"] = True
        definition["claims"][0]["independent"] = True
        first = api.advance(str(self.root), detail=True, request="independent-a", definition=definition,
                            inputs={"number": 3},
                            sources={"number": {"source": "urn:test:experiment-a"}})
        second = api.advance(str(self.root), detail=True, request="independent-b", action="revise",
                             run=first["run"], sources={"number": {"source": "urn:test:experiment-b"}})
        self.assertEqual([row["step"] for row in second["work"]], ["root/compute", "root/check"], second)
        self.assertEqual(second["reused"], [], second)
        self.assertEqual(second["acceptance"]["status"], "satisfied", second)
        current = api.inspect(str(self.root), run=second["run"], current=True)["current"]
        self.assertTrue(current["integrity"]["ok"], current["integrity"])

    def test_selected_call_port_reuses_its_producer_but_not_an_equal_new_observation(self):
        child = deepcopy(self.definition)
        child.update(process=child["process"][:1], claims=[])
        self.definition.update(id="urn:test:checked", components={child["id"]: child})
        self.definition["process"][0] = {
            "id": "compute", "op": "call", "component": "#" + child["id"], "effect": "pure",
            "inputs": {"number": {"input": "number"}},
        }
        selected = {"step": "compute", "pointer": "/result"}
        self.definition["outputs"]["result"]["binding"] = selected
        self.definition["process"][1]["inputs"]["value"] = selected
        first = self.start(sources={"number": {"source": "urn:test:observation-1"}})
        follow = api.advance(str(self.root), detail=True, request="same", action="revise", base=first["run"])
        self.assertEqual(follow["work"], [])
        self.assertEqual([w["event"] for w in follow["reused"]], [w["event"] for w in first["work"]])
        review = api.inspect(str(self.root), run=follow["run"], current=True)["current"]
        self.assertTrue(review["integrity"]["ok"], review)
        changed = api.advance(str(self.root), detail=True, request="new", action="revise", base=first["run"],
                              sources={"number": {"source": "urn:test:observation-2"}})
        self.assertEqual(changed["outputs"], first["outputs"])
        self.assertEqual(len(changed["work"]), 2)
        self.assertEqual(changed["reused"], [])

    def test_same_request_replays_after_original_code_or_file_input_is_deleted(self):
        (self.root / "number.json").write_text("3")
        parameters = {"request": "file-input", "definition": self.definition,
                      "inputs": {"number": {"file": "number.json", "encoding": "json"}}}
        first = api.advance(str(self.root), detail=True, **parameters)
        self.assertEqual(first["status"], "completed", first)
        (self.root / "compute.py").unlink()
        (self.root / "check.py").unlink()
        (self.root / "number.json").unlink()
        self.assertEqual(api.advance(str(self.root), detail=True, **parameters), first)

    def test_resumed_budget_is_inherited_by_the_following_revision(self):
        first = self.start(limits={"steps": 1})
        resumed = api.advance(str(self.root), detail=True, request="resume", action="resume", run=first["run"],
                              limits={"steps": 5})
        self.assertEqual(resumed["status"], "completed", resumed)
        revised = api.advance(str(self.root), detail=True, request="revision", action="revise", run=resumed["run"])
        self.assertEqual(revised["status"], "completed", revised)
        self.assertEqual(revised["work"], [])

    def test_interrupted_external_action_reuses_the_bound_run_and_requests_an_observation(self):
        self.definition["process"][0]["effect"] = "external"
        with patch("noema.drivers.execute", side_effect=KeyboardInterrupt) as execute:
            with self.assertRaises(KeyboardInterrupt):
                self.start()
            self.assertEqual(execute.call_count, 1)
        (self.root / "compute.py").unlink()
        with patch("noema.drivers.execute", side_effect=AssertionError("action repeated")):
            recovered = self.start()
        self.assertEqual(recovered["status"], "waiting", recovered)
        self.assertEqual(recovered["questions"][0]["detail"]["kind"], "action_outcome")
        ledger = Ledger(self.root)
        with ledger.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM runs").fetchone()["n"], 1)
        events = ledger.events(recovered["run"])
        self.assertEqual(sum(e["kind"] == "action_started" for e in events), 1)

    def test_interruption_between_completion_and_receipt_recovers_the_exact_work(self):
        with patch.object(Ledger, "receipt", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.start()
        with patch("noema.drivers.execute", side_effect=AssertionError("action repeated")):
            result = self.start()
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(len(result["work"]), 2)
        self.assertEqual(self.start(), result)

    def test_first_experiment_can_grow_into_a_checked_reusable_method(self):
        initial = deepcopy(self.definition)
        check, claims = initial["process"].pop(), initial.pop("claims")
        recorded = api.advance(str(self.root), detail=True, request="first-calculation", definition=initial,
                               inputs={"number": 3})
        self.assertEqual(recorded["outputs"], {"result": 6}, recorded)
        self.assertIsNone(recorded["acceptance"]["accepted"])
        (self.root / "compute.py").unlink()
        revision = api.advance(str(self.root), detail=True, request="add-check", action="revise", base=recorded["run"],
                               change={"append": {"process": [check], "claims": claims}})
        self.assertTrue(revision["acceptance"]["accepted"], revision)
        self.assertEqual([row["step"] for row in revision["work"]], ["root/check"])
        self.assertEqual([row["step"] for row in revision["reused"]], ["root/compute"])
        draft = api.operate(str(self.root), operation="extract", arguments={"run": revision["run"],
                            "open_inputs": ["number"], "destination": str(self.root / "method")})
        self.assertFalse(draft["published"])
        trial = api.advance(str(self.root), detail=True, request="new-trial", component=draft["directory"],
                            inputs={"number": 7})
        self.assertEqual(trial["outputs"], {"result": 14}, trial)
        self.assertEqual(trial["acceptance"]["status"], "violated")
        with self.assertRaises(ContractError):
            api.advance(str(self.root), detail=True, request="overwrite", action="revise", base=revision["run"],
                        change={"append": {"inputs": initial["inputs"]}})

    def test_extract_preserves_fixed_input_provenance_until_the_input_is_opened(self):
        result = self.start(sources={"number": {"source": "urn:meter", "conditions": ["Lab only"]}})
        for opened in (False, True):
            target = self.root / str(opened)
            api.operate(str(self.root), operation="extract", arguments={
                "run": result["run"], "open_inputs": ["number"] if opened else [],
                "destination": str(target)})
            trial = api.advance(str(target), detail=True, request="trial", component=str(target),
                                inputs={"number": 4} if opened else {})
            self.assertEqual(trial["acceptance"]["status"], "satisfied" if opened else "conditional")
            current = api.inspect(str(target), run=trial["run"], current=True)["current"]
            self.assertTrue(current["integrity"]["ok"], current["integrity"])
            review = api.operate(str(target), operation="recheck", arguments={
                "run": trial["run"], "withdrawn": ["urn:meter"]})
            self.assertEqual(review["now"][0]["verdict"], "pass" if opened else "unknown")

    def test_a_simulated_default_cannot_supply_a_physical_run(self):
        result = self.start(simulation=True)
        draft = api.operate(str(self.root), operation="extract", arguments={"run": result["run"]})
        trial = api.advance(str(self.root), detail=True, request="real", definition=draft["definition"])
        self.assertEqual(trial["status"], "failed", trial)
        self.assertEqual(trial["work"], [])


if __name__ == "__main__":
    unittest.main()
