"""Partial inputs and previews follow the explicitly selected process."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import api
from noema.model import ContractError, FORMAT


NUMBER = {"concept": "urn:test:Number", "schema": {"type": "integer"}}


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def selection(self):
        return {
            "format": FORMAT, "id": "urn:test:selected-input", "version": "1",
            "title": "Choose one supplied number", "scope": "An explicit named branch",
            "inputs": {
                "which": {"concept": "urn:test:Choice", "schema": {"enum": ["left", "right"]}},
                "left": deepcopy(NUMBER), "right": deepcopy(NUMBER),
            },
            "process": [{"id": "choose", "op": "switch", "value": {"input": "which"},
                         "cases": {"left": [], "right": []},
                         "results": {"left": {"input": "left"}, "right": {"input": "right"}}}],
            "outputs": {"number": {**deepcopy(NUMBER), "binding": {"step": "choose"}}},
            "claims": [],
        }

    def test_an_unselected_branch_does_not_request_its_input(self):
        result = api.advance(str(self.root), detail=True, request="left", definition=self.selection(),
                             inputs={"which": "left", "left": 4})
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"number": 4})
        record = api.inspect(str(self.root), run=result["run"])
        self.assertEqual(record["questions"], [])

    def test_preview_reports_only_the_first_missing_branch_choice(self):
        preview = api.advance(str(self.root), request="preview-choice", definition=self.selection(),
                              mode="preview")
        self.assertFalse(preview["executed"])
        self.assertEqual([item["name"] for item in preview["unresolved"]], ["which"])
        self.assertEqual(preview["deferred"][0]["kind"], "branch")
        self.assertEqual(api.open_project(str(self.root))["recent"], [])

    def test_preview_checks_a_known_selected_child_value(self):
        child = {"format": FORMAT, "id": "urn:test:child", "version": "1",
                 "title": "Number identity", "scope": "A required integer",
                 "inputs": {"x": deepcopy(NUMBER)}, "process": [], "claims": [],
                 "outputs": {"y": {**deepcopy(NUMBER), "binding": {"input": "x"}}}}
        root = {"format": FORMAT, "id": "urn:test:parent", "version": "1",
                "title": "Optional number", "scope": "Select the child explicitly",
                "inputs": {"x": {**deepcopy(NUMBER), "schema": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                                  "default": None}},
                "components": {child["id"]: child}, "claims": [],
                "process": [{"id": "child", "op": "call", "effect": "pure",
                             "component": "#" + child["id"], "inputs": {"x": {"input": "x"}}}],
                "outputs": {"y": {**deepcopy(NUMBER), "binding": {"step": "child", "pointer": "/y"}}}}
        with self.assertRaises(ContractError):
            api.advance(str(self.root), request="invalid-preview", definition=root, mode="preview")

    def test_preview_defers_computation_without_running_the_program(self):
        (self.root / "calculate.py").write_text("raise RuntimeError('must never run in preview')\n")
        root = self.selection()
        root["inputs"] = {}
        root["process"].insert(0, {"id": "calculate", "op": "run", "effect": "external",
                                  "driver": {"kind": "python", "source": "calculate.py"}})
        root["process"][1]["value"] = {"step": "calculate"}
        root["process"][1]["results"] = {"left": {"literal": 1}, "right": {"literal": 2}}
        preview = api.advance(str(self.root), request="defer-preview", definition=root, mode="preview")
        self.assertEqual(preview["unresolved"], [])
        self.assertEqual({item["kind"] for item in preview["deferred"]}, {"action", "branch"})
        self.assertFalse(preview["executed"])
        self.assertEqual(api.open_project(str(self.root))["recent"], [])

    def test_selected_input_answers_survive_revision_without_tainting_another_branch(self):
        first = api.advance(str(self.root), detail=True, request="ask-left", definition=self.selection(),
                            inputs={"which": "left"})
        self.assertEqual(first["status"], "waiting", first)
        self.assertEqual(first["questions"][0]["key"], "root/input/left")
        answered = api.advance(str(self.root), detail=True, request="answer-left", action="resume",
            run=first["run"], answers=[{"question": first["questions"][0]["id"], "value": 4,
                "source": "urn:test:left-observation", "basis": "A supplied observation",
                "conditions": ["Left observation only"]}])
        self.assertEqual(answered["outputs"], {"number": 4}, answered)
        self.assertIn("Left observation only", answered["conditions"])
        repeated = api.advance(str(self.root), detail=True, request="same-left", action="revise",
                               run=answered["run"])
        self.assertEqual(repeated["status"], "completed", repeated)
        self.assertEqual(api.inspect(str(self.root), run=repeated["run"])["questions"], [])
        right = api.advance(str(self.root), detail=True, request="choose-right", action="revise",
            run=answered["run"], change={"which": "right", "right": 8})
        self.assertEqual(right["outputs"], {"number": 8}, right)
        self.assertNotIn("Left observation only", right["conditions"])

    def test_preview_and_runtime_request_the_same_selected_input(self):
        provided = {"which": "right"}
        preview = api.advance(str(self.root), request="preview-right", definition=self.selection(),
                              inputs=provided, mode="preview")
        actual = api.advance(str(self.root), detail=True, request="run-right", definition=self.selection(),
                             inputs=provided)
        self.assertEqual([question["name"] for question in preview["unresolved"]], ["right"])
        self.assertEqual(preview["unresolved"][0]["step"], actual["questions"][0]["key"])
        self.assertEqual(preview["unresolved"][0]["contract"], actual["questions"][0]["detail"]["contract"])

    def test_unused_default_provenance_does_not_limit_a_selected_output(self):
        declaration = self.selection()
        declaration["inputs"]["right"].update(default=2,
            default_source={"source": {"id": "urn:test:right"}, "conditions": ["Right only"]})
        result = api.advance(str(self.root), detail=True, request="no-right-condition", definition=declaration,
                             inputs={"which": "left", "left": 5})
        self.assertEqual(result["outputs"], {"number": 5}, result)
        self.assertEqual(result["conditions"], [])

    def test_explicitly_supplied_invalid_data_is_not_treated_as_missing(self):
        with self.assertRaises(ContractError):
            api.advance(str(self.root), request="bad-preview", definition=self.selection(),
                        inputs={"which": "left", "left": None}, mode="preview")
        result = api.advance(str(self.root), detail=True, request="bad-run", definition=self.selection(),
                             inputs={"which": "left", "left": None})
        self.assertEqual(result["status"], "failed", result)
        self.assertEqual(result["work"], [])
        self.assertEqual(api.inspect(str(self.root), run=result["run"])["questions"], [])

    def test_compact_and_detailed_retries_share_one_committed_record(self):
        parameters = {"request": "presentation", "definition": self.selection(),
                      "inputs": {"which": "left", "left": 4}}
        summary = api.advance(str(self.root), **parameters)
        before = (self.root / summary["record"]).read_bytes()
        complete = api.advance(str(self.root), detail=True, **parameters)
        self.assertEqual(summary["run"], complete["run"])
        self.assertEqual(complete["outputs"], {"number": 4})
        pointer = summary["outputs"]["number"]["pointer"]
        self.assertEqual(api.inspect(str(self.root), run=summary["run"], pointer=pointer)["value"], 4)
        self.assertEqual((self.root / summary["record"]).read_bytes(), before)
        self.assertEqual(api.advance(str(self.root), **parameters), summary)

    def test_preview_of_file_inputs_does_not_store_observation_bytes(self):
        from noema.model import digest

        path = self.root / "number.json"
        path.write_text("4")
        preview = api.advance(str(self.root), request="file-preview", definition=self.selection(),
            inputs={"which": "left", "left": {"file": path.name, "encoding": "json"}}, mode="preview")
        self.assertFalse(preview["executed"])
        self.assertEqual(preview["unresolved"], [])
        with self.assertRaises(FileNotFoundError):
            api.operate(str(self.root), operation="material", arguments={"ref": digest(b"4")})

    def test_component_inspection_returns_selected_full_contracts(self):
        from noema.model import canonical

        declaration = self.selection()
        path = self.root / "component.json"
        path.write_bytes(canonical(declaration))
        described = api.inspect(str(self.root), component=str(path))
        self.assertEqual(described["definition"]["inputs"]["left"], NUMBER)
        self.assertEqual(described["component"]["id"], declaration["id"])
        self.assertTrue(described["program"]["components"])
        self.assertEqual(api.open_project(str(self.root))["recent"], [])

    def test_preview_resume_reads_the_fixed_frame_and_does_not_answer_its_question(self):
        started = api.advance(str(self.root), detail=True, request="waiting", definition=self.selection(),
                              inputs={"which": "left"})
        question = started["questions"][0]
        before = api.inspect(str(self.root), run=started["run"])
        preview = api.advance(str(self.root), request="preview-answer", action="resume",
            run=started["run"], mode="preview", answers=[{"question": question["id"], "value": 7,
                "source": "urn:test:observation", "basis": "Previewing the proposed observation"}])
        self.assertEqual(preview["unresolved"], [], preview)
        self.assertEqual(preview["deferred"], [], preview)
        after = api.inspect(str(self.root), run=started["run"])
        self.assertEqual(after, before)

    def test_preview_and_run_reject_changes_to_an_existing_answer(self):
        started = api.advance(str(self.root), detail=True, request="waiting", definition=self.selection(),
                              inputs={"which": "left"})
        answer = {"question": started["questions"][0]["id"], "value": 4,
                  "source": "urn:test:observation", "basis": "Observed selected input"}
        finished = api.advance(str(self.root), detail=True, request="answer", action="resume",
                               run=started["run"], answers=[answer])
        before = api.inspect(str(self.root), run=finished["run"])
        for mode in ("preview", "run"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "immutable"):
                api.advance(str(self.root), request="different-" + mode, action="resume",
                    run=finished["run"], mode=mode, answers=[{**answer, "value": 7}])
        self.assertEqual(api.inspect(str(self.root), run=finished["run"]), before)

    def test_preview_and_run_reject_conflicting_answers_in_one_request(self):
        started = api.advance(str(self.root), detail=True, request="waiting", definition=self.selection(),
                              inputs={"which": "left"})
        answer = {"question": started["questions"][0]["id"], "value": 4,
                  "source": "urn:test:observation", "basis": "Observed selected input"}
        before = api.inspect(str(self.root), run=started["run"])
        for mode in ("preview", "run"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "immutable"):
                api.advance(str(self.root), request="conflict-" + mode, action="resume",
                    run=started["run"], mode=mode, answers=[answer, {**answer, "value": 7}])
        self.assertEqual(api.inspect(str(self.root), run=started["run"]), before)

    def test_preview_append_uses_pinned_sources_without_materializing_a_project_draft(self):
        from noema.model import canonical

        source = self.root / "initial.py"
        source.write_text("def run(inputs,parameters): return 4\n")
        definition = {"format": FORMAT, "id": "urn:test:append", "version": "1",
            "title": "Append preview", "scope": "Fixed local code", "inputs": {}, "claims": [],
            "process": [{"id": "compute", "op": "run", "effect": "pure",
                         "driver": {"kind": "python", "source": source.name},
                         "output_contract": deepcopy(NUMBER)}],
            "outputs": {"value": {**deepcopy(NUMBER), "binding": {"step": "compute"}}}}
        original = api.advance(str(self.root), detail=True, request="computed", definition=definition)
        source.unlink()
        check = self.root / "check.py"
        check.write_text("def run(inputs,parameters): return inputs['n'] == 4\n")
        fragment = {"process": [{"id": "check", "op": "run", "effect": "pure",
            "driver": {"kind": "python", "source": check.name}, "inputs": {"n": {"step": "compute"}}}],
            "claims": [{"id": "four", "checks": ["check"], "arguments": {"n": {"step": "compute"}}}]}
        before = {p.relative_to(self.root / ".noema").as_posix(): p.read_bytes()
                  for p in (self.root / ".noema").rglob("*") if p.is_file()}
        preview = api.advance(str(self.root), request="preview-append", action="revise",
            run=original["run"], change={"append": fragment}, mode="preview")
        self.assertFalse(preview["executed"], preview)
        after = {p.relative_to(self.root / ".noema").as_posix(): p.read_bytes()
                 for p in (self.root / ".noema").rglob("*") if p.is_file()}
        self.assertEqual(after, before, canonical(sorted(set(after) - set(before))))


if __name__ == "__main__":
    unittest.main()
