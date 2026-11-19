from __future__ import annotations

import sqlite3
import json
import hashlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import cvc5

from kernal.int_function import Cvc5IntFunctionMethod, _outcome, _parse_source, _source
from kernal.methods import MethodCapability, MethodOutcome
from kernal.migrations import MIGRATIONS
from kernal.orchestration import _method_request
from kernal.state import Ref, ResearchCore, ResearchError


class FakeMethod:
    def __init__(self, outcome: MethodOutcome):
        self.outcome = outcome
        self.calls = 0
        self.requests = []

    def describe(self) -> MethodCapability:
        return MethodCapability("fake-int-function", "1", "int_function_v1")

    def ready(self, request):
        return {"spec", "primitives", "interpretation"} <= request.refs.keys()

    def handle(self, request):
        self.calls += 1
        self.requests.append(request)
        return self.outcome


def formal_request(*, conditional: bool = False) -> dict:
    spec = {
        "family": "int_function_v1", "name": "select",
        "parameters": ["x", "y"],
        "precondition": {"op": "bool", "value": True},
        "postcondition": {"op": "eq", "args": [
            {"op": "var", "name": "result"}, {"op": "var", "name": "x"},
        ]},
    }
    primitives = {"family": "int_function_grammar_v1",
                  "operators": ["ite", "lt"], "integer_constants": []}
    declarations = [
        {"local_id": "spec", "kind": "knowledge", "content": spec},
        {"local_id": "primitives", "kind": "knowledge", "content": primitives},
        {"local_id": "interpretation", "kind": "semantic_relation",
         "relation_type": "operational_definition",
         "explanation": "The formal function is this study's operational goal.",
         "participants": [
             {"role": "goal", "ref": {"local_id": "$goal"}},
             {"role": "spec", "ref": {"local_id": "spec"}},
         ]},
    ]
    assumptions = []
    if conditional:
        declarations.append(
            {"local_id": "adopted", "kind": "assumption",
             "content": {"family": "int_boolean_v1",
                         "expression": {"op": "bool", "value": True}}}
        )
        assumptions.append({"local_id": "adopted"})
    return {
        "goal": {"question": "construct a function"},
        "context": {"name": "integer context"},
        "declarations": declarations,
        "formal_input": {
            "spec_ref": {"local_id": "spec"},
            "primitives_ref": {"local_id": "primitives"},
            "interpretation_ref": {"local_id": "interpretation"},
            "assumption_refs": assumptions,
        },
    }


def budget() -> dict:
    return {"max_method_calls": 3, "method_timeout_ms": 500}


def synthetic_outcome(
    status: str, contribution: str, *, candidate: bool = False,
    counterexample: bool = False, reason: str | None = None,
) -> MethodOutcome:
    declarations = [
        {"local_id": "query", "kind": "evidence",
         "content": {"role": "synthetic_query"}},
    ]
    results: tuple[str, ...] = ()
    evidence = ["query"]
    judgments: tuple[str, ...] = ()
    if candidate:
        declarations.append({"local_id": "candidate", "kind": "knowledge",
                             "content": {"source": "def select(x, y):\n    return x"}})
        results = ("candidate",)
    if counterexample:
        declarations.append({"local_id": "counterexample", "kind": "evidence",
                             "content": {"x": {"kind": "math_integer",
                                               "decimal": "2"}}})
        evidence.append("counterexample")
    if status in {"verified", "refuted"}:
        declarations.append({
            "local_id": "method_judgment", "kind": "judgment",
            "target_ref": {"local_id": "candidate"},
            "assessment": ("supports_within_formal_encoding" if status == "verified"
                           else "refutes_candidate"),
            "claim": "A synthetic software-contract judgment.",
            "basis_refs": [{"local_id": name} for name in evidence],
        })
        judgments = ("method_judgment",)
    return MethodOutcome(status, contribution, "Synthetic method contribution.",
                         tuple(declarations), results, tuple(evidence), judgments,
                         reason)


class MethodLoopContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_verified_result_becomes_independent_judgment_and_answer(self):
        method = FakeMethod(synthetic_outcome("verified", "answered", candidate=True))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request())
            advanced = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": budget()})
            self.assertEqual(method.calls, 1)
            self.assertEqual(method.requests[0].problem_ref.json(),
                             submitted["problem_refs"][0])
            self.assertNotEqual(advanced["state_ref"], submitted["state_ref"])
            self.assertEqual(advanced["open_problem_refs"], [])
            self.assertEqual(advanced["problem_changes"][0]["effect"], "answered")
            candidate = core.inspect({"ref": advanced["result_refs"][0]})
            judgment = core.inspect({"ref": advanced["judgment_refs"][0]})
            contribution = core.inspect({
                "ref": advanced["problem_changes"][0]["contribution_ref"]
            })
            self.assertEqual(candidate["origin"], "method:fake-int-function@1")
            self.assertEqual(judgment["target_ref"], advanced["result_refs"][0])
            self.assertEqual(judgment["evidence_refs"], advanced["evidence_refs"])
            self.assertEqual(contribution["content"]["payload"]["effect"], "answered")
            self.assertEqual(core.inspect({"ref": submitted["state_ref"]})
                             ["open_problem_refs"], submitted["problem_refs"])
            self.assertEqual(core.advance({"study_ref": submitted["study_ref"],
                                           "budget": budget()})["reason"],
                             "no_applicable_method")

    def test_counterexample_refutes_only_candidate_and_duplicate_is_skipped(self):
        method = FakeMethod(synthetic_outcome(
            "refuted", "candidate_refuted", candidate=True, counterexample=True,
        ))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request())
            first = core.advance({"study_ref": submitted["study_ref"],
                                  "budget": budget()})
            judgment = core.inspect({"ref": first["judgment_refs"][0]})
            self.assertEqual(judgment["content"]["assessment"],
                             "refutes_candidate")
            self.assertEqual(first["open_problem_refs"], submitted["problem_refs"])
            repeated = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": budget()})
            self.assertEqual(method.calls, 1)
            self.assertEqual(repeated["state_ref"], first["state_ref"])
            self.assertIn("attempted", repeated["reason"])

    def test_conditional_verified_result_keeps_problem_open(self):
        method = FakeMethod(synthetic_outcome(
            "verified", "conditional_result", candidate=True,
        ))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request(conditional=True))
            advanced = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": budget()})
            self.assertEqual(advanced["problem_changes"][0]["effect"],
                             "conditional_result")
            self.assertEqual(advanced["open_problem_refs"], submitted["problem_refs"])
            contribution = core.inspect({
                "ref": advanced["problem_changes"][0]["contribution_ref"]
            })
            self.assertEqual(len(contribution["conditions"]), 1)

    def test_conditional_interpretation_cannot_close_problem(self):
        request = formal_request()
        request["declarations"].insert(0, {
            "local_id": "mapping_condition", "kind": "assumption",
            "content": {"statement": "mapping still needs support"},
        })
        request["declarations"][3]["condition_refs"] = [
            {"local_id": "mapping_condition"}
        ]
        method = FakeMethod(synthetic_outcome("verified", "answered", candidate=True))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(request)
            with self.assertRaises(ResearchError):
                core.advance({"study_ref": submitted["study_ref"],
                              "budget": budget()})
            self.assertEqual(core.inspect({"ref": submitted["study_ref"]})
                             ["state_ref"], submitted["state_ref"])

    def test_unknown_attempt_has_no_scientific_judgment(self):
        method = FakeMethod(synthetic_outcome(
            "unknown", "inconclusive", reason="budget_exhausted"
        ))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request())
            first = core.advance({"study_ref": submitted["study_ref"],
                                  "budget": budget()})
            self.assertEqual(first["judgment_refs"], [])
            self.assertEqual(first["result_refs"], [])
            self.assertEqual(first["open_problem_refs"], submitted["problem_refs"])
            attempt = core.inspect({"ref": first["attempt_refs"][0]})
            self.assertEqual(attempt["content"]["status"], "unknown")
            self.assertEqual(core.advance({"study_ref": submitted["study_ref"],
                                           "budget": budget()})["state_ref"],
                             first["state_ref"])
            larger = budget() | {"method_timeout_ms": 1000}
            core.advance({"study_ref": submitted["study_ref"], "budget": larger})
            self.assertEqual(method.calls, 2)

    def test_duplicate_attempt_is_skipped_after_reopening_database(self):
        with ResearchCore(self.root, method=FakeMethod(synthetic_outcome(
            "unknown", "inconclusive", reason="budget_exhausted"
        ))) as core:
            submitted = core.submit(formal_request())
            first = core.advance({"study_ref": submitted["study_ref"],
                                  "budget": budget()})
        method = FakeMethod(synthetic_outcome(
            "unknown", "inconclusive", reason="budget_exhausted"
        ))
        with ResearchCore(self.root, method=method) as reopened:
            repeated = reopened.advance({"study_ref": submitted["study_ref"],
                                         "budget": budget()})
            self.assertEqual(repeated["state_ref"], first["state_ref"])
            self.assertEqual(repeated["reason"], "already_attempted")
            self.assertEqual(method.calls, 0)

    def test_unknown_cannot_claim_to_answer_problem(self):
        method = FakeMethod(synthetic_outcome(
            "unknown", "answered", candidate=True,
        ))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request())
            with self.assertRaises(ResearchError):
                core.advance({"study_ref": submitted["study_ref"],
                              "budget": budget()})
            self.assertEqual(core.inspect({"ref": submitted["study_ref"]})
                             ["state_ref"], submitted["state_ref"])

    def test_invalid_binding_and_failed_method_do_not_publish(self):
        invalid = formal_request()
        invalid["declarations"][2]["relation_type"] = "candidate_mapping"
        with ResearchCore(self.root) as core:
            with self.assertRaises(ResearchError):
                core.submit(invalid)
            self.assertEqual(core.db.execute("SELECT COUNT(*) FROM studies")
                             .fetchone()[0], 0)
        class FailingMethod(FakeMethod):
            def handle(self, request):
                raise RuntimeError("tool failed")
        with ResearchCore(self.root, method=FailingMethod(
            synthetic_outcome("unknown", "inconclusive"))) as core:
            submitted = core.submit(formal_request())
            with self.assertRaises(RuntimeError):
                core.advance({"study_ref": submitted["study_ref"],
                              "budget": budget()})
            self.assertEqual(core.inspect({"ref": submitted["study_ref"]})
                             ["state_ref"], submitted["state_ref"])

    def test_v1_database_is_rejected_without_changes(self):
        db_path = self.root / "research.sqlite3"
        with sqlite3.connect(db_path) as db:
            db.execute("PRAGMA foreign_keys = ON")
            for statement in MIGRATIONS[1]:
                db.execute(statement)
            db.execute("PRAGMA user_version = 1")
            db.execute("INSERT INTO objects VALUES ('study', 'study')")
            db.execute("INSERT INTO objects VALUES ('state', 'state')")
            db.execute("INSERT INTO objects VALUES ('problem', 'problem')")
            for obj in ("study", "state", "problem"):
                db.execute("INSERT INTO object_versions VALUES (?, 1, '{}', 'core')",
                           (obj,))
            db.execute("INSERT INTO studies VALUES ('study', 'state', 1)")
            db.execute("INSERT INTO state_members VALUES ('state', 1, 'problem', 1, 'problem')")
        original = hashlib.sha256(db_path.read_bytes()).hexdigest()
        with self.assertRaises(ResearchError):
            ResearchCore(self.root)
        self.assertEqual(hashlib.sha256(db_path.read_bytes()).hexdigest(), original)
        self.assertFalse((self.root / "materials").exists())

    def test_formal_binding_includes_reused_knowledge_and_reframes_root(self):
        with ResearchCore(self.root) as core:
            source = core.submit(formal_request())
            refs = source["local_refs"]
            second_input = {
                "goal": {"question": "reuse the formal definition"},
                "context": {"name": "another context"},
                "formal_input": {
                    "spec_ref": refs["spec"],
                    "primitives_ref": refs["primitives"],
                    "interpretation_ref": {"local_id": "new_interpretation"},
                    "assumption_refs": [],
                },
                "declarations": [
                    {"local_id": "new_interpretation", "kind": "semantic_relation",
                     "relation_type": "operational_definition",
                     "explanation": "The reused specification defines the new goal.",
                     "participants": [
                         {"role": "goal", "ref": {"local_id": "$goal"}},
                         {"role": "spec", "ref": refs["spec"]},
                     ]},
                ],
            }
            second = core.submit(second_input)
            members = core.inspect({"ref": second["state_ref"]})["members"]
            self.assertIn({"ref": refs["spec"], "role": "knowledge"}, members)
            self.assertIn({"ref": refs["primitives"], "role": "knowledge"}, members)
            changed = core.submit({"study_ref": second["study_ref"],
                                   "context": {"name": "changed context"}})
            self.assertEqual(changed["state_ref"]["revision"], 2)
            self.assertNotIn(second["problem_refs"][0],
                             core.inspect({"ref": changed["state_ref"]})
                             ["open_problem_refs"])
            self.assertEqual(core.inspect({"ref": second["state_ref"]})
                             ["open_problem_refs"], second["problem_refs"])

    def test_formal_binding_cannot_silently_restore_an_old_revision(self):
        with ResearchCore(self.root) as core:
            first = core.submit(formal_request())
            refs = first["local_refs"]
            revised = core.submit({
                "study_ref": first["study_ref"],
                "declarations": [{
                    "local_id": "new_spec", "kind": "knowledge",
                    "revises": refs["spec"],
                    "content": {"family": "int_function_v1", "name": "revised"},
                }],
            })
            with self.assertRaises(ResearchError):
                core.submit({
                    "study_ref": first["study_ref"],
                    "formal_input": {
                        "spec_ref": refs["spec"],
                        "primitives_ref": refs["primitives"],
                        "interpretation_ref": refs["interpretation"],
                        "assumption_refs": [],
                    },
                })
            self.assertEqual(core.inspect({"ref": first["study_ref"]})
                             ["state_ref"], revised["state_ref"])

    def test_cvc5_is_importable_without_solver_query(self):
        self.assertEqual(cvc5.__version__, "1.4.2")
        self.assertEqual(Cvc5IntFunctionMethod().describe().family,
                         "int_function_v1")

    def test_formal_adapter_owns_its_judgment_without_solver_query(self):
        with ResearchCore(self.root) as core:
            submitted = core.submit(formal_request())
            method_request = _method_request(
                core, Ref(**submitted["problem_refs"][0]), 500,
            )
            outcome = _outcome(
                method_request, "verified", "answered",
                {"kind": "synthetic_query"},
                source="def select(x, y):\n    return x",
                expression={"op": "var", "name": "x"},
            )
            core.method = FakeMethod(outcome)
            advanced = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": budget()})
            judgment = core.inspect({"ref": advanced["judgment_refs"][0]})
            self.assertEqual(judgment["content"]["assessment"],
                             "supports_within_formal_encoding")
            self.assertEqual(judgment["content"]["payload"]["spec_ref"],
                             submitted["local_refs"]["spec"])

    def test_cli_rejects_superseded_json_mathematical_input(self):
        completed = subprocess.run(
            [sys.executable, "-m", "kernal", "--data-dir", str(self.root),
             "submit", "--input", "-"],
            input=json.dumps(formal_request()), capture_output=True,
            text=True, check=False,
        )
        self.assertEqual(completed.returncode, 2, completed.stdout)
        self.assertIn("MMT native query", json.loads(completed.stdout)["error"]["message"])

    def test_setup_command_is_explicit_and_does_not_create_research_workspace(self):
        with patch("kernal.cli.setup_runtime", return_value={"status": "ready"}) as setup:
            output = StringIO()
            with redirect_stdout(output):
                from kernal.cli import main
                result = main(["setup", "--offline"])
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue()), {"status": "ready"})
        setup.assert_called_once_with(offline=True, force=False)
        self.assertFalse((self.root / ".kernal").exists())

    def test_no_solution_in_grammar_is_not_goal_impossibility(self):
        method = FakeMethod(synthetic_outcome(
            "no_solution", "inconclusive", reason="no_candidate_in_grammar",
        ))
        with ResearchCore(self.root, method=method) as core:
            submitted = core.submit(formal_request())
            advanced = core.advance({"study_ref": submitted["study_ref"],
                                     "budget": budget()})
            self.assertEqual(advanced["judgment_refs"], [])
            self.assertEqual(advanced["open_problem_refs"], submitted["problem_refs"])

    def test_local_source_roundtrip_without_solver_query(self):
        expression = {"op": "ite", "args": [
            {"op": "lt", "args": [{"op": "var", "name": "x"},
                                    {"op": "int", "decimal": "-3"}]},
            {"op": "var", "name": "x"},
            {"op": "var", "name": "y"},
        ]}
        source = _source("select", ["x", "y"], expression)
        self.assertEqual(_parse_source(source, "select", ["x", "y"]), expression)


if __name__ == "__main__":
    unittest.main()
