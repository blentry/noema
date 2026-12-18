"""Application operations expose recorded work through real current-format paths."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

from noema import api, components, interface, reports
from noema.ledger import Ledger
from noema.model import ContractError, FORMAT, canonical, digest


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.target = self.root / "target"
        self.source.mkdir()
        self.target.mkdir()
        (self.source / "compute.py").write_text(
            "def run(inputs, parameters):\n    return inputs['n'] * 2\n")
        (self.source / "check.py").write_text(
            "def run(inputs, parameters):\n    return inputs['value'] <= parameters['maximum']\n")
        self.definition = {"format": FORMAT, "id": "urn:test:application", "version": "1",
            "title": "Application", "scope": "Bounded integer doubling",
            "inputs": {"n": {"concept": "urn:test:Integer", "schema": {"type": "integer"}}},
            "outputs": {"result": {"concept": "urn:test:Double", "schema": {"type": "integer"},
                                   "binding": {"step": "compute"}}},
            "process": [
                {"id": "compute", "op": "run", "effect": "pure",
                 "driver": {"kind": "python", "source": "compute.py"},
                 "inputs": {"n": {"input": "n"}}},
                {"id": "check", "op": "run", "effect": "pure",
                 "driver": {"kind": "python", "source": "check.py", "parameters": {"maximum": 10}},
                 "inputs": {"value": {"step": "compute"}}}],
            "claims": [{"id": "bounded", "relation": "urn:test:bounded", "scope": "urn:test:integers",
                        "arguments": {"n": {"input": "n"}}, "checks": ["check"]}]}

    def start(self, request="start", **changes):
        return api.advance(str(self.source), detail=True, request=request, definition=self.definition,
                           inputs={"n": 3}, **changes)

    def test_reports_are_canonical_persistent_and_retries_do_not_reorder_recent(self):
        first = self.start()
        raw = (self.source / first["record"]).read_bytes()
        self.assertEqual(raw, canonical(json.loads(raw)))
        self.assertTrue((self.source / first["report"]).is_file())
        second = api.advance(str(self.source), detail=True, request="revised", action="revise", run=first["run"],
                             change={"n": 5})
        before = reports.recent(self.source)
        self.assertEqual(before[0]["run"], second["run"])
        self.assertEqual(self.start(), first)
        self.assertEqual(reports.recent(self.source), before)
        self.assertEqual((self.source / first["record"]).read_bytes(), raw)
        self.assertEqual(api.open_project(str(self.source))["recent"], before)

    def test_report_for_a_limit_pause_and_resume_keeps_pending_and_latest_request(self):
        paused = self.start(limits={"steps": 1})
        self.assertEqual(paused["status"], "limit")
        self.assertTrue(reports.recent(self.source)[0]["pending"])
        finished = api.advance(str(self.source), detail=True, request="resume", action="resume", run=paused["run"],
                               limits={"steps": 10})
        self.assertEqual(finished["status"], "completed", finished)
        self.assertEqual(reports.recent(self.source)[0]["request"], "resume")
        self.assertFalse(reports.recent(self.source)[0]["pending"])
        self.assertEqual(self.start(limits={"steps": 1}), paused)
        self.assertEqual(reports.recent(self.source)[0]["request"], "resume")

    def test_enabled_projects_index_existing_and_incremental_runs_and_disable_only_derived_rows(self):
        first = self.start()
        self.assertEqual(api.discover(str(self.target))["leads"], [])
        api.open_project(str(self.source), enabled=True)
        leads = api.discover(str(self.target), concept="urn:test:Double")["leads"]
        self.assertEqual([item["run"] for item in leads], [first["run"]])
        second = self.start(request="second")
        leads = api.discover(str(self.target), relation="urn:test:bounded")["leads"]
        self.assertEqual({item["run"] for item in leads}, {first["run"], second["run"]})
        api.open_project(str(self.source), enabled=False)
        self.assertEqual(api.discover(str(self.target))["leads"], [])
        self.assertTrue((self.source / first["record"]).is_file())
        self.assertTrue(Ledger(self.source).run(first["run"]))

    def test_discovery_does_not_select_materials_or_import_source_runs(self):
        api.open_project(str(self.source), enabled=True)
        self.start()
        leads = api.discover(str(self.target))["leads"]
        self.assertTrue(leads)
        self.assertNotIn("outputs", leads[0])
        ledger = Ledger(self.target)
        with ledger.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM runs").fetchone()["n"], 0)
        self.assertFalse((ledger.root / "selections").exists())

    def test_explicit_method_selection_recomputes_in_new_project_after_source_deletion(self):
        api.open_project(str(self.source), enabled=True)
        self.start()
        lead = api.discover(str(self.target))["leads"][0]
        selected = api.operate(str(self.target), operation="select_lead", arguments={
            "id": lead["id"], "purpose": "method", "reason": "Recompute with a new local input"})
        self.assertEqual(selected["transferred_runs"], 0)
        self.assertFalse(selected["active_evidence"])
        target_ledger = Ledger(self.target)
        with target_ledger.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM runs").fetchone()["n"], 0)
        shutil.rmtree(self.source)
        result = api.advance(str(self.target), detail=True, request="new-computation", component=selected["component"],
                             inputs={"n": 4})
        self.assertEqual(result["outputs"], {"result": 8}, result)
        self.assertEqual(len(result["work"]), 2)
        self.assertEqual(result["reused"], [])

    def test_explicit_reference_and_evidence_selections_remain_inactive(self):
        api.open_project(str(self.source), enabled=True)
        first = self.start()
        lead = api.discover(str(self.target))["leads"][0]
        detail = api.operate(str(self.target), operation="inspect_lead", arguments={"id": lead["id"]})
        self.assertEqual(detail["record"]["summary"]["run"], first["run"])
        for purpose in ("reference", "evidence"):
            selected = api.operate(str(self.target), operation="select_lead", arguments={
                "id": lead["id"], "purpose": purpose, "reason": "Keep the scoped original source"})
            self.assertFalse(selected["active_evidence"])
            self.assertFalse(selected["applicable_as_new_evidence"])
            self.assertTrue(selected["run_records"])
            reference = next(iter(selected["materials"]))
            value = api.operate(str(self.target), operation="material", arguments={"ref": reference})
            self.assertEqual(value["ref"], reference)
            self.assertTrue(value["base64"])
        self.assertEqual(api.discover(str(self.target))["components"], [])
        with Ledger(self.target).connection() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM findings").fetchone()["n"], 0)

    def test_export_import_and_extraction_operations_use_real_ledger_records(self):
        first = self.start()
        exported = api.operate(str(self.source), operation="export_bundle", arguments={
            "runs": [first["run"]], "destination": str(self.root / "bundle")})
        self.assertEqual(exported["selected_runs"], [first["run"]])
        imported = api.operate(str(self.target), operation="import_bundle", arguments={
            "bundle": str(self.root / "bundle")})
        self.assertEqual(imported["run_records"][0]["record"]["run"]["id"], first["run"])
        self.assertFalse(imported["active_evidence"])
        extracted = api.operate(str(self.source), operation="extract", arguments={
            "run": first["run"], "open_inputs": ["n"], "destination": str(self.root / "extracted")})
        self.assertEqual(extracted["source_run"], first["run"])
        self.assertEqual(components.load(self.root / "extracted").revision, extracted["revision"])

    def test_current_inspection_rechecks_actual_materials_and_preserves_original_judgment(self):
        first = self.start()
        checked = api.inspect(str(self.source), run=first["run"], current=True)
        self.assertFalse(checked["current"]["reexecuted"])
        self.assertEqual(checked["current"]["now"][0]["verdict"], "pass", checked["current"])
        ledger = Ledger(self.source)
        snapshot = ledger.frames(first["run"])["$program"]
        directory = snapshot["components"][snapshot["root"]]["directory"]
        (Path(directory) / "check.py").write_text("changed")
        checked = api.inspect(str(self.source), run=first["run"], current=True)
        self.assertFalse(checked["current"]["integrity"]["ok"])
        self.assertEqual(checked["current"]["now"][0]["verdict"], "unknown")
        self.assertEqual(checked["judgments"][0]["verdict"], "pass")

    def test_runtime_profile_is_flat_and_matches_the_execution_driver(self):
        configured = api.operate(str(self.source), operation="configure_runtime", arguments={
            "profile": "analysis", "python": sys.executable})
        self.assertIn("analysis", configured)
        self.assertNotIn("runtimes", configured)
        self.assertEqual(configured["analysis"]["digest"], digest(Path(sys.executable).read_bytes()))
        definition = deepcopy(self.definition)
        for step in definition["process"]:
            step["driver"]["runtime"] = "profile:analysis"
        result = api.advance(str(self.source), detail=True, request="configured", definition=definition, inputs={"n": 3})
        self.assertEqual(result["status"], "completed", result)

    def test_api_rejects_invalid_types_limits_and_answers_before_starting_work(self):
        for arguments in ({"limits": {"steps": 0}}, {"limits": {"unknown": 1}},
                          {"simulation": "false"}, {"sources": {"n": {"conditions": "premise"}}}):
            with self.subTest(arguments=arguments), self.assertRaises(ContractError):
                self.start(**arguments)
        self.assertFalse((self.source / ".noema" / "ledger.sqlite3").exists())
        with self.assertRaises(ContractError):
            api.open_project(str(self.source), enabled="yes")
        with self.assertRaises(ContractError):
            api.operate(str(self.source), operation="material", arguments={"ref": "x", "unknown": True})

    def test_operation_contracts_and_inspection_paging_are_current(self):
        for name in ("select_lead", "inspect_lead", "recheck", "extract", "export_bundle"):
            self.assertEqual(api.inspect(str(self.source), operation=name), interface.describe(name))
        first = self.start()
        page = api.inspect(str(self.source), run=first["run"], pointer="/events", limit=1)
        self.assertEqual(len(page["items"]), 1)
        self.assertEqual(page["next_offset"], 1)
        with self.assertRaises(ContractError):
            api.inspect(str(self.source), run=first["run"], offset=1)

    def method_question(self):
        path = self.source / "component.json"
        path.write_bytes(canonical(self.definition))
        selected = components.load(path)
        owner = {"format": FORMAT, "id": "urn:test:method-owner", "version": "1",
            "title": "Selected method", "scope": "An explicit integer method",
            "inputs": deepcopy(self.definition["inputs"]),
            "outputs": {"result": {"concept": "urn:test:Double", "schema": {"type": "integer"},
                "binding": {"step": "method", "pointer": "/result"}}},
            "process": [{"id": "method", "op": "call", "effect": "pure",
                "inputs": {"n": {"input": "n"}}, "slot": {"contract": {
                    "inputs": deepcopy(selected.inputs), "outputs": deepcopy(selected.outputs),
                    "claims": deepcopy(selected.definition["claims"]), "effect": "pure"}}}],
            "claims": []}
        waiting = api.advance(str(self.target), detail=True, request="ask-method", definition=owner, inputs={"n": 3})
        self.assertEqual(waiting["status"], "waiting", waiting)
        return waiting, str(path)

    def test_dynamic_method_question_pins_selected_code_and_survives_source_deletion(self):
        waiting, path = self.method_question()
        question = waiting["questions"][0]
        finished = api.advance(str(self.target), detail=True, request="select-method", action="resume", run=waiting["run"],
            answers=[{"question": question["id"], "value": path, "source": "urn:test:author",
                      "basis": "The explicit matching method", "conditions": []}])
        self.assertEqual(finished["status"], "completed", finished)
        self.assertEqual(finished["outputs"], {"result": 6})
        snapshot = Ledger(self.target).frames(finished["run"])["$program"]
        self.assertTrue(any(":$method:method" in edge for edge in snapshot["bindings"]))
        shutil.rmtree(self.source)
        changed = api.advance(str(self.target), detail=True, request="changed-n", action="revise", run=finished["run"],
                              change={"n": 4})
        self.assertEqual(changed["status"], "completed", changed)
        self.assertEqual(changed["outputs"], {"result": 8})
        self.assertEqual(len(changed["work"]), 2)
        self.assertEqual(changed["reused"], [])
        again = api.advance(str(self.target), detail=True, request="same-n", action="revise", run=changed["run"])
        self.assertEqual(again["outputs"], {"result": 8})
        self.assertEqual(len(again["reused"]), 2, again)
        self.assertEqual({row["step"] for row in again["reused"]},
                         {"root/method/compute", "root/method/check"})
        self.assertEqual(again["work"], [])
        for result in (finished, changed, again):
            with self.subTest(run=result["run"]):
                checked = api.inspect(str(self.target), run=result["run"], current=True)
                current = checked["current"]
                self.assertTrue(current["integrity"]["ok"], current["integrity"])
                self.assertTrue(current["material_integrity"])
                self.assertFalse(current["reexecuted"])
                self.assertEqual(current["then"], checked["judgments"])
                self.assertEqual(current["now"], checked["judgments"])
                self.assertEqual(current["changes"], [])
                self.assertEqual(
                    [(row["id"], row["invocation"], row["verdict"]) for row in current["now"]],
                    [("bounded", "root/method", "pass")])
                self.assertEqual(Ledger(self.target).findings(result["run"]), checked["judgments"])

    def test_relative_calls_survive_publication_append_and_run_transfer(self):
        (self.source / "child.json").write_bytes(canonical(self.definition))
        parent = {**self.definition, "id": "urn:test:caller", "claims": [],
            "dependencies": {"double": "child.json"},
            "process": [{"id": "compute", "op": "call", "effect": "pure", "component": "double",
                         "inputs": {"n": {"input": "n"}}}],
            "outputs": {"result": {**self.definition["outputs"]["result"],
                                   "binding": {"step": "compute", "pointer": "/result"}}}}
        document = self.source / "component.json"
        document.write_bytes(canonical(parent))
        library = self.root / "published"
        components.publish(document, library)
        first = api.advance(str(self.target), detail=True, request="nested", component=str(document), inputs={"n": 3})
        self.assertEqual(first["outputs"], {"result": 6})
        shutil.rmtree(self.source)
        published = api.advance(str(self.target), detail=True, request="published", component=parent["id"],
                                libraries=[str(library)], inputs={"n": 4})
        self.assertEqual(published["revision"], first["revision"])
        self.assertEqual(published["outputs"], {"result": 8})
        shutil.rmtree(library)
        appended = api.advance(str(self.target), detail=True, request="more", action="revise", base=first["run"],
            change={"append": {"outputs": {"original": {**parent["inputs"]["n"],
                                                     "binding": {"input": "n"}}}}})
        self.assertEqual(appended["outputs"], {"original": 3, "result": 6})
        self.assertEqual(appended["work"], [])
        bundle = self.root / "bundle"
        api.operate(str(self.target), operation="export_bundle", arguments={
            "runs": [first["run"]], "destination": str(bundle)})
        receiver = self.root / "receiver"
        receiver.mkdir()
        imported = api.operate(str(receiver), operation="import_bundle", arguments={"bundle": str(bundle)})
        replay = api.advance(str(receiver), detail=True, request="replay", component=parent["id"],
                             libraries=[imported["library"]], inputs={"n": 5})
        self.assertEqual(replay["outputs"], {"result": 10})
        self.assertEqual(replay["reused"], [])

    def test_method_choice_conditions_reach_nested_claims_and_current_recheck(self):
        waiting, path = self.method_question()
        question = waiting["questions"][0]
        conditions = ["This implementation choice applies only to the measured integer range."]
        finished = api.advance(str(self.target), detail=True, request="select-conditional-method", action="resume",
            run=waiting["run"], answers=[{"question": question["id"], "value": path,
                "source": "urn:test:author", "basis": "Selected after reviewing the declared range",
                "conditions": conditions}])
        self.assertEqual(finished["status"], "completed", finished)
        self.assertEqual(finished["judgments"][0]["verdict"], "conditional", finished)
        self.assertIn(conditions[0], finished["conditions"])
        current = api.inspect(str(self.target), run=finished["run"], current=True)["current"]
        self.assertTrue(current["integrity"]["ok"], current)
        self.assertEqual(current["now"], finished["judgments"])
        for index in range(2):
            finished = api.advance(str(self.target), detail=True, request=f"conditional-change-{index}",
                action="revise", run=finished["run"], change={"n": 4})
            self.assertEqual(finished["status"], "completed", finished)
            self.assertEqual(finished["acceptance"]["status"], "conditional")
            self.assertIn(conditions[0],
                          [item["condition"] for item in finished["judgments"][0]["conditions"]])
            current = api.inspect(str(self.target), run=finished["run"], current=True)["current"]
            self.assertTrue(current["integrity"]["ok"], current["integrity"])
            withdrawn = api.operate(str(self.target), operation="recheck", arguments={
                "run": finished["run"], "withdrawn": ["urn:test:author"]})
            self.assertEqual(withdrawn["now"][0]["verdict"], "unknown")
        extracted = api.operate(str(self.target), operation="extract", arguments={
            "run": finished["run"], "open_inputs": ["n"], "destination": str(self.root / "method")})
        self.assertEqual(extracted["definition"]["process"][0]["conditions"], conditions)
        reopened = api.operate(str(self.target), operation="extract", arguments={
            "run": finished["run"], "open_inputs": ["n"], "open_methods": ["method"],
            "destination": str(self.root / "open-method")})
        bundle = self.root / "bundle"
        api.operate(str(self.target), operation="export_bundle", arguments={
            "destination": str(bundle), "runs": [finished["run"]]})
        receiver = self.root / "receiver"
        receiver.mkdir()
        imported = api.operate(str(receiver), operation="import_bundle", arguments={"bundle": str(bundle)})
        api.open_project(str(receiver), libraries=[imported["library"]])
        shutil.rmtree(self.source)
        shutil.rmtree(self.target)
        actual = api.advance(str(receiver), detail=True, request="new-experiment", component=extracted["directory"],
                             inputs={"n": 4})
        self.assertEqual(actual["outputs"], {"result": 8}, actual)
        self.assertEqual(actual["acceptance"]["status"], "conditional")
        checked = api.inspect(str(receiver), run=actual["run"], current=True)["current"]
        self.assertTrue(checked["integrity"]["ok"], checked["integrity"])
        opened = api.advance(str(receiver), detail=True, request="another-method", component=reopened["directory"],
                             inputs={"n": 4})
        self.assertEqual(opened["status"], "waiting", opened)

    def test_invalid_method_answer_is_rejected_before_the_pending_question_is_immutably_answered(self):
        waiting, path = self.method_question()
        question = waiting["questions"][0]
        wrong = deepcopy(self.definition)
        wrong["id"] = "urn:test:wrong-method"
        wrong["outputs"]["result"]["semantics"] = {"unitCode": "m"}
        wrong_path = self.source / "wrong.json"
        wrong_path.write_bytes(canonical(wrong))
        answer = {"question": question["id"], "value": str(wrong_path), "source": "urn:test:author",
                  "basis": "Explicit test selection", "conditions": []}
        with self.assertRaises(ContractError):
            api.advance(str(self.target), detail=True, request="reject-method", action="resume", run=waiting["run"],
                        answers=[answer])
        ledger = Ledger(self.target)
        self.assertEqual(ledger.questions(waiting["run"])[0]["status"], "pending")
        self.assertEqual(len(ledger.frames(waiting["run"])["$program"]["components"]), 1)
        answer["value"] = path
        finished = api.advance(str(self.target), detail=True, request="valid-method", action="resume", run=waiting["run"],
                               answers=[answer])
        self.assertEqual(finished["status"], "completed", finished)
        self.assertEqual(finished["outputs"], {"result": 6})


if __name__ == "__main__":
    unittest.main()
