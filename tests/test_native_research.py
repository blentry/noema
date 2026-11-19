from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal import native_math
from kernal.mmt_runtime import load_runtime
from kernal.mmt_worker import WorkerTransportError
from kernal.native_method import NativeResearchMethod
from kernal.state import ResearchCore, ResearchError

ROOT = Path(__file__).resolve().parents[1]
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}


class NativeResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_runtime()  # Stage-three acceptance requires the real runtime, no silent skip.

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        shutil.copytree(ROOT / "examples/native", self.root / "native")
        self.core = ResearchCore(self.root / "data", methods=[NativeResearchMethod()])
        self.addCleanup(self.core.close)

    def submit(self, name="native_identity", edit=None):
        q = json.loads((ROOT / "examples" / f"{name}.json").read_text())
        if edit:
            edit(q)
        return self.core.submit(q, base_dir=self.root)

    def advance(self, s, checks=None):
        return self.core.advance(
            {
                "study_ref": s["study_ref"],
                "budget": BUDGET,
                "condition_checks": checks or [],
            }
        )

    def record(self, a):
        return self.core.inspect({"ref": a["evidence_refs"][0]})["content"]

    def test_construct_organize_equation_with_real_methods(self):
        for name in ("native_clamp", "native_organized_clamp", "native_equation"):
            with self.subTest(name=name):
                s = self.submit(name)
                a = self.advance(s)
                if name == "native_organized_clamp":
                    self.assertEqual(len(a["created_problem_refs"]), 2)
                    for _ in range(3):
                        a = self.advance(s)
                record = self.record(a)
                self.assertEqual(a["open_problem_refs"], [], record["outcome"])
                self.assertTrue(record["files"])
                self.assertTrue(record["worker"])
                self.assertTrue(
                    all(
                        v == "established"
                        for v in record["outcome"]["obligations"].values()
                    )
                )
                self.assertTrue(record["runtime"]["worker_sha256"])

    def test_two_batches_reassess_same_candidate_and_historical_view(self):
        s = self.submit()
        first = self.advance(s)
        candidate = first["result_refs"][0]
        source = self.core.inspect({"ref": candidate})["content"]
        prefix = "http://noema.local/examples?Conditional?"
        second = self.advance(s, [prefix + "upper"])
        self.assertTrue(second["open_problem_refs"])
        third = self.advance(s, [prefix + "lower"])
        self.assertFalse(third["open_problem_refs"])
        self.assertEqual(second["result_refs"], [candidate])
        self.assertEqual(third["result_refs"], [candidate])
        self.assertEqual(self.core.inspect({"ref": candidate})["content"], source)
        view = self.core.inspect({"ref": first["state_ref"]})["research_overview"][
            "problems"
        ][0]
        self.assertEqual(len(view["unresolved_conditions"]), 2)
        self.assertEqual(view["status"], "open")

    def test_empty_domain_and_unconfirmed_interpretation_remain_open(self):
        p = self.root / "native/source/clamp.mmt"
        p.write_text(
            p.read_text().replace(
                "and (int_le 0 x) (int_le x 5)", "and (int_lt x 0) (int_gt x 0)"
            )
        )
        s = self.submit()
        a = self.advance(s)
        self.assertEqual(self.record(a)["outcome"]["reason"], "empty_domain")
        self.assertTrue(a["open_problem_refs"])
        shutil.copy(ROOT / "examples/native/source/clamp.mmt", p)
        s = self.submit(edit=lambda q: q["goal"].pop("formal_target"))
        a = self.advance(s)
        self.assertEqual(
            self.record(a)["outcome"]["obligations"]["coverage"], "unknown"
        )
        self.assertTrue(a["open_problem_refs"])

    def test_frozen_source_survives_author_edit_and_same_uri_changes_input(self):
        s = self.submit()
        p = self.root / "native/source/clamp.mmt"
        p.write_text(
            p.read_text().replace("int_eq x result", "int_eq (int_add x 1) result")
        )
        first = self.advance(s)
        self.assertEqual(self.record(first)["outcome"]["method_result"], "unsat")
        second = self.advance(self.submit())
        self.assertEqual(self.record(second)["outcome"]["method_result"], "sat")
        old = {x["path"]: x["sha256"] for x in self.record(first)["files"]}
        new = {x["path"]: x["sha256"] for x in self.record(second)["files"]}
        self.assertNotEqual(old["source/clamp.mmt"], new["source/clamp.mmt"])

    def test_worker_failure_is_saved_without_scientific_refutation(self):
        s = self.submit()
        with patch(
            "kernal.native_method.MMTWorkerClient",
            side_effect=WorkerTransportError("simulated crash"),
        ):
            a = self.advance(s)
        self.assertTrue(a["open_problem_refs"])
        self.assertEqual(a["judgment_refs"], [])
        self.assertTrue(self.record(a)["diagnostics"])

    def test_transaction_failure_rolls_back_complete_attempt(self):
        s = self.submit()
        before = self.core.inspect({"ref": s["study_ref"]})["state_ref"]
        original = self.core._put_relation

        def fail(item, *args, **kw):
            if item.get("relation_type") == "method_contribution":
                raise sqlite3.IntegrityError("injected")
            return original(item, *args, **kw)

        with patch.object(self.core, "_put_relation", side_effect=fail):
            with self.assertRaises(sqlite3.IntegrityError):
                self.advance(s)
        self.assertEqual(
            self.core.inspect({"ref": s["study_ref"]})["state_ref"], before
        )
        self.assertEqual(
            self.core.db.execute("SELECT COUNT(*) FROM attempt_index").fetchone()[0], 0
        )

    def test_inspect_is_read_only_and_does_not_start_worker(self):
        s = self.submit()
        a = self.advance(s)
        with (
            ResearchCore(self.root / "data", readonly=True) as reader,
            patch(
                "kernal.native_method.MMTWorkerClient",
                side_effect=AssertionError("no worker"),
            ),
        ):
            before = reader.db.total_changes
            reader.inspect({"ref": a["state_ref"]})
            self.assertEqual(reader.db.total_changes, before)

    def test_second_writer_is_rejected(self):
        with self.assertRaisesRegex(ResearchError, "active writer"):
            ResearchCore(self.root / "data")

    def test_python_tampering_does_not_inherit_mmt_support(self):
        s = self.submit()
        with patch(
            "kernal.native_math.function_source",
            return_value="def native_identity(x):\n    return x + 1\n",
        ):
            a = self.advance(s)
        self.assertTrue(a["open_problem_refs"])
        self.assertEqual(a["judgment_refs"], [])
        self.assertIn("alpha roundtrip", self.record(a)["outcome"]["reason"])

    def test_equation_boundaries_are_not_unique_solutions(self):
        ps = [{"name": "x", "sort": "Int", "smt_name": "v0"}]
        for expression, result in [
            ("(= v0 (+ v0 1))", "empty"),
            ("(= v0 v0)", "infinite"),
            ("(= (* v0 v0) 4)", "unsupported"),
        ]:
            value = native_math.equation(
                {"expression": expression, "parameters": ps}, 1000
            )
            self.assertEqual(value["result"], result)
        with patch(
            "sympy.solveset",
            return_value=__import__("sympy").ConditionSet(
                __import__("sympy").Symbol("x"), True, __import__("sympy").S.Integers
            ),
        ):
            self.assertIn(
                native_math.equation(
                    {"expression": "(= v0 1)", "parameters": ps}, 1000
                )["result"],
                ("infinite", "unknown"),
            )


