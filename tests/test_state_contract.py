from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal import ResearchCore, ResearchError


def initial_request() -> dict:
    return {"goal": {"question": "organize a reusable claim"},
            "context": {"assumptions": []}}


class StateContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def open_core(self) -> ResearchCore:
        return ResearchCore(self.root / "data")

    def test_submit_inspect_and_advance_without_methods(self) -> None:
        with self.open_core() as core:
            submitted = core.submit(initial_request())
            state = core.inspect({"ref": submitted["state_ref"]})
            study = core.inspect({"ref": submitted["study_ref"]})
            self.assertEqual(study["state_ref"], submitted["state_ref"])
            self.assertEqual(len(state["open_problem_refs"]), 1)
            self.assertEqual(core.inspect({"ref": submitted["problem_refs"][0]})["kind"],
                             "problem")
            advanced = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": {"max_method_calls": 2,
                                                "method_timeout_ms": 1000}})
            self.assertEqual(advanced["state_ref"], submitted["state_ref"])
            self.assertEqual(advanced["reason"], "no_applicable_method")
            self.assertEqual(advanced["open_problem_refs"], submitted["problem_refs"])
            self.assertEqual(core.submit({"study_ref": submitted["study_ref"]})
                             ["state_ref"], submitted["state_ref"])

        with self.open_core() as reopened:
            self.assertEqual(reopened.inspect({"ref": submitted["state_ref"]})
                             ["open_problem_refs"], submitted["problem_refs"])
            version = reopened.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, 3)

    def test_batch_references_relation_judgment_and_material(self) -> None:
        source = self.root / "source.txt"
        source.write_text("Original observation", encoding="utf-8")
        request = initial_request() | {
            "initial_materials": [
                {"local_id": "source", "path": "source.txt", "format": "text/plain"}
            ],
            "declarations": [
                {"local_id": "link", "kind": "semantic_relation",
                 "relation_type": "candidate_mapping",
                 "explanation": "The two fragments may correspond under the assumption.",
                 "participants": [
                     {"role": "source", "ref": {"local_id": "fragment"}},
                     {"role": "target", "ref": {"local_id": "$initial_problem"}},
                 ],
                 "condition_refs": [{"local_id": "assumed"}],
                 "basis_refs": [{"local_id": "source"}]},
                {"local_id": "opinion", "kind": "judgment",
                 "target_ref": {"local_id": "link"},
                 "assessment": "limited_support",
                 "claim": "The source only motivates a candidate mapping.",
                 "basis_refs": [{"local_id": "source"}]},
                {"local_id": "fragment", "kind": "knowledge",
                 "content": {"statement": "fragment A"}},
                {"local_id": "assumed", "kind": "assumption",
                 "content": {"statement": "under stated conditions"}},
            ],
        }
        with self.open_core() as core:
            result = core.submit(request, base_dir=self.root)
            refs = result["local_refs"]
            link = core.inspect({"ref": refs["link"]})
            opinion = core.inspect({"ref": refs["opinion"]})
            material = core.inspect({"ref": refs["source"]})
            fragment = core.inspect({"ref": refs["fragment"]})
            self.assertEqual(link["conditions"], [refs["assumed"]])
            self.assertEqual(link["evidence_refs"], [refs["source"]])
            self.assertEqual(link["content"]["participants"][0]["ref"],
                             refs["fragment"])
            self.assertEqual(opinion["target_ref"], refs["link"])
            self.assertEqual(opinion["evidence_refs"], [refs["source"]])
            self.assertEqual(opinion["origin"], "caller")
            self.assertEqual(fragment["relations"], [refs["link"]])
            self.assertEqual(link["judgment_refs"], [refs["opinion"]])
            self.assertEqual(Path(material["content"]["path"]).read_text(),
                             "Original observation")
            source.write_text("Changed outside the study", encoding="utf-8")
            self.assertEqual(Path(material["content"]["path"]).read_text(),
                             "Original observation")

    def test_history_challenging_judgment_and_cross_study_reuse(self) -> None:
        with self.open_core() as core:
            first = core.submit(initial_request() | {
                "declarations": [
                    {"local_id": "fact", "kind": "knowledge",
                     "content": {"text": "first version"}},
                    {"local_id": "basis", "kind": "evidence",
                     "content": {"text": "initial source"}},
                    {"local_id": "old_view", "kind": "judgment",
                     "target_ref": {"local_id": "fact"},
                     "basis_refs": [{"local_id": "basis"}],
                     "assessment": "support", "claim": "first interpretation"},
                ]
            })
            refs = first["local_refs"]
            second = core.submit({
                "study_ref": first["study_ref"],
                "declarations": [
                    {"local_id": "revised", "kind": "knowledge",
                     "revises": refs["fact"],
                     "content": {"text": "revised version"}},
                    {"local_id": "new_view", "kind": "judgment",
                     "target_ref": {"local_id": "revised"},
                     "basis_refs": [refs["basis"]],
                     "assessment": "limits", "claim": "reconsidered interpretation",
                     "challenges_ref": refs["old_view"]},
                ],
            })
            revised = second["local_refs"]["revised"]
            self.assertEqual(revised["id"], refs["fact"]["id"])
            self.assertEqual(revised["revision"], 2)
            first_members = core.inspect({"ref": first["state_ref"]})["members"]
            second_members = core.inspect({"ref": second["state_ref"]})["members"]
            self.assertIn({"ref": refs["fact"], "role": "knowledge"}, first_members)
            self.assertIn({"ref": revised, "role": "knowledge"}, second_members)
            self.assertEqual(core.inspect({"ref": refs["fact"]})["content"],
                             {"text": "first version"})
            self.assertEqual(core.inspect({"ref": refs["old_view"]})["target_ref"],
                             refs["fact"])
            self.assertEqual(core.inspect({"ref": second["local_refs"]["new_view"]})
                             ["challenges_ref"], refs["old_view"])
            other = core.submit(initial_request() | {
                "initial_refs": [refs["fact"]],
            })
            other_members = core.inspect({"ref": other["state_ref"]})["members"]
            self.assertIn({"ref": refs["fact"], "role": "knowledge"}, other_members)
            self.assertNotIn({"ref": refs["old_view"], "role": "judgment"},
                             other_members)

    def test_missing_file_and_database_failure_publish_nothing(self) -> None:
        source = self.root / "source.txt"
        source.write_text("Only local material", encoding="utf-8")
        with self.open_core() as core:
            initial = core.submit(initial_request())
            with self.assertRaises(ResearchError):
                core.submit({"study_ref": initial["study_ref"],
                             "initial_materials": [
                                 {"local_id": "ok", "path": "source.txt",
                                  "format": "text/plain"},
                                 {"local_id": "missing", "path": "missing.txt",
                                  "format": "text/plain"},
                             ]}, base_dir=self.root)
            self.assertEqual(core.inspect({"ref": initial["study_ref"]})
                             ["state_ref"], initial["state_ref"])
            self.assertEqual(list((core.root / "materials").glob("*/*/content")), [])

            with patch.object(core, "_put_relation", side_effect=ResearchError("failed")):
                with self.assertRaises(ResearchError):
                    core.submit({"study_ref": initial["study_ref"],
                                 "initial_materials": [
                                     {"local_id": "ok", "path": "source.txt",
                                      "format": "text/plain"}],
                                 "declarations": [
                                     {"local_id": "link", "kind": "process_link",
                                      "relation_type": "candidate_backconnection",
                                      "explanation": "not published",
                                      "participants": [
                                          {"role": "source", "ref": {"local_id": "ok"}},
                                          {"role": "target", "ref": initial["problem_refs"][0]},
                                      ]}]}, base_dir=self.root)
            self.assertEqual(core.inspect({"ref": initial["study_ref"]})
                             ["state_ref"], initial["state_ref"])
            self.assertEqual(list((core.root / "materials").glob("*/*/content")), [])

    def test_schema_version_and_bad_references(self) -> None:
        with self.open_core() as core:
            first = core.submit(initial_request())
            with self.assertRaises(ResearchError):
                core.submit({"study_ref": first["study_ref"],
                             "declarations": [
                                 {"local_id": "judgment", "kind": "judgment",
                                  "target_ref": {"local_id": "unknown"},
                                  "basis_refs": [first["problem_refs"][0]],
                                  "assessment": "support", "claim": "unsupported"}]})
            self.assertEqual(core.inspect({"ref": first["study_ref"]})
                             ["state_ref"], first["state_ref"])
        with sqlite3.connect(self.root / "data" / "research.sqlite3") as db:
            db.execute("PRAGMA user_version = 4")
        with self.assertRaises(ResearchError):
            self.open_core()

    def test_schema_v2_archive_is_rejected_before_material_cleanup(self) -> None:
        legacy = self.root / "legacy"
        legacy.mkdir()
        db_path = legacy / "research.sqlite3"
        with sqlite3.connect(db_path) as db:
            db.execute("PRAGMA user_version = 2")
            db.execute("CREATE TABLE archive_marker (value TEXT)")
            db.execute("INSERT INTO archive_marker VALUES ('keep')")
        material = legacy / "materials" / "old" / "entry"
        material.parent.mkdir(parents=True)
        material.write_text("preserve", encoding="utf-8")
        before = db_path.read_bytes()

        with self.assertRaisesRegex(ResearchError, "read-only"):
            ResearchCore(legacy)

        self.assertEqual(db_path.read_bytes(), before)
        self.assertEqual(material.read_text(encoding="utf-8"), "preserve")
        self.assertFalse((legacy / ".staging").exists())

    def test_goal_context_revision_and_process_link_are_explicit(self) -> None:
        with self.open_core() as core:
            first = core.submit(initial_request())
            second = core.submit({
                "study_ref": first["study_ref"],
                "goal": {"question": "revised research question"},
                "context": {"assumptions": ["new scope"]},
                "declarations": [
                    {"local_id": "connection", "kind": "process_link",
                     "relation_type": "revision",
                     "explanation": "The goal was revised; no scientific implication follows.",
                     "content": {"note": "retain both problems"},
                     "participants": [
                         {"role": "prior_problem", "ref": first["problem_refs"][0]},
                         {"role": "revised_problem",
                          "ref": {"local_id": "$initial_problem"}},
                     ]},
                ],
            })
            old_members = core.inspect({"ref": first["state_ref"]})["members"]
            new_members = core.inspect({"ref": second["state_ref"]})["members"]
            old_goal = next(x["ref"] for x in old_members if x["role"] == "goal")
            new_goal = next(x["ref"] for x in new_members if x["role"] == "goal")
            old_context = next(x["ref"] for x in old_members if x["role"] == "context")
            new_context = next(x["ref"] for x in new_members if x["role"] == "context")
            self.assertEqual(new_goal, {"id": old_goal["id"], "revision": 2})
            self.assertEqual(new_context, {"id": old_context["id"], "revision": 2})
            self.assertEqual(len(second["problem_refs"]), 2)
            relation = core.inspect({"ref": second["local_refs"]["connection"]})
            self.assertEqual(relation["kind"], "process_link")
            self.assertEqual(relation["content"]["payload"],
                             {"note": "retain both problems"})
            self.assertEqual(relation["content"]["context_ref"], new_context)
            self.assertEqual(relation["content"]["participants"][1]["ref"],
                             second["problem_refs"][1])
            with self.assertRaises(ResearchError):
                core.submit({"study_ref": second["study_ref"],
                             "initial_refs": [old_goal]})

    def test_duplicate_basis_is_request_error(self) -> None:
        with self.open_core() as core:
            initial = core.submit(initial_request())
            with self.assertRaises(ResearchError):
                core.submit({
                    "study_ref": initial["study_ref"],
                    "declarations": [
                        {"local_id": "basis", "kind": "evidence", "content": "memo"},
                        {"local_id": "claim", "kind": "judgment",
                         "target_ref": initial["problem_refs"][0],
                         "basis_refs": [{"local_id": "basis"},
                                        {"local_id": "basis"}],
                         "assessment": "partial", "claim": "repeated basis"},
                    ],
                })
            self.assertEqual(core.inspect({"ref": initial["study_ref"]})
                             ["state_ref"], initial["state_ref"])

    def test_context_only_revision_creates_new_problem(self) -> None:
        with self.open_core() as core:
            first = core.submit(initial_request())
            second = core.submit({"study_ref": first["study_ref"],
                                  "context": {"assumptions": ["different scope"]}})
            self.assertEqual(len(second["problem_refs"]), 2)
            old_problem = core.inspect({"ref": first["problem_refs"][0]})
            new_problem = core.inspect({"ref": second["problem_refs"][1]})
            self.assertNotEqual(old_problem["context_ref"], new_problem["context_ref"])
            self.assertEqual(core.inspect({"ref": first["state_ref"]})["open_problem_refs"],
                             first["problem_refs"])

    def test_reopen_cleans_only_unreferenced_material(self) -> None:
        source = self.root / "source.txt"
        source.write_text("retained", encoding="utf-8")
        with self.open_core() as core:
            result = core.submit(initial_request() | {
                "initial_materials": [
                    {"local_id": "source", "path": "source.txt", "format": "text/plain"}
                ]
            }, base_dir=self.root)
            retained = Path(core.inspect({"ref": result["local_refs"]["source"]})
                            ["content"]["path"])
            orphan = core.root / "materials" / "orphan" / "1" / "content"
            orphan.parent.mkdir(parents=True)
            orphan.write_text("unpublished", encoding="utf-8")
            staged = core.root / ".staging" / "abandoned" / "content"
            staged.parent.mkdir(parents=True)
            staged.write_text("incomplete", encoding="utf-8")
        with self.open_core() as reopened:
            self.assertFalse(orphan.exists())
            self.assertFalse(staged.exists())
            self.assertEqual(retained.read_text(encoding="utf-8"), "retained")
            self.assertEqual(reopened.inspect({"ref": result["study_ref"]})
                             ["state_ref"], result["state_ref"])

    def test_cli_json_contract(self) -> None:
        request_file = self.root / "submit.json"
        request_file.write_text(json.dumps(initial_request()), encoding="utf-8")
        data_dir = self.root / "cli-data"
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")

        def invoke(command: str, body: dict | None = None) -> subprocess.CompletedProcess:
            if body is not None:
                request_file.write_text(json.dumps(body), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-m", "kernal", "--data-dir", str(data_dir),
                 command, "--input", str(request_file)],
                text=True, capture_output=True, env=environment, check=False,
            )

        submitted = invoke("submit")
        self.assertEqual(submitted.returncode, 0, submitted.stderr)
        result = json.loads(submitted.stdout)
        self.assertEqual(len(submitted.stdout.splitlines()), 1)
        inspected = invoke("inspect", {"ref": result["state_ref"]})
        self.assertEqual(json.loads(inspected.stdout)["kind"], "state")
        advanced = invoke("advance", {"study_ref": result["study_ref"],
                                      "budget": {"max_method_calls": 1,
                                                 "method_timeout_ms": 100}})
        self.assertEqual(json.loads(advanced.stdout)["reason"],
                         "no_applicable_method")
        invalid = invoke("inspect", {"ref": {"id": "missing", "revision": 1}})
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(json.loads(invalid.stdout)["error"]["code"],
                         "bad_request")


if __name__ == "__main__":
    unittest.main()
