"""Focused process persistence and claim evaluation contracts."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema import evidence
from noema.ledger import Ledger
from noema.model import Component, Program, digest


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name) / "project"
        self.workspace = Path(self.temporary.name) / "workspace"
        self.ledger = Ledger(self.project, self.workspace)
        self.component = Component("urn:test:component", "sha256:revision", {}, ".")
        self.run = self.ledger.start(self.component, {"x": 2})["id"]

    def test_objects_are_checked_and_have_media_metadata(self):
        self.assertEqual(self.ledger.root, self.project / ".noema")
        self.assertEqual(self.ledger.objects, self.ledger.root / "objects")
        ref = self.ledger.put(b"payload", "text/plain")
        self.assertEqual(ref, digest(b"payload"))
        self.assertEqual(self.ledger.get(ref), b"payload")
        self.assertEqual(self.ledger.put(b"payload"), ref)
        with self.ledger.connection() as db:
            rows = db.execute("SELECT * FROM blobs WHERE ref = ?", (ref,)).fetchall()
        self.assertEqual(
            {row["media_type"] for row in rows}, {"text/plain", "application/octet-stream"}
        )
        (self.ledger.objects / ref.removeprefix("sha256:")).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.ledger.get(ref)
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.ledger.put(b"payload")
        for malformed in ("../../secret", "sha256:abc", "duplicate-prefix:" + ref):
            with self.subTest(ref=malformed), self.assertRaises(ValueError):
                self.ledger.get(malformed)

    def test_request_receipts_are_immutable_and_payload_specific(self):
        self.assertIsNone(self.ledger.request("key", {"x": 1}))
        expected = {"status": "completed", "values": [2]}
        self.assertEqual(self.ledger.receipt("key", {"x": 1}, expected), expected)
        expected["values"].append(3)
        stored = {"status": "completed", "values": [2]}
        self.assertEqual(self.ledger.request("key", {"x": 1}), stored)
        self.assertEqual(self.ledger.receipt("key", {"x": 1}, stored), stored)
        with self.assertRaisesRegex(ValueError, "payload"):
            self.ledger.request("key", {"x": 2})
        with self.assertRaisesRegex(ValueError, "payload"):
            self.ledger.receipt("key", {"x": 2}, stored)
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.ledger.receipt("key", {"x": 1}, expected)

    def test_request_run_binding_is_durable_and_payload_specific_before_a_receipt(self):
        payload = {"action": "start", "inputs": {"x": 2}}
        self.assertIsNone(self.ledger.request_run("bound", payload))
        self.assertEqual(self.ledger.request_run("bound", payload, self.run), self.run)
        self.assertEqual(self.ledger.request_run("bound", payload, self.run), self.run)
        reopened = Ledger(self.project, self.workspace)
        reordered = {"inputs": {"x": 2}, "action": "start"}
        self.assertEqual(reopened.request_run("bound", reordered), self.run)
        self.assertIsNone(reopened.request("bound", payload))
        self.assertEqual(reopened.run(self.run)["status"], "running")
        result = {"run": self.run, "status": "completed"}
        reopened.receipt("bound", payload, result)
        self.assertEqual(reopened.request("bound", payload), result)
        self.assertEqual(reopened.request_run("bound", payload), self.run)
        resume = {"action": "resume", "run": self.run}
        self.assertEqual(reopened.request_run("resume", resume, self.run), self.run)

    def test_request_run_rejects_changed_payload_or_run_without_rebinding(self):
        payload = {"x": 2}
        other = self.ledger.start(self.component, {"x": 3})["id"]
        self.ledger.request_run("bound", payload, self.run)
        for run_id in (None, self.run, other):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, "payload"):
                self.ledger.request_run("bound", {"x": 3}, run_id)
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.ledger.request_run("bound", payload, other)
        self.assertEqual(self.ledger.request_run("bound", payload), self.run)
        with self.ledger.connection() as db:
            rows = db.execute("SELECT * FROM request_runs").fetchall()
        self.assertEqual(
            rows, [{"key": "bound", "payload_digest": digest(payload), "run_id": self.run}]
        )

    def test_request_run_requires_an_existing_run_and_valid_identifiers(self):
        with self.assertRaisesRegex(KeyError, "Unknown run"):
            self.ledger.request_run("missing-run", {}, "urn:noema:run:missing")
        self.assertIsNone(self.ledger.request_run("missing-run", {}))
        for key in (None, "", 7):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Request key"):
                self.ledger.request_run(key, {}, self.run)
        for run_id in ("", 7):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, "Run ID"):
                self.ledger.request_run("invalid-run", {}, run_id)
        with self.ledger.connection() as db:
            self.assertEqual(
                db.execute("SELECT count(*) AS n FROM request_runs").fetchone()["n"], 0
            )

    def test_request_run_commits_or_rolls_back_with_its_start_and_pinned_frames(self):
        payload = {"action": "start", "inputs": {"x": 2}}
        with self.assertRaisesRegex(RuntimeError, "interrupt"), self.ledger.atomic():
            failed = self.ledger.start(self.component, {"x": 2})["id"]
            self.ledger.save_frame(failed, "$program", {"root": "fixed"})
            self.ledger.save_frame(failed, "$context", {"inputs": {"x": 2}})
            self.ledger.event(failed, "program_pinned", {"fingerprint": "fixed"})
            self.ledger.request_run("start", payload, failed)
            raise RuntimeError("interrupt")
        self.assertIsNone(self.ledger.request_run("start", payload))
        with self.assertRaises(KeyError):
            self.ledger.run(failed)
        with self.ledger.atomic():
            run_id = self.ledger.start(self.component, {"x": 2})["id"]
            self.ledger.save_frame(run_id, "$program", {"root": "fixed"})
            self.ledger.save_frame(run_id, "$context", {"inputs": {"x": 2}})
            self.ledger.event(run_id, "program_pinned", {"fingerprint": "fixed"})
            self.ledger.request_run("start", payload, run_id)
        reopened = Ledger(self.project, self.workspace)
        self.assertEqual(reopened.request_run("start", payload), run_id)
        self.assertEqual(
            reopened.frames(run_id),
            {"$program": {"root": "fixed"}, "$context": {"inputs": {"x": 2}}},
        )
        self.assertEqual([event["kind"] for event in reopened.events(run_id)], ["program_pinned"])

    def test_resume_request_binding_is_atomic_with_answering_the_existing_question(self):
        question = self.ledger.question(self.run, "continue", {"question": "Which value?"})
        answer = {"value": 2, "source": "urn:test:author", "basis": "Measured"}
        payload = {"action": "resume", "run": self.run, "answers": [answer]}
        with self.assertRaisesRegex(RuntimeError, "interrupt"), self.ledger.atomic():
            self.ledger.answer(question["id"], answer)
            self.ledger.request_run("resume", payload, self.run)
            raise RuntimeError("interrupt")
        self.assertIsNone(self.ledger.request_run("resume", payload))
        self.assertEqual(self.ledger.questions(self.run), [question])
        with self.ledger.atomic():
            self.ledger.answer(question["id"], answer)
            self.ledger.request_run("resume", payload, self.run)
        reopened = Ledger(self.project, self.workspace)
        self.assertEqual(reopened.request_run("resume", payload), self.run)
        self.assertEqual(reopened.questions(self.run, False)[0]["answer"], answer)
        self.assertIsNone(reopened.request("resume", payload))

    def test_abrupt_exit_keeps_the_bound_run_and_external_event_without_a_final_receipt(self):
        code = "\n".join(
            [
                "from noema.ledger import Ledger",
                "import os, sys",
                "ledger = Ledger(sys.argv[1], sys.argv[2])",
                "with ledger.atomic():",
                "    run = ledger.start({'id': 'external', 'revision': 'r1'}, {})",
                "    ledger.save_frame(run['id'], '$program', {'root': 'fixed'})",
                "    ledger.save_frame(run['id'], '$context', {'inputs': {}})",
                "    ledger.event(run['id'], 'program_pinned', {'fingerprint': 'fixed'})",
                "    ledger.request_run('external', {'action': 'start'}, run['id'])",
                "with ledger.atomic():",
                "    ledger.event(run['id'], 'action_completed', {'value': 'delivered'})",
                "    ledger.save_frame(run['id'], 'root', {'pc': 1})",
                "os._exit(0)",
            ]
        )
        subprocess.run(
            [sys.executable, "-B", "-c", code, str(self.project), str(self.workspace)],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        payload = {"action": "start"}
        reopened = Ledger(self.project, self.workspace)
        run_id = reopened.request_run("external", payload)
        self.assertIsNotNone(run_id)
        self.assertEqual(reopened.run(run_id)["status"], "interrupted")
        self.assertIsNone(reopened.request("external", payload))
        before = reopened.events(run_id)
        self.assertEqual(
            [event["kind"] for event in before], ["program_pinned", "action_completed"]
        )
        self.assertEqual(reopened.frames(run_id)["root"], {"pc": 1})
        self.assertEqual(reopened.request_run("external", payload, run_id), run_id)
        self.assertEqual(reopened.events(run_id), before)

    def test_competing_request_run_bindings_have_one_immutable_winner(self):
        ledgers = [Ledger(self.project, self.workspace) for _ in range(4)]
        runs = [self.ledger.start(self.component, {"x": index})["id"] for index in range(4)]

        def bind(index):
            try:
                return ledgers[index].request_run("competing", {}, runs[index])
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(bind, range(4)))
        winners = [run_id for run_id in results if run_id is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.ledger.request_run("competing", {}), winners[0])
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(
                executor.map(
                    lambda ledger: ledger.request_run("competing", {}, winners[0]), ledgers
                )
            )
        self.assertEqual(results, winners * 4)

    def test_events_and_frames_commit_or_rollback_together(self):
        with self.assertRaises(RuntimeError), self.ledger.atomic():
            self.ledger.event(self.run, "started", {"step": "a"})
            self.ledger.save_frame(self.run, "root", {"pc": 1})
            self.ledger.cache_put("cache", {"value": 2})
            raise RuntimeError("interrupt")
        self.assertEqual(self.ledger.events(self.run), [])
        self.assertEqual(self.ledger.frames(self.run), {})
        self.assertIsNone(self.ledger.cache_get("cache"))
        with self.ledger.atomic():
            first = self.ledger.event(self.run, "started", {"step": "a"})
            self.ledger.save_frame(self.run, "root", {"pc": 1})
            with self.assertRaises(RuntimeError), self.ledger.atomic():
                self.ledger.save_frame(self.run, "root", {"pc": 8})
                self.ledger.event(self.run, "discarded", {})
                raise RuntimeError("inner")
            self.assertEqual(self.ledger.frames(self.run), {"root": {"pc": 1}})
            last = self.ledger.event(self.run, "finished", {})
        self.assertEqual([event["sequence"] for event in self.ledger.events(self.run)], [1, 2])
        self.assertEqual(self.ledger.events(self.run), [first, last])

    def test_parallel_writers_have_contiguous_event_sequences(self):
        ledgers = [Ledger(self.project, self.workspace) for _ in range(4)]

        def write(index):
            for count in range(5):
                ledgers[index].event(self.run, "item", {"writer": index, "count": count})

        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(write, range(4)))
        self.assertEqual(
            [event["sequence"] for event in self.ledger.events(self.run)], list(range(1, 21))
        )

    def test_start_keeps_component_metadata_and_does_not_orphan_the_owner(self):
        component = {
            "id": "urn:custom",
            "revision": "r1",
            "program": {"root": "x"},
            "environment": {"python": "3.12"},
        }
        run = self.ledger.start(component, {"nested": [1]}, base=self.run, simulation=True)
        self.assertEqual(run["component"], component)
        self.assertEqual(run["base"], self.run)
        self.assertTrue(run["simulation"])
        self.assertEqual(Ledger(self.project, self.workspace).run(run["id"])["status"], "running")
        with self.ledger.connection() as db:
            db.execute("UPDATE runs SET owner_start = ? WHERE id = ?", ("another-start", run["id"]))
        recovered = Ledger(self.project, self.workspace).run(run["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertEqual(recovered["detail"]["reason"], "owner_interrupted")
        program = Program(self.component, {}, "fingerprint")
        self.assertEqual(self.ledger.start(program, {})["fingerprint"], "fingerprint")

    def test_dead_process_is_recovered_without_releasing_physical_intent(self):
        code = "\n".join(
            [
                "from noema.ledger import Ledger",
                "import sys, time",
                "ledger = Ledger(sys.argv[1], sys.argv[2])",
                "run = ledger.start({'id':'child','revision':'r1'}, {})",
                "ledger.reserve(run['id'], 'event', 'device', 'ready', 'exclusive')",
                "print(run['id'], flush=True)",
                "time.sleep(60)",
            ]
        )
        child = subprocess.Popen(
            [sys.executable, "-B", "-c", code, str(self.project), str(self.workspace)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            child_run = child.stdout.readline().strip()
            self.assertTrue(child_run.startswith("urn:noema:run:"))
            self.assertEqual(
                Ledger(self.project, self.workspace).run(child_run)["status"], "running"
            )
        finally:
            child.terminate()
            child.communicate(timeout=10)
        recovered = Ledger(self.project, self.workspace)
        self.assertEqual(recovered.run(child_run)["status"], "interrupted")
        with self.assertRaisesRegex(ValueError, "reserved"):
            recovered.reserve(self.run, "new", "device", "ready", "exclusive")
        recovered.release(child_run, "event", "device")
        recovered.reserve(self.run, "new", "device", "ready", "exclusive")

    def test_questions_answers_artifacts_findings_and_cache(self):
        question = self.ledger.question(self.run, "input", {"question": "Which value?"})
        self.assertEqual(
            question["id"],
            self.ledger.question(self.run, "input", {"question": "Which value?"})["id"],
        )
        self.assertEqual(self.ledger.questions(self.run), [question])
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.ledger.question(self.run, "input", {"question": "Changed?"})
        answer = {"value": 2, "source": "measurement"}
        self.ledger.answer(question["id"], answer)
        self.ledger.answer(question["id"], answer)
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.ledger.answer(question["id"], {"value": 3})
        self.assertEqual(self.ledger.questions(self.run), [])
        self.assertEqual(self.ledger.questions(self.run, False)[0]["answer"], answer)
        ref = self.ledger.put(b"output")
        self.ledger.record_artifact(self.run, "output", "result", ref)
        self.ledger.record_artifact(self.run, "output", "result", ref)
        self.assertEqual(
            self.ledger.artifacts(self.run), [{"role": "output", "name": "result", "ref": ref}]
        )
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.ledger.record_artifact(self.run, "output", "result", self.ledger.put(b"new"))
        finding = {"id": "claim", "verdict": "pass", "evidence": [{"event": "event"}]}
        self.assertEqual(self.ledger.finding(self.run, finding), finding)
        self.ledger.finding(self.run, finding)
        self.assertEqual(self.ledger.findings(self.run), [finding])
        self.ledger.cache_put("cache", {"value": 2})
        self.assertEqual(self.ledger.cache_get("cache"), {"value": 2})
        self.ledger.cache_put("cache", {"value": 3})
        self.assertEqual(self.ledger.cache_get("cache"), {"value": 3})
        self.ledger.update_run(self.run, "completed", {"outputs": {"x": 2}})
        self.assertEqual(self.ledger.run(self.run)["detail"], {"outputs": {"x": 2}})

    def test_shared_physical_states_and_simulation_are_separate(self):
        other = Ledger(Path(self.temporary.name) / "other", self.workspace)
        run = other.start(self.component, {})["id"]
        simulated = other.start(self.component, {}, simulation=True)["id"]
        self.ledger.reserve(self.run, "e1", "battery", "charged", "exclusive")
        with self.assertRaisesRegex(ValueError, "reserved"):
            other.reserve(run, "e2", "battery", "charged", "exclusive")
        other.reserve(simulated, "e2", "battery", "charged", "exclusive")
        other.release(simulated, "e2", "battery", consumed=True)
        self.ledger.release(self.run, "e1", "battery", successor_state="empty")
        with self.assertRaisesRegex(ValueError, "state"):
            other.reserve(run, "e2", "battery", "charged", "exclusive")
        other.reserve(run, "e2", "battery", "empty", "exclusive")
        with self.assertRaisesRegex(ValueError, "reissued"):
            other.release(run, "e2", "battery", successor_state="charged")
        other.release(run, "e2", "battery")
        other.release(run, "e2", "battery")
        with self.assertRaisesRegex(ValueError, "retry"):
            other.release(run, "e2", "battery", consumed=True)
        self.ledger.reserve(self.run, "e3", "battery", "empty", "consumable")
        self.ledger.release(self.run, "e3", "battery")
        with self.assertRaisesRegex(ValueError, "state"):
            other.reserve(run, "e4", "battery", "empty", "exclusive")

    def test_physical_state_participates_in_atomic_rollback(self):
        with self.assertRaises(RuntimeError), self.ledger.atomic():
            self.ledger.reserve(self.run, "e", "sample", "raw", "consumable")
            self.ledger.event(self.run, "reserved", {})
            self.ledger.save_frame(self.run, "root", {"pc": 1})
            raise RuntimeError("rollback")
        self.assertEqual(self.ledger.events(self.run), [])
        self.assertEqual(self.ledger.frames(self.run), {})
        row = self.ledger.reserve(self.run, "e", "sample", "raw", "consumable")
        self.assertFalse(row["released"])
        self.ledger.release(self.run, "e", "sample", successor_state="cooked")
        self.ledger.reserve(self.run, "next", "sample", "cooked", "exclusive")

    def test_read_reservations_can_coexist_without_modifying_state(self):
        other = self.ledger.start(self.component, {})["id"]
        self.ledger.reserve(self.run, "a", "device", "ready", "read")
        self.ledger.reserve(other, "b", "device", "ready", "read")
        with self.assertRaisesRegex(ValueError, "reserved"):
            self.ledger.reserve(other, "c", "device", "ready", "exclusive")
        with self.assertRaisesRegex(ValueError, "read reservation"):
            self.ledger.release(self.run, "a", "device", consumed=True)
        self.ledger.release(self.run, "a", "device")
        self.ledger.release(other, "b", "device")
        self.ledger.reserve(other, "c", "device", "ready", "exclusive")

    def test_resource_state_is_read_only_and_keeps_simulation_separate(self):
        self.assertIsNone(self.ledger.resource_state("battery"))
        self.assertIsNone(self.ledger.resource_state("battery", simulation=True))
        self.ledger.reserve(self.run, "real", "battery", "charged", "exclusive")
        self.ledger.release(self.run, "real", "battery", successor_state="empty")
        expected = {
            "simulation": False,
            "object_id": "battery",
            "state": "empty",
            "consumed": False,
        }
        self.assertEqual(self.ledger.resource_state("battery"), expected)
        self.assertIsNone(self.ledger.resource_state("battery", simulation=True))
        simulated = self.ledger.start(self.component, {}, simulation=True)["id"]
        self.ledger.reserve(simulated, "simulated", "battery", "charged", "consumable")
        self.ledger.release(simulated, "simulated", "battery")
        self.assertEqual(
            self.ledger.resource_state("battery", simulation=True),
            {"simulation": True, "object_id": "battery", "state": "charged", "consumed": True},
        )
        self.assertEqual(self.ledger.resource_state("battery"), expected)
        other = Ledger(Path(self.temporary.name) / "other", self.workspace)
        self.assertEqual(other.resource_state("battery"), expected)
        self.assertIsNone(other.resource_state("unknown"))

    def test_connection_rows_are_dicts_and_failed_operations_release_the_database(self):
        with self.ledger.connection() as db:
            self.assertIsInstance(db.execute("SELECT 1 AS value").fetchone(), dict)
        with self.assertRaises(sqlite3.IntegrityError):
            self.ledger.save_frame("absent", "root", {})
        self.ledger.save_frame(self.run, "root", {"pc": 2})
        self.assertEqual(self.ledger.frames(self.run), {"root": {"pc": 2}})
        with self.assertRaises(KeyError):
            self.ledger.run("absent")
        self.assertEqual(self.ledger.run(self.run)["owner_pid"], os.getpid())

    def test_executor_keeps_business_failure_verified_and_findings_idempotent(self):
        from noema.executor import Execution

        calculate = self.ledger.put(
            b"def run(inputs, parameters):\n    return {'verdict': 'fail', 'value': inputs['x']}\n"
        )
        verify = self.ledger.put(
            b"def run(inputs, parameters):\n    return inputs['report']['value'] == inputs['x']\n"
        )
        component = Component(
            "urn:test:budget",
            "r1",
            {
                "inputs": {"x": {"schema": {"type": "integer"}}},
                "outputs": {"report": {"binding": {"step": "calculate"}}},
                "process": [
                    {
                        "id": "calculate",
                        "op": "run",
                        "effect": "pure",
                        "inputs": {"x": {"input": "x"}},
                        "driver": {
                            "kind": "python",
                            "source": {"artifact": calculate},
                            "entry_file": "calculate.py",
                        },
                    },
                    {
                        "id": "verify",
                        "op": "run",
                        "effect": "pure",
                        "independent": True,
                        "inputs": {"report": {"step": "calculate"}, "x": {"input": "x"}},
                        "driver": {
                            "kind": "python",
                            "source": {"artifact": verify},
                            "entry_file": "verify.py",
                        },
                    },
                ],
                "claims": [
                    {
                        "id": "budget",
                        "expected": "any",
                        "checks": ["verify"],
                        "arguments": {"x": {"input": "x"}},
                        "result": {"step": "calculate"},
                    }
                ],
            },
            str(self.project),
        )
        from noema.compiler import key, program_fingerprint

        pinned = {key(component): component}
        program = Program(component, pinned, program_fingerprint(pinned, {}, {}))
        run = self.ledger.start(program, {"x": 8})
        first = Execution(self.ledger, program, run).drive({"x": 8})
        self.assertEqual(first["status"], "completed", first)
        self.assertEqual(first["judgments"][0]["verdict"], "fail")
        self.assertEqual(first["acceptance"]["status"], "satisfied")
        self.assertEqual(len(first["work"]), 2)
        events = self.ledger.events(run["id"])
        second = Execution(self.ledger, program, run).drive({"x": 8})
        self.assertEqual(second["work"], [])
        self.assertEqual(len(self.ledger.findings(run["id"])), 1)
        self.assertEqual(self.ledger.events(run["id"]), events)
        other_run = self.ledger.start(program, {"x": 8})
        reused = Execution(self.ledger, program, other_run).drive({"x": 8})
        self.assertEqual(reused["status"], "completed", reused)
        self.assertEqual(len(reused["reused"]), 2)
        self.assertEqual(
            reused["judgments"][0]["proposition"], first["judgments"][0]["proposition"]
        )


class EvidenceTests(unittest.TestCase):
    def claim(self, **fields):
        return {
            "id": "claim",
            "relation": "urn:test:fits",
            "scope": "urn:test:scope",
            "arguments": {"x": {"input": "x", "pointer": "/value"}},
            "checks": ["verify"],
            **fields,
        }

    def observation(self, value=True, **fields):
        return {
            "step": "verify",
            "event": "event",
            "result": value,
            "conditions": [],
            "origins": ["measurement"],
            "independent": True,
            **fields,
        }

    def evaluate(self, claim=None, observations=None, inputs=None, steps=None):
        return evidence.evaluate(
            [claim or self.claim()],
            observations if observations is not None else [self.observation()],
            inputs or {"x": {"value": 2}},
            steps or {},
        )[0]

    def test_boolean_none_and_reports_preserve_the_business_verdict(self):
        for value, expected in (
            (True, "pass"),
            (False, "fail"),
            (None, "unknown"),
            ({"verdict": "fail", "basis": "over budget"}, "fail"),
            ({"verdict": "conflict"}, "conflict"),
        ):
            with self.subTest(value=value):
                result = self.evaluate(observations=[self.observation(value)])
                self.assertEqual(result["verdict"], expected)
                self.assertEqual(result["evidence"][0]["result"], value)
                self.assertEqual(result["evidence"][0]["event"], "event")

    def test_selected_named_values_define_identity_without_check_or_execution_identity(self):
        first = self.evaluate()
        second = self.evaluate(
            self.claim(id="other", checks=["different"]),
            [self.observation(step="different", event="new", checker_revision="another-revision")],
            inputs={"x": {"value": 2, "irrelevant": 100}},
        )
        self.assertEqual(first["proposition"], second["proposition"])
        for claim, inputs in (
            (self.claim(), {"x": {"value": 3}}),
            (self.claim(semantics={"unitCode": "kWh"}), None),
            (self.claim(assumptions=["constant mass"]), None),
            (self.claim(scope="another"), None),
        ):
            self.assertNotEqual(
                first["proposition"], self.evaluate(claim, inputs=inputs)["proposition"]
            )
        swapped = self.claim(arguments={"other": {"input": "x", "pointer": "/value"}})
        self.assertNotEqual(first["proposition"], self.evaluate(swapped)["proposition"])

    def test_conditions_keep_the_actual_sources_and_remain_conditional(self):
        observations = [
            self.observation(conditions=["calibration assumed"], event="first"),
            self.observation(
                {"verdict": "pass", "conditions": ["calibration assumed"]},
                event="second",
                origins=["other measurement"],
            ),
        ]
        result = self.evaluate(observations=observations)
        self.assertEqual(result["verdict"], "conditional")
        self.assertEqual(
            {condition["event"] for condition in result["conditions"]}, {"first", "second"}
        )
        self.assertEqual(evidence.acceptance([result])["status"], "conditional")
        observations.append(self.observation(True, event="unconditional"))
        result = self.evaluate(observations=observations)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["conditions"], [])
        self.assertEqual(len(result["evidence"]), 3)

    def test_repeated_proofs_do_not_vote_away_a_conflict(self):
        observations = [self.observation(event=f"pass-{i}") for i in range(5)]
        observations.append(self.observation(False, event="fail"))
        result = self.evaluate(observations=observations)
        self.assertEqual(result["verdict"], "conflict")
        self.assertEqual(len(result["evidence"]), 6)
        self.assertEqual(evidence.acceptance([result])["status"], "conflict")
        observations = [self.observation(), self.observation({"verdict": "conflict"})]
        self.assertEqual(self.evaluate(observations=observations)["verdict"], "conflict")

    def test_missing_skipped_unknown_and_cyclic_proof_is_not_accepted(self):
        absent = self.evaluate(observations=[])
        self.assertEqual(absent["verdict"], "unknown")
        self.assertEqual(absent["limits"][0]["reason"], "missing_check")
        skipped = self.evaluate(observations=[self.observation("skip")])
        self.assertEqual(skipped["verdict"], "unknown")
        self.assertEqual(skipped["evidence"][0]["reason"], "skipped")
        no_input = self.evaluate(self.claim(arguments={"x": {"input": "absent"}}))
        self.assertIsNone(no_input["proposition"])
        self.assertEqual(no_input["verdict"], "unknown")
        cycle = evidence.evaluate(
            [self.claim(id="a", premises=["b"]), self.claim(id="b", premises=["a"])],
            [self.observation()],
            {"x": {"value": 2}},
            {},
        )
        self.assertEqual([item["verdict"] for item in cycle], ["unknown", "unknown"])
        self.assertTrue(
            all(any(limit["reason"] == "cycle" for limit in item["limits"]) for item in cycle)
        )

    def test_expectations_and_descriptive_findings(self):
        false = self.evaluate(self.claim(expected="fail"), [self.observation(False)])
        self.assertEqual(evidence.acceptance([false])["status"], "satisfied")
        any_result = self.evaluate(self.claim(expected="any"), [self.observation(False)])
        self.assertEqual(evidence.acceptance([any_result])["status"], "satisfied")
        any_unknown = self.evaluate(self.claim(expected="any"), [self.observation(None)])
        self.assertEqual(evidence.acceptance([any_unknown])["status"], "unknown")
        descriptive = self.evaluate(
            self.claim(id="descriptive", required=False), [self.observation(False)]
        )
        self.assertEqual(evidence.acceptance([false, descriptive])["status"], "satisfied")
        self.assertEqual(evidence.acceptance([])["status"], "unknown")
        self.assertEqual(evidence.acceptance([descriptive])["status"], "unknown")

    def test_result_binding_is_verified_separately_from_the_invariant(self):
        claim = self.claim(result={"step": "bill", "pointer": "/decision"}, expected="any")
        steps = {"bill": {"decision": {"verdict": "fail", "basis": "over budget"}}}
        result = self.evaluate(claim, steps=steps)
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["result"], steps["bill"]["decision"])
        self.assertEqual(result["evidence"][0]["event"], "event")
        self.assertEqual(evidence.acceptance([result])["status"], "satisfied")
        rejected = self.evaluate(claim, [self.observation(False)], steps=steps)
        self.assertEqual(rejected["verdict"], "unknown")
        self.assertEqual(rejected["evidence"][0]["verdict"], "fail")
        conditional = self.evaluate(claim, [self.observation(conditions=["assumed"])], steps=steps)
        self.assertEqual(conditional["verdict"], "conditional")
        self.assertEqual(conditional["conclusion"], "fail")
        unverified = self.evaluate(self.claim(result={"literal": False}, checks=[]))
        self.assertEqual(unverified["verdict"], "unknown")

    def test_premises_gate_the_conclusion_and_preserve_conditions(self):
        claims = [
            self.claim(id="premise", expected="fail", checks=["pre"]),
            self.claim(id="conclusion", relation="urn:test:other", premises=["premise"]),
        ]
        observations = [self.observation(False, step="pre"), self.observation(False)]
        results = evidence.evaluate(claims, observations, {"x": {"value": 2}}, {})
        self.assertEqual([result["verdict"] for result in results], ["fail", "fail"])
        claims[0]["expected"] = "pass"
        results = evidence.evaluate(claims, observations, {"x": {"value": 2}}, {})
        self.assertEqual(results[1]["verdict"], "unknown")
        claims[0]["expected"] = "fail"
        observations[0]["conditions"] = ["assumed premise"]
        results = evidence.evaluate(claims, observations, {"x": {"value": 2}}, {})
        self.assertEqual(results[1]["verdict"], "conditional")
        self.assertEqual(results[1]["conditions"][0]["event"], "event")
        claims[0]["expected"] = "pass"
        results = evidence.evaluate(claims, observations, {"x": {"value": 2}}, {})
        self.assertEqual(results[1]["verdict"], "unknown")

    def test_result_source_conditions_cannot_be_dropped_by_an_unrelated_checker(self):
        result = self.evaluate(
            self.claim(result={"step": "report"}, expected="any"),
            [
                self.observation(),
                self.observation(
                    {"verdict": "fail"}, step="report", event="source", conditions=["estimated"]
                ),
            ],
            steps={"report": {"verdict": "fail"}},
        )
        self.assertEqual(result["verdict"], "conditional")
        self.assertEqual(result["conclusion"], "fail")
        self.assertEqual(result["conditions"][0]["event"], "source")
        self.assertEqual(result["outcome"]["event"], "source")

    def test_same_proposition_conflict_propagates_to_its_dependents(self):
        claims = [
            self.claim(id="a", checks=["yes"]),
            self.claim(id="b", checks=["no"]),
            self.claim(id="derived", relation="urn:test:derived", checks=[], premises=["a"]),
        ]
        results = evidence.evaluate(
            claims,
            [self.observation(step="yes"), self.observation(False, step="no")],
            {"x": {"value": 2}},
            {},
        )
        self.assertEqual([result["verdict"] for result in results], ["conflict"] * 3)
        self.assertEqual({proof["step"] for proof in results[0]["evidence"]}, {"yes", "no"})

    def test_independent_requirement_is_explicit_and_inputs_are_not_mutated(self):
        claim = self.claim(independent=True)
        observations = [self.observation(independent=False)]
        original = deepcopy((claim, observations))
        result = self.evaluate(claim, observations)
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual((claim, observations), original)
        ordinary = self.evaluate(observations=observations)
        self.assertEqual(ordinary["verdict"], "pass")

    def test_unrelated_claim_ids_have_distinct_identity_without_a_relation(self):
        results = evidence.evaluate(
            [{"id": "one", "checks": ["a"]}, {"id": "two", "checks": ["b"]}],
            [self.observation(step="a"), self.observation(False, step="b")],
            {},
            {},
        )
        self.assertEqual([result["verdict"] for result in results], ["pass", "fail"])


class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        self.ledger = Ledger(self.root, self.root.parent)
        (self.root / "left.py").write_text(
            "def run(inputs, parameters):\n    return inputs['x'] == parameters['target']\n"
        )
        (self.root / "right.py").write_text(
            "def run(inputs, parameters):\n    return inputs['x'] > 0\n"
        )

    def definition(self, *, target=3, scope="bench", assumptions=None):
        from noema.model import FORMAT

        return {
            "format": FORMAT,
            "id": "urn:test:two-checks",
            "version": "1",
            "title": "Two observations",
            "scope": "Recorded bench readings",
            "inputs": {name: {"concept": "urn:test:reading"} for name in ["a", "b"]},
            "process": [
                {
                    "id": "left",
                    "op": "run",
                    "effect": "pure",
                    "inputs": {"x": {"input": "a"}},
                    "driver": {
                        "kind": "python",
                        "source": "left.py",
                        "parameters": {"target": target},
                    },
                },
                {
                    "id": "right",
                    "op": "run",
                    "effect": "pure",
                    "inputs": {"x": {"input": "b"}},
                    "driver": {"kind": "python", "source": "right.py"},
                },
            ],
            "claims": [
                {
                    "id": "a",
                    "checks": ["left"],
                    "relation": "urn:test:a",
                    "scope": scope,
                    "arguments": {"reading": {"input": "a"}},
                    "assumptions": assumptions or [],
                },
                {
                    "id": "b",
                    "checks": ["right"],
                    "relation": "urn:test:b",
                    "arguments": {"reading": {"input": "b"}},
                },
                {
                    "id": "dependent",
                    "premises": ["a"],
                    "relation": "urn:test:derived",
                    "arguments": {"reading": {"input": "a"}},
                },
            ],
        }

    def start(self, request, *, definition=None, inputs=None, simulation=False, sources=None):
        from noema import api

        result = api.advance(
            str(self.root),
            detail=True,
            request=request,
            definition=definition or self.definition(),
            inputs=inputs or {"a": 3, "b": 4},
            simulation=simulation,
            sources=sources or {"a": {"source": "urn:test:meter"}},
        )
        self.assertEqual(result["status"], "completed", result)
        return result["run"]

    def citation(self, run_id, index=0):
        finding = self.ledger.findings(run_id)[index]
        return {"run": run_id, "support": evidence.support_identity(finding)}

    def test_current_rebuild_preserves_originals_without_running_any_driver(self):
        run = self.start("first")
        before = self.ledger.findings(run)
        events = self.ledger.events(run)
        with (
            patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")),
            patch("noema.drivers.identity", side_effect=AssertionError("Runtime probe")),
        ):
            result = evidence.recheck(self.ledger, run)
        self.assertEqual(result["then"], before)
        self.assertTrue(result["integrity"]["ok"], result["integrity"])
        self.assertFalse(result["reexecuted"])
        self.assertEqual(result["changes"], [])
        self.assertEqual([row["verdict"] for row in result["now"]], ["pass"] * 3)
        self.assertEqual(result["now"][0]["rules_version"], evidence.RULES_VERSION)
        self.assertEqual(self.ledger.findings(run), before)
        after = self.ledger.events(run)
        self.assertEqual(after[:-1], events)
        self.assertEqual(after[-1]["kind"], "judgment_rechecked")
        self.assertEqual(after[-1]["detail"]["now"], result["now"])

    def test_withdrawals_are_scoped_and_propagate_through_premises(self):
        run = self.start("base")
        record = self.ledger.findings(run)[0]
        for withdrawn in (
            "urn:test:meter",
            "root/left",
            record["evidence"][0]["event"],
            evidence.support_identity(record),
            digest((self.root / "left.py").read_bytes()),
        ):
            with self.subTest(withdrawn=withdrawn):
                result = evidence.recheck(self.ledger, run, withdrawn=[withdrawn])
                self.assertEqual(
                    [row["verdict"] for row in result["now"]],
                    ["unknown", "pass", "unknown"],
                    result["integrity"],
                )
                self.assertIn("withdrawn", result["now"][0]["limits"][0]["reason"])
                self.assertEqual({change["id"] for change in result["changes"]}, {"a", "dependent"})
        self.assertEqual(self.ledger.findings(run)[0], record)

    def test_withdrawing_an_unused_checker_does_not_invalidate_other_claims(self):
        run = self.start("base")
        result = evidence.recheck(self.ledger, run, withdrawn=["root/right"])
        self.assertEqual([row["verdict"] for row in result["now"]], ["pass", "unknown", "pass"])
        self.assertEqual(
            {(change["invocation"], change["id"]) for change in result["changes"]}, {("root", "b")}
        )

    def test_opposite_support_conflict_disappears_when_that_source_is_withdrawn(self):
        base = self.start("base")
        opposite = self.start("opposite", definition=self.definition(target=5))
        citation = self.citation(opposite)
        result = evidence.recheck(self.ledger, base, additional=[citation])
        self.assertEqual(result["now"][0]["verdict"], "conflict")
        result = evidence.recheck(self.ledger, base, additional=[citation], withdrawn=[opposite])
        self.assertEqual([row["verdict"] for row in result["now"]], ["pass", "pass", "pass"])
        self.assertIn("withdrawn", result["integrity"]["issues"][0]["reason"])

    def test_missing_completion_and_invalid_rules_are_not_current_proof(self):
        run = self.start("base")
        changed = evidence.recheck(self.ledger, run, rules_version="noema.evidence/2")
        self.assertTrue(all(j["verdict"] == "unknown" for j in changed["now"]))
        self.assertEqual(changed["integrity"]["issues"][0]["reason"], "rules_version_mismatch")
        event = next(e for e in self.ledger.events(run) if e["kind"] == "action_completed")
        with self.ledger.connection() as db:
            db.execute("DELETE FROM events WHERE id = ?", (event["id"],))
        result = evidence.recheck(self.ledger, run)
        self.assertEqual(result["now"][0]["verdict"], "unknown")
        self.assertEqual(result["now"][1]["verdict"], "pass")
        self.assertEqual(result["now"][0]["limits"][0]["reason"], "missing_completion")

    def test_failed_completion_is_unknown_even_when_a_pass_was_recorded(self):
        run = self.start("base")
        event = next(
            event for event in self.ledger.events(run) if event["kind"] == "action_completed"
        )
        event["detail"].update(status="failed", returncode=1)
        with self.ledger.connection() as db:
            db.execute(
                "UPDATE events SET detail = ? WHERE id = ?",
                (json.dumps(event["detail"]), event["id"]),
            )
        current = evidence.recheck(self.ledger, run)
        self.assertEqual(current["then"][0]["verdict"], "pass")
        self.assertEqual(current["now"][0]["verdict"], "unknown")
        self.assertEqual(current["now"][1]["verdict"], "pass")
        self.assertIn("failed_completion", current["now"][0]["limits"][0]["reason"])

    def test_tampered_source_and_artifact_bytes_affect_only_consumers(self):
        run = self.start("base")
        frames = self.ledger.frames(run)
        package = frames["$program"]["components"][frames["root"]["component"]]
        file = Path(package["directory"]) / "left.py"
        original = file.read_bytes()
        file.write_bytes(b"changed")
        result = evidence.recheck(self.ledger, run)
        self.assertEqual([row["verdict"] for row in result["now"]], ["unknown", "pass", "unknown"])
        self.assertIn("material", result["integrity"]["issues"][0]["reason"])
        file.write_bytes(original)
        ref = package["assets"]["left.py"]
        (self.ledger.objects / ref.removeprefix("sha256:")).write_bytes(b"corrupt")
        result = evidence.recheck(self.ledger, run)
        self.assertEqual([row["verdict"] for row in result["now"]], ["unknown", "pass", "unknown"])
        self.assertIn("checksum", result["integrity"]["issues"][0]["reason"])

    def test_tampered_frame_and_action_data_are_not_proof(self):
        run = self.start("base")
        frame = self.ledger.frames(run)["root"]
        altered = deepcopy(frame)
        altered["steps"]["left"] = 1
        self.ledger.save_frame(run, "root", altered)
        result = evidence.recheck(self.ledger, run)
        self.assertEqual(result["now"][0]["verdict"], "unknown")
        self.assertEqual(result["now"][1]["verdict"], "pass")
        self.ledger.save_frame(run, "root", frame)
        event = next(e for e in self.ledger.events(run) if e["kind"] == "action_started")
        event["detail"]["input_digest"] = digest({"x": 100})
        with self.ledger.connection() as db:
            db.execute(
                "UPDATE events SET detail = ? WHERE id = ?",
                (json.dumps(event["detail"]), event["id"]),
            )
        result = evidence.recheck(self.ledger, run)
        self.assertEqual(result["now"][0]["verdict"], "unknown")
        self.assertEqual(result["now"][1]["verdict"], "pass")
        self.assertIn("input", result["integrity"]["issues"][0]["reason"])

    def test_opposite_support_requires_an_exact_citation_and_proposition(self):
        base = self.start("base")
        opposite = self.start("opposite", definition=self.definition(target=5))
        citation = self.citation(opposite)
        for item in (
            {"verdict": "fail"},
            {**citation, "verdict": "fail"},
            {"run": opposite, "support": "invented"},
            self.citation(base),
        ):
            with self.subTest(item=item), self.assertRaises(ValueError):
                evidence.recheck(self.ledger, base, additional=[item])
        for setting in ({"assumptions": ["constant temperature"]}, {"scope": "outside"}):
            different = self.start(str(setting), definition=self.definition(target=5, **setting))
            result = evidence.recheck(self.ledger, base, additional=[self.citation(different)])
            self.assertEqual(result["now"][0]["verdict"], "pass")
            self.assertEqual(result["changes"], [])
        result = evidence.recheck(self.ledger, base, additional=[citation, citation])
        self.assertEqual(
            [row["verdict"] for row in result["now"]], ["conflict", "pass", "conflict"]
        )
        self.assertEqual(len(result["now"][0]["evidence"]), 2)
        self.assertEqual(result["then"][0]["verdict"], "pass")
        self.assertEqual(self.ledger.findings(base)[0]["verdict"], "pass")
        rejected = evidence.recheck(self.ledger, base, additional=[citation], withdrawn=[opposite])
        self.assertEqual(rejected["now"][0]["verdict"], "pass")
        self.assertFalse(rejected["integrity"]["ok"])

    def test_reused_event_aliases_count_once_and_require_original_events(self):
        base = self.start("base")
        alias = self.start("alias")
        self.assertEqual(self.citation(base)["support"], self.citation(alias)["support"])
        result = evidence.recheck(self.ledger, base, additional=[self.citation(alias)])
        self.assertTrue(result["integrity"]["ok"], result["integrity"])
        self.assertEqual(len(result["now"][0]["evidence"]), 1)
        self.assertEqual(result["changes"], [])
        event = self.ledger.findings(base)[0]["evidence"][0]["event"]
        result = evidence.recheck(self.ledger, alias, withdrawn=[event])
        self.assertEqual([row["verdict"] for row in result["now"]], ["unknown", "pass", "unknown"])

    def test_simulated_support_cannot_enter_a_real_assessment(self):
        base = self.start("base")
        other = self.start("simulated", definition=self.definition(target=5), simulation=True)
        with self.assertRaisesRegex(ValueError, "simulation"):
            evidence.recheck(self.ledger, base, additional=[self.citation(other)])

    def test_incomplete_runs_do_not_promote_partial_findings(self):
        from noema import api

        result = api.advance(
            str(self.root),
            detail=True,
            request="paused",
            definition=self.definition(),
            inputs={"a": 3, "b": 4},
            limits={"steps": 1},
        )
        self.assertEqual(result["status"], "limit")
        current = evidence.recheck(self.ledger, result["run"])
        self.assertFalse(current["integrity"]["ok"])
        self.assertEqual(current["then"], [])
        self.assertEqual({item["id"] for item in current["now"]}, {"a", "b", "dependent"})
        self.assertTrue(all(item["verdict"] == "unknown" for item in current["now"]))

    def test_a_forged_finding_cannot_become_additional_proof(self):
        base = self.start("base")
        other = self.start("other")
        forged = deepcopy(self.ledger.findings(other)[0])
        forged.update(verdict="fail", relation="urn:test:invented", proposition="invented")
        self.ledger.finding(other, forged)
        result = evidence.recheck(
            self.ledger,
            base,
            additional=[{"run": other, "support": evidence.support_identity(forged)}],
        )
        self.assertEqual(result["now"][0]["verdict"], "pass")
        self.assertFalse(result["integrity"]["ok"])

    def test_a_withdrawn_opposite_in_the_same_run_is_not_retained_as_conflict(self):
        definition = self.definition()
        definition["process"].insert(
            1,
            {
                "id": "opposite",
                "op": "run",
                "effect": "pure",
                "inputs": {"x": {"input": "a"}},
                "driver": {"kind": "python", "source": "left.py", "parameters": {"target": 5}},
            },
        )
        definition["claims"].append(
            {**deepcopy(definition["claims"][0]), "id": "opposite", "checks": ["opposite"]}
        )
        run = self.start("same-run-conflict", definition=definition)
        findings = self.ledger.findings(run)
        self.assertEqual(findings[0]["verdict"], "conflict")
        current = evidence.recheck(self.ledger, run, withdrawn=["root/opposite"])
        self.assertEqual(
            {item["id"]: item["verdict"] for item in current["now"]},
            {"a": "pass", "b": "pass", "dependent": "pass", "opposite": "unknown"},
        )

    def test_original_conditions_cannot_be_deleted_from_frame_observations(self):
        run = self.start(
            "conditional", sources={"a": {"source": "urn:test:meter", "conditions": ["estimated"]}}
        )
        before = self.ledger.findings(run)
        current = evidence.recheck(self.ledger, run)
        self.assertEqual(current["now"][0]["verdict"], "conditional")
        self.assertEqual(current["now"][0]["conditions"], before[0]["conditions"])
        frame = self.ledger.frames(run)["root"]
        frame["observations"][0]["conditions"] = []
        self.ledger.save_frame(run, "root", frame)
        current = evidence.recheck(self.ledger, run)
        self.assertEqual(current["now"][0]["verdict"], "unknown")
        self.assertEqual(self.ledger.findings(run), before)

    def test_artifact_inputs_are_checked_as_bytes_without_reexecution(self):
        (self.root / "left.py").write_text(
            "def run(inputs, parameters):\n    return len(inputs['x']) == 3\n"
        )
        ref = self.ledger.put(b"raw")
        definition = self.definition()
        definition["inputs"]["a"]["schema"] = {
            "type": "object", "required": ["artifact"],
            "properties": {"artifact": {"type": "string", "pattern": "^sha256:"}},
        }
        run = self.start("artifact", definition=definition, inputs={"a": {"artifact": ref}, "b": 4})
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        (self.ledger.objects / ref.removeprefix("sha256:")).write_bytes(b"bad")
        with patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")):
            current = evidence.recheck(self.ledger, run)
        self.assertEqual([row["verdict"] for row in current["now"]], ["unknown", "pass", "unknown"])

    def test_one_recheck_reads_a_reused_artifact_object_once(self):
        (self.root / "left.py").write_text(
            "def run(inputs, parameters):\n    return len(inputs['x']) == 3\n"
        )
        (self.root / "right-bytes.py").write_text(
            "def run(inputs, parameters):\n    return len(inputs['x']) > 0\n"
        )
        ref = self.ledger.put(b"raw")
        definition = self.definition()
        definition["inputs"]["a"]["schema"] = {
            "type": "object", "required": ["artifact"],
            "properties": {"artifact": {"type": "string", "pattern": "^sha256:"}},
        }
        definition["process"][1]["driver"]["source"] = "right-bytes.py"
        definition["process"][1]["inputs"] = {"x": {"input": "a"}}
        definition["claims"][1]["arguments"] = {"reading": {"input": "a"}}
        run = self.start("shared-artifact", definition=definition,
                         inputs={"a": {"artifact": ref}, "b": 4})

        with patch.object(self.ledger, "get", wraps=self.ledger.get) as read_object:
            current = evidence.recheck(self.ledger, run)

        artifact_reads = [call for call in read_object.call_args_list if call.args == (ref,)]
        self.assertEqual(len(artifact_reads), 1)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual([item["verdict"] for item in current["now"]], ["pass"] * 3)
        self.assertFalse(current["reexecuted"])

        withdrawn = evidence.recheck(self.ledger, run, withdrawn=[ref])
        self.assertEqual([item["verdict"] for item in withdrawn["now"]],
                         ["unknown", "unknown", "unknown"])
        self.assertFalse(withdrawn["integrity"]["ok"])

    def test_a_program_snapshot_can_also_be_a_material_before_its_origin_is_reached(self):
        original = self.start("snapshot-origin")
        snapshot = next(event["detail"]["record"] for event in self.ledger.events(original)
                        if event["kind"] == "program_pinned")
        definition = self.definition()
        definition["process"][0]["driver"]["parameters"]["revision_note"] = "new check"
        definition["claims"][0]["arguments"]["material"] = {"literal": {"artifact": snapshot}}
        run = self.start("snapshot-as-material", definition=definition)
        self.assertTrue(any(event["kind"] == "reused" for event in self.ledger.events(run)))

        with patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")):
            current = evidence.recheck(self.ledger, run)

        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["changes"], [])
        self.assertEqual([item["verdict"] for item in current["now"]], ["pass"] * 3)

    def test_business_artifact_fields_remain_values_during_native_recheck(self):
        business = {
            "artifact": "catalog label",
            "status": "ready",
            "items": [{"artifact": "another label", "status": "archived"}],
        }
        (self.root / "left.py").write_text(
            "def run(inputs, parameters):\n"
            "    return {'verdict': 'pass' if inputs['x'] == parameters['target'] else 'fail',\n"
            "            'artifact': 'report label', 'status': 'checked', 'details': inputs['x']}\n"
        )
        run = self.start(
            "business-artifact",
            definition=self.definition(target=business),
            inputs={"a": business, "b": 4},
        )
        before = self.ledger.findings(run)
        self.assertEqual([item["verdict"] for item in before], ["pass"] * 3)
        with patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")):
            current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["changes"], [])
        self.assertEqual(current["now"][0]["arguments"]["reading"], business)
        self.assertEqual([item["verdict"] for item in current["now"]], ["pass"] * 3)
        self.assertEqual(self.ledger.findings(run), before)

    def test_exact_artifact_markers_nested_in_business_values_still_verify_bytes(self):
        ref = self.ledger.put(b"fixed material")
        business = {"artifact": "catalog label", "status": "ready", "items": [{"artifact": ref}]}
        definition = self.definition()
        definition["claims"][0]["arguments"]["material"] = {"literal": business}
        run = self.start("nested-artifact-marker", definition=definition)
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["changes"], [])
        (self.ledger.objects / ref.removeprefix("sha256:")).write_bytes(b"changed material")
        current = evidence.recheck(self.ledger, run)
        self.assertFalse(current["integrity"]["ok"])
        self.assertEqual(
            [item["verdict"] for item in current["now"]], ["unknown", "pass", "unknown"]
        )
        self.assertIn("checksum", current["now"][0]["limits"][0]["reason"])

    def test_malformed_exact_artifact_markers_cannot_become_current_proof(self):
        for index, ref in enumerate(("catalog label", "sha256:bad", None, 7, [], {})):
            with self.subTest(ref=ref):
                definition = self.definition()
                definition["claims"][0]["arguments"]["material"] = {"literal": {"artifact": ref}}
                run = self.start(f"invalid-artifact-marker-{index}", definition=definition)
                before = self.ledger.findings(run)
                current = evidence.recheck(self.ledger, run)
                self.assertFalse(current["integrity"]["ok"])
                self.assertEqual(
                    [item["verdict"] for item in current["now"]], ["unknown", "pass", "unknown"]
                )
                self.assertIn("object reference", current["now"][0]["limits"][0]["reason"])
                self.assertEqual(self.ledger.findings(run), before)

    def test_recheck_resolves_nested_invocation_and_input_provenance(self):
        from noema.model import FORMAT

        nested = self.definition()
        parent = {
            "format": FORMAT,
            "id": "urn:test:outer",
            "version": "1",
            "title": "Outer",
            "scope": "Two nested checks",
            "inputs": nested["inputs"],
            "components": {nested["id"]: nested},
            "process": [
                {
                    "id": "invoke",
                    "op": "call",
                    "component": "#" + nested["id"],
                    "inputs": {"a": {"input": "a"}, "b": {"input": "b"}},
                }
            ],
        }
        run = self.start("nested", definition=parent)
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual([row["verdict"] for row in current["now"]], ["pass"] * 3)
        self.assertTrue(all(j["invocation"] == "root/invoke" for j in current["now"]))
        withdrawn = evidence.recheck(self.ledger, run, withdrawn=["urn:test:meter"])
        self.assertEqual(
            [row["verdict"] for row in withdrawn["now"]], ["unknown", "pass", "unknown"]
        )

    def test_nested_switch_repeat_and_parallel_frames_keep_component_ownership(self):
        from noema.model import FORMAT

        for operation in ("switch", "repeat", "parallel"):
            nested = self.definition()
            call = {
                "id": "invoke",
                "op": "call",
                "component": "#" + nested["id"],
                "inputs": {"a": {"input": "a"}, "b": {"input": "b"}},
            }
            control = {"id": "control", "op": operation}
            if operation == "switch":
                control.update(value={"literal": "go"}, cases={"go": [call]})
                paths = ["root/control/go/invoke"]
            elif operation == "repeat":
                control.update(max_iterations=2, items={"literal": [1, 2]}, body=[call])
                paths = ["root/control/0/invoke", "root/control/1/invoke"]
            else:
                control.update(branches={"one": [call], "two": [call]})
                paths = ["root/control/one/invoke", "root/control/two/invoke"]
            parent = {
                "format": FORMAT,
                "id": "urn:test:" + operation,
                "version": "1",
                "title": operation,
                "scope": "Nested invocation ownership",
                "inputs": nested["inputs"],
                "components": {nested["id"]: nested},
                "process": [control],
            }
            with self.subTest(operation=operation):
                run = self.start(operation, definition=parent)
                current = evidence.recheck(self.ledger, run)
                self.assertTrue(current["integrity"]["ok"], current["integrity"])
                self.assertEqual(len(current["now"]), len(paths) * 3)
                self.assertTrue(all(row["verdict"] == "pass" for row in current["now"]))
                self.assertEqual({row["invocation"] for row in current["now"]}, set(paths))

    def test_control_completion_rebuilds_selected_result_without_running_code(self):
        definition = self.definition()
        definition["process"] = [
            {
                "id": "choose",
                "op": "switch",
                "value": {"literal": "go"},
                "cases": {"go": [definition["process"][0]]},
                "results": {"go": {"step": "left"}},
            },
            {**definition["process"][1], "inputs": {"x": {"step": "choose"}}},
        ]
        definition["claims"] = [
            {"id": "selected", "checks": ["right"], "arguments": {"result": {"step": "choose"}}}
        ]
        run = self.start("switch-result", definition=definition)
        with patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")):
            current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["now"][0]["verdict"], "pass")
        frame = self.ledger.frames(run)["root/choose/go"]
        frame["steps"]["left"] = False
        self.ledger.save_frame(run, "root/choose/go", frame)
        current = evidence.recheck(self.ledger, run)
        self.assertEqual(current["now"][0]["verdict"], "unknown")
        self.assertFalse(current["integrity"]["ok"])

    def test_current_input_answer_preserves_its_question_source_and_condition(self):
        from noema import api

        first = api.advance(
            str(self.root), request="ask-a", definition=self.definition(), inputs={"b": 4}, detail=True
        )
        self.assertEqual(first["status"], "waiting", first)
        answer = {
            "question": first["questions"][0]["id"],
            "value": 3,
            "source": "urn:test:observation",
            "basis": "Read on the independent bench",
        }
        second = api.advance(
            str(self.root), request="answer-a", action="resume", run=first["run"], answers=[answer], detail=True
        )
        self.assertEqual(second["status"], "completed", second)
        current = evidence.recheck(self.ledger, first["run"])
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(
            [item["verdict"] for item in current["now"]], ["conditional", "pass", "conditional"]
        )
        current = evidence.recheck(self.ledger, first["run"], withdrawn=[answer["source"]])
        self.assertEqual(
            [item["verdict"] for item in current["now"]], ["unknown", "pass", "unknown"]
        )

    def test_repeated_and_parallel_return_values_are_rebuilt_from_child_materials(self):
        (self.root / "audit.py").write_text(
            "def run(inputs, parameters):\n    return bool(inputs['x'])\n"
        )
        for operation in ("repeat", "parallel"):
            definition = self.definition()
            child = definition["process"][0]
            control = {"id": "control", "op": operation}
            if operation == "repeat":
                control.update(
                    max_iterations=2,
                    items={"literal": [0, 1]},
                    body=[child],
                    result={"step": "left"},
                )
                child_path = "root/control/0"
            else:
                control.update(
                    branches={"one": [child], "two": [child]},
                    results={"one": {"step": "left"}, "two": {"step": "left"}},
                )
                child_path = "root/control/one"
            definition["process"] = [
                control,
                {
                    "id": "audit",
                    "op": "run",
                    "effect": "pure",
                    "inputs": {"x": {"step": "control"}},
                    "driver": {"kind": "python", "source": "audit.py"},
                },
            ]
            definition["claims"] = [
                {
                    "id": "returned",
                    "checks": ["audit"],
                    "arguments": {"result": {"step": "control"}},
                }
            ]
            with self.subTest(operation=operation):
                run = self.start(operation + "-returns", definition=definition)
                current = evidence.recheck(self.ledger, run)
                self.assertTrue(current["integrity"]["ok"], current["integrity"])
                self.assertEqual(current["now"][0]["verdict"], "pass")
                current = evidence.recheck(self.ledger, run, withdrawn=[child_path + "/left"])
                self.assertEqual(current["now"][0]["verdict"], "unknown")

    def test_recheck_treats_reserved_port_names_as_a_named_input_mapping(self):
        from noema import api
        from noema.model import FORMAT

        names = ["input", "step", "environment", "literal", "object", "array", "item", "output"]
        values = {name: index for index, name in enumerate(names)}
        (self.root / "named.py").write_text(
            "def run(inputs, parameters):\n    return inputs == parameters['expected']\n"
        )
        bindings = {name: {"input": name} for name in names}
        definition = {
            "format": FORMAT,
            "id": "urn:test:named-ports",
            "version": "1",
            "title": "Named ports",
            "scope": "Input names and selector keys have separate roles",
            "inputs": {name: {"concept": "urn:test:Integer"} for name in names},
            "process": [
                {
                    "id": "verify",
                    "op": "run",
                    "effect": "pure",
                    "inputs": bindings,
                    "driver": {
                        "kind": "python",
                        "source": "named.py",
                        "parameters": {"expected": values},
                    },
                }
            ],
            "claims": [
                {
                    "id": "names",
                    "checks": ["verify"],
                    "arguments": {"selected": {"object": bindings}},
                }
            ],
        }
        result = api.advance(
            str(self.root), request="named-ports", definition=definition, inputs=values, detail=True
        )
        self.assertEqual(result["status"], "completed", result)
        current = evidence.recheck(self.ledger, result["run"])
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["now"][0]["verdict"], "pass")
        self.assertEqual(current["now"][0]["arguments"]["selected"], values)
        self.assertEqual(current["changes"], [])

    def test_environment_selector_rechecks_the_producing_step(self):
        (self.root / "metadata.py").write_text(
            "def run(inputs, parameters):\n    return inputs['environment'] == 'python'\n"
        )
        definition = self.definition()
        definition["process"][1].update(
            inputs={"environment": {"environment": "left", "pointer": "/kind"}},
            driver={"kind": "python", "source": "metadata.py"},
        )
        definition["claims"] = [
            {"id": "metadata", "checks": ["right"], "arguments": {"reading": {"input": "a"}}}
        ]
        run = self.start("environment", definition=definition)
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["now"][0]["verdict"], "pass")
        event = self.ledger.frames(run)["root"]["events"]["left"]
        current = evidence.recheck(self.ledger, run, withdrawn=[event])
        self.assertEqual(current["now"][0]["verdict"], "unknown")
        self.assertIn("withdrawn", current["now"][0]["limits"][0]["reason"])

    def method_run(self, request, *, count=1, control=None, nested=False, conditions=()):
        from noema import api
        from noema.model import FORMAT, canonical

        source = self.root / request
        source.mkdir()
        (source / "left.py").write_bytes((self.root / "left.py").read_bytes())
        definitions, methods = [], []
        for index in range(count):
            definition = self.definition()
            definition.update(id=f"urn:test:selected:{request}:{index}")
            definition["inputs"].pop("b")
            definition["process"] = definition["process"][:1]
            definition["process"][0]["driver"]["parameters"]["method"] = index
            definition["claims"] = definition["claims"][:1]
            definition["outputs"] = {
                "result": {
                    "concept": "urn:test:verified",
                    "schema": {"type": "boolean"},
                    "binding": {"step": "left"},
                }
            }
            if nested:
                leaf_path = source / f"leaf-{index}.json"
                leaf_path.write_bytes(canonical(definition))
                definition = {
                    **definition,
                    "id": definition["id"] + ":wrapper",
                    "claims": [],
                    "dependencies": {"leaf": leaf_path.name},
                    "process": [
                        {
                            "id": "inner",
                            "op": "call",
                            "component": "leaf",
                            "effect": "pure",
                            "inputs": {"a": {"input": "a"}},
                        }
                    ],
                    "outputs": {
                        "result": {
                            "concept": "urn:test:verified",
                            "schema": {"type": "boolean"},
                            "binding": {"step": "inner", "pointer": "/result"},
                        }
                    },
                }
            path = source / f"method-{index}.json"
            path.write_bytes(canonical(definition))
            definitions.append(definition)
            methods.append(path)
        calls = [
            {
                "id": f"method{index}",
                "op": "call",
                "effect": "pure",
                "inputs": {"a": {"input": "a"}},
                "slot": {
                    "contract": {
                        **{
                            direction: deepcopy(definition[direction])
                            for direction in ("inputs", "outputs", "claims")
                        },
                        "effect": "pure",
                    }
                },
            }
            for index, definition in enumerate(definitions)
        ]
        result = {"step": calls[-1]["id"], "pointer": "/result"}
        body, returned = calls, result
        if control == "switch":
            body = [
                {
                    "id": "control",
                    "op": "switch",
                    "value": {"literal": "go"},
                    "cases": {"go": calls},
                    "result": result,
                }
            ]
            returned = {"step": "control"}
        elif control == "repeat":
            body = [
                {
                    "id": "control",
                    "op": "repeat",
                    "max_iterations": 2,
                    "items": {"literal": [0, 1]},
                    "body": calls,
                    "result": result,
                }
            ]
            returned = {"step": "control", "pointer": "/0"}
        elif control == "parallel":
            body = [
                {
                    "id": "control",
                    "op": "parallel",
                    "branches": {"go": calls},
                    "results": {"go": result},
                }
            ]
            returned = {"step": "control", "pointer": "/go"}
        owner = {
            "format": FORMAT,
            "id": "urn:test:method-owner:" + request,
            "version": "1",
            "title": "Dynamic method",
            "scope": "An explicitly answered method position",
            "inputs": {"a": {"concept": "urn:test:reading"}},
            "outputs": {"result": {"concept": "urn:test:verified", "binding": returned}},
            "process": [
                *body,
                {
                    "id": "verify",
                    "op": "run",
                    "effect": "pure",
                    "inputs": {"x": returned},
                    "driver": {"kind": "python", "source": "right.py"},
                },
            ],
            "claims": [
                {"id": "selected-result", "checks": ["verify"], "arguments": {"selected": returned}}
            ],
        }
        current = api.advance(str(self.root), request=request, definition=owner, inputs={"a": 3}, detail=True)
        for index, path in enumerate(methods):
            self.assertEqual(current["status"], "waiting", current)
            question = self.ledger.questions(current["run"])[0]
            current = api.advance(
                str(self.root),
                detail=True,
                request=f"{request}-answer-{index}",
                action="resume",
                run=current["run"],
                answers=[
                    {
                        "question": question["id"],
                        "value": str(path),
                        "source": f"urn:test:author:{index}",
                        "basis": "An explicitly selected typed method",
                        "conditions": list(conditions),
                    }
                ],
            )
        self.assertEqual(current["status"], "completed", current)
        self.assertTrue(current["outputs"]["result"], current)
        return current["run"], source

    def edit_event(self, event, detail):
        with self.ledger.connection() as db:
            db.execute(
                "UPDATE events SET detail = ? WHERE id = ?", (json.dumps(detail), event["id"])
            )

    def test_method_selection_rechecks_fixed_closure_after_author_files_are_deleted(self):
        import shutil

        run, source = self.method_run("selected-closure", nested=True)
        before = self.ledger.findings(run)
        events = self.ledger.events(run)
        snapshots = [
            json.loads(self.ledger.get(event["detail"]["record"]))
            for event in events
            if event["kind"] in {"program_pinned", "method_selected"}
        ]
        self.assertNotEqual(snapshots[0]["fingerprint"], snapshots[-1]["fingerprint"])
        self.assertEqual(self.ledger.run(run)["fingerprint"], snapshots[0]["fingerprint"])
        self.assertEqual(len(snapshots[-1]["components"]), 3)
        shutil.rmtree(source)
        with (
            patch("noema.drivers.execute", side_effect=AssertionError("Reexecuted")),
            patch("noema.components.resolve", side_effect=AssertionError("Mutable lookup")),
        ):
            current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertEqual(current["changes"], [])
        self.assertEqual([item["verdict"] for item in current["now"]], ["pass", "pass"])
        self.assertEqual(self.ledger.findings(run), before)

    def test_two_method_selections_extend_the_snapshot_in_event_order(self):
        run, _ = self.method_run("two-selections", count=2)
        selections = [e for e in self.ledger.events(run) if e["kind"] == "method_selected"]
        self.assertEqual(len(selections), 2)
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        self.assertTrue(all(item["verdict"] == "pass" for item in current["now"]))
        with self.ledger.connection() as db:
            db.execute(
                "UPDATE events SET sequence = -sequence WHERE id IN (?, ?)",
                (selections[0]["id"], selections[1]["id"]),
            )
            db.execute(
                "UPDATE events SET sequence = ? WHERE id = ?",
                (selections[1]["sequence"], selections[0]["id"]),
            )
            db.execute(
                "UPDATE events SET sequence = ? WHERE id = ?",
                (selections[0]["sequence"], selections[1]["id"]),
            )
        current = evidence.recheck(self.ledger, run)
        self.assertFalse(current["integrity"]["ok"])
        self.assertTrue(all(item["verdict"] == "unknown" for item in current["now"]))

    def test_methods_inside_control_frames_recheck_against_the_lexical_owner(self):
        for control in ("switch", "repeat", "parallel"):
            with self.subTest(control=control):
                run, _ = self.method_run("method-in-" + control, control=control)
                current = evidence.recheck(self.ledger, run)
                self.assertTrue(current["integrity"]["ok"], current["integrity"])
                self.assertTrue(all(item["verdict"] == "pass" for item in current["now"]))

    def test_method_selection_requires_the_persisted_answer_and_exact_final_snapshot(self):
        run, _ = self.method_run("selection-tamper")
        event = next(e for e in self.ledger.events(run) if e["kind"] == "method_selected")
        for field, value in (
            ("answer", {**event["detail"]["answer"], "value": "invented.json"}),
            ("component", self.ledger.frames(run)["root"]["component"]),
            ("record", self.ledger.put(b"{}")),
            ("fingerprint", digest("invented")),
        ):
            with self.subTest(field=field):
                self.edit_event(event, {**event["detail"], field: value})
                current = evidence.recheck(self.ledger, run)
                self.assertFalse(current["integrity"]["ok"])
                self.assertTrue(all(item["verdict"] == "unknown" for item in current["now"]))
                self.edit_event(event, event["detail"])
        snapshot = self.ledger.frames(run)["$program"]
        changed = deepcopy(snapshot)
        changed["unresolved"].append({"step": "invented"})
        self.ledger.save_frame(run, "$program", changed)
        current = evidence.recheck(self.ledger, run)
        self.assertFalse(current["integrity"]["ok"])
        self.assertIn("program_snapshot_mismatch", current["integrity"]["issues"][0]["reason"])
        self.ledger.save_frame(run, "$program", snapshot)
        with self.ledger.connection() as db:
            db.execute("DELETE FROM events WHERE id = ?", (event["id"],))
        current = evidence.recheck(self.ledger, run)
        self.assertFalse(current["integrity"]["ok"])

    def test_selection_snapshot_cannot_add_unrelated_components_or_modify_its_root(self):
        from noema.model import canonical

        run, _ = self.method_run("closure-tamper")
        event = next(e for e in self.ledger.events(run) if e["kind"] == "method_selected")
        snapshot = json.loads(self.ledger.get(event["detail"]["record"]))
        for kind in ("extra-component", "changed-root"):
            changed = deepcopy(snapshot)
            owner = changed["components"][changed["root"]]
            if kind == "extra-component":
                extra = deepcopy(owner)
                extra["id"] = extra["definition"]["id"] = "urn:test:unrelated"
                extra["revision"] = digest(
                    {"definition": extra["definition"], "assets": extra["assets"]}
                )
                changed["components"][extra["id"] + "@" + extra["revision"]] = extra
            else:
                owner["definition"]["scope"] = "Changed after initial pinning"
                owner["revision"] = digest(
                    {"definition": owner["definition"], "assets": owner["assets"]}
                )
                changed["components"].pop(changed["root"])
                changed["root"] = owner["id"] + "@" + owner["revision"]
                changed["components"][changed["root"]] = owner
            changed["fingerprint"] = digest(
                {
                    "components": sorted(changed["components"]),
                    "bindings": changed["bindings"],
                    "mappings": changed["mappings"],
                    "compiler": 1,
                }
            )
            with self.subTest(kind=kind):
                self.edit_event(
                    event,
                    {
                        **event["detail"],
                        "record": self.ledger.put(canonical(changed)),
                        "fingerprint": changed["fingerprint"],
                    },
                )
                current = evidence.recheck(self.ledger, run)
                self.assertFalse(current["integrity"]["ok"])
                self.assertTrue(all(item["verdict"] == "unknown" for item in current["now"]))
                self.edit_event(event, event["detail"])

    def test_withdrawing_one_method_answer_does_not_invalidate_other_selected_methods(self):
        run, _ = self.method_run("selection-withdrawal", count=2)
        current = evidence.recheck(self.ledger, run, withdrawn=["urn:test:author:0"])
        by_invocation = {item["invocation"]: item for item in current["now"]}
        self.assertEqual(by_invocation["root/method0"]["verdict"], "unknown")
        self.assertEqual(by_invocation["root/method1"]["verdict"], "pass")
        self.assertEqual(by_invocation["root"]["verdict"], "pass")

    def test_one_selected_method_retains_its_answer_source_across_repeat_occurrences(self):
        run, _ = self.method_run("repeated-selection", control="repeat")
        events = [e for e in self.ledger.events(run) if e["kind"] == "method_selected"]
        self.assertEqual(len(events), 1)
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])
        current = evidence.recheck(self.ledger, run, withdrawn=["urn:test:author:0"])
        self.assertTrue(all(item["verdict"] == "unknown" for item in current["now"]))

    def test_each_repetition_retains_the_selected_method_conditions(self):
        run, _ = self.method_run("limited-method", control="repeat", conditions=["lab use only"])
        findings = self.ledger.findings(run)
        self.assertEqual(len(findings), 3)
        for finding in findings:
            self.assertEqual(finding["verdict"], "conditional", finding["invocation"])
            self.assertIn("lab use only", [item["condition"] for item in finding["conditions"]])
        current = evidence.recheck(self.ledger, run)
        self.assertTrue(current["integrity"]["ok"], current["integrity"])


if __name__ == "__main__":
    unittest.main()