if __name__ == "__main__":
    unittest.main()


class NativeBoundaryTests(NativeResearchTests):
    def test_extra_requirements_and_proof_demand_remain_open(self):
        for change in (
            lambda q: q["goal"].update(constraints=["must satisfy a real time bound"]),
            lambda q: q["goal"].update(acceptable_evidence=["formal_proof"]),
            lambda q: q["goal"].update(formal_domain="http://different/domain?pre"),
        ):
            s = self.submit("native_clamp", change)
            a = self.advance(s)
            self.assertTrue(a["open_problem_refs"])

    def test_unknown_final_check_preserves_candidate_without_judgment(self):
        actual = native_math.check
        calls = 0

        def unknown(*args, **kw):
            nonlocal calls
            calls += 1
            if calls == 2:
                return {
                    "solver": "cvc5",
                    "result": "unknown",
                    "query": "injected unknown",
                }
            return actual(*args, **kw)

        s = self.submit()
        with patch("kernal.native_math.check", side_effect=unknown):
            a = self.advance(s)
        self.assertTrue(a["result_refs"])
        self.assertFalse(a["judgment_refs"])
        self.assertTrue(a["open_problem_refs"])

    def test_saved_smt_query_is_replayable(self):
        import cvc5

        value = native_math.check(
            {
                "expression": "(= v0 42)",
                "parameters": [{"name": "x", "smt_name": "v0", "sort": "Int"}],
            },
            1000,
        )
        solver = cvc5.Solver()
        parser = cvc5.InputParser(solver)
        parser.setStringInput(
            cvc5.InputLanguage.SMT_LIB_2_6, value["query"], "saved-query"
        )
        results = []
        while not parser.done():
            command = parser.nextCommand()
            if command.isNull():
                break
            results.append(command.invoke(solver, parser.getSymbolManager()))
        self.assertEqual(results[-1].strip(), "sat")

    def test_nonformal_goal_without_query_can_be_saved_without_runtime(self):
        with patch(
            "kernal.mmt_runtime.load_runtime", side_effect=AssertionError("no runtime")
        ):
            s = self.core.submit(
                {
                    "goal": {"question": "an open research question"},
                    "context": {"object": "example"},
                }
            )
            a = self.advance(s)
            self.assertTrue(a["open_problem_refs"])


class MathBoundaryTests(unittest.TestCase):
    def test_linear_equation_timeout_and_multiple_are_preserved(self):
        import sympy as sp

        t = {
            "expression": "(= v0 2)",
            "parameters": [{"name": "x", "smt_name": "v0", "sort": "Int"}],
        }
        with patch("sympy.solveset", side_effect=TimeoutError()):
            self.assertEqual(native_math.equation(t, 1000)["result"], "timeout")
        # An inconsistent solver response must fail substitution instead of establishing uniqueness.
        with patch("sympy.solveset", return_value=sp.FiniteSet(2, 3)):
            self.assertEqual(native_math.equation(t, 1000)["result"], "unknown")

    def test_side_effects_and_unresolved_calls_are_rejected(self):
        ps = [{"name": "x", "sort": "Int", "smt_name": "v0"}]
        for source in [
            "def f(x):\n x=2\n return x",
            "def f(x):\n return unknown(x)",
            "def f(x):\n return 1.5",
        ]:
            with self.assertRaises(ResearchError):
                native_math.source_to_mmt(source, "f", ps)


class NativeContinuationTests(unittest.TestCase):
    def test_restart_does_not_regenerate_route_and_parent_uses_child_refs(self):
        with tempfile.TemporaryDirectory() as d:
            request = json.loads(
                (ROOT / "examples/native_organized_clamp.json").read_text()
            )
            with ResearchCore(d, methods=[NativeResearchMethod()]) as core:
                submitted = core.submit(request, base_dir=ROOT / "examples")
                initial = core.advance(
                    {"study_ref": submitted["study_ref"], "budget": BUDGET}
                )
                self.assertEqual(len(initial["created_problem_refs"]), 2)
            with ResearchCore(d, methods=[NativeResearchMethod()]) as core:
                results = []
                for _ in range(3):
                    results.append(
                        core.advance(
                            {"study_ref": submitted["study_ref"], "budget": BUDGET}
                        )
                    )
                self.assertTrue(all(not r["created_problem_refs"] for r in results))
                self.assertFalse(results[-1]["open_problem_refs"])
                evidence = core.inspect({"ref": results[-1]["evidence_refs"][0]})[
                    "content"
                ]
                self.assertEqual(
                    set(evidence["child_result_refs"]),
                    {"function_problem", "equation_problem"},
                )
