from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kernal.adoption import AdoptionMethod
from kernal.autonomous_method import AutonomousResearchMethod
from kernal.native_method import NativeResearchMethod
from kernal.state import ResearchCore, ResearchError

ROOT = Path(__file__).resolve().parents[1]
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}


class AutonomousResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kernal.mmt_runtime import load_runtime

        load_runtime()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.knowledge = self.root / "knowledge"
        shutil.copytree(ROOT / "examples/knowledge", self.knowledge)
        self.core = ResearchCore(
            self.root / "db",
            methods=(
                AutonomousResearchMethod(),
                AdoptionMethod(),
                NativeResearchMethod(),
            ),
            knowledge_dir=self.knowledge,
        )
        self.addCleanup(self.core.close)

    def submit(self, name="autonomous_clamp"):
        q = json.loads((ROOT / "examples" / f"{name}.json").read_text())
        return self.core.submit(q, base_dir=ROOT / "examples")

    def advance(self, s):
        return self.core.advance({"study_ref": s["study_ref"], "budget": BUDGET})

    def finish(self, s, limit=24):
        steps = []
        for _ in range(limit):
            a = self.advance(s)
            steps.append(a)
            view = self.core.inspect({"ref": a["state_ref"]})["research_overview"][
                "autonomous"
            ]
            if view["root_status"] == "answered":
                return a, steps
            if a.get("reason") == "already_attempted":
                break
        self.fail(f"autonomous goal did not finish: {steps[-1] if steps else None}")

    def test_property_goal_automatically_operations_constructs_and_accepts(self):
        self.core.knowledge_dir = self.root / "absent-knowledge"
        s = self.submit()
        a, steps = self.finish(s)
        self.assertEqual(
            self.core.inspect({"ref": a["state_ref"]})["research_overview"][
                "autonomous"
            ]["root_status"],
            "answered",
        )
        methods = [
            self.core.inspect({"ref": r})["content"]["outcome"]["reason"]
            for step in steps
            for r in step["evidence_refs"]
        ]
        self.assertIn("goal_operationalized", methods)
        self.assertTrue(any(x == "constructed_candidate" for x in methods))
        self.assertEqual(len(a["result_refs"]), 1)

    def test_linear_equation_resolves_goal_parameter_and_preserves_unique_only(self):
        s = self.submit("autonomous_equation_clamp")
        a, steps = self.finish(s)
        records = [
            self.core.inspect({"ref": r})["content"]
            for x in steps
            for r in x["evidence_refs"]
        ]
        operational = next(r for r in records if r.get("target", {}).get("equations"))
        self.assertEqual(operational["target"]["parameters"]["hi"], "7")
        self.assertTrue(
            any(
                x.get("role") == "parameter_equation"
                for x in operational["method_results"]
            )
        )

    def test_mmt_knowledge_addition_discovers_two_component_path(self):
        isolated = self.root / "knowledge-components"
        shutil.copytree(ROOT / "examples/autonomous", isolated)
        (isolated / "META-INF/MANIFEST.MF").write_text(
            "id: Noema/knowledge\ncontent-base: http://noema.local/autonomous\ndependencies: Noema/core,MMT/urtheories\n"
        )
        (isolated / "source/properties.mmt").unlink()
        self.core.knowledge_dir = isolated

        class CompositionOnly(AutonomousResearchMethod):
            def ready(self, request):
                return super().ready(request) and request.contents["spec"].get(
                    "route_kind"
                ) not in ("construct", "conditions")

        self.core.methods = (CompositionOnly(),)
        s = self.submit("autonomous_clamp")
        a, steps = self.finish(s)
        records = [
            self.core.inspect({"ref": r})["content"]
            for x in steps
            for r in x["evidence_refs"]
        ]
        self.assertTrue(any(r.get("progress", {}).get("layer") for r in records))
        graph = next(
            c["graph"]
            for x in steps
            for ref in x["result_refs"]
            if (c := self.core.inspect({"ref": ref})["content"]).get("assessment")
            == "supported"
            and c.get("graph")
        )
        self.assertGreaterEqual(len(graph["nodes"]), 2)
        self.assertEqual(
            self.core.inspect({"ref": a["state_ref"]})["research_overview"][
                "autonomous"
            ]["root_status"],
            "answered",
        )

    def component_archive(self):
        directory = self.root / "components"
        shutil.copytree(ROOT / "examples/autonomous", directory)
        (directory / "META-INF/MANIFEST.MF").write_text(
            "id: Noema/knowledge\ncontent-base: http://noema.local/autonomous\ndependencies: Noema/core,MMT/urtheories\n"
        )
        (directory / "source/properties.mmt").unlink()
        self.core.knowledge_dir = directory
        return directory

    def composition_only(self):
        class CompositionOnly(AutonomousResearchMethod):
            def ready(self, request):
                return super().ready(request) and request.contents["spec"].get(
                    "route_kind"
                ) not in ("construct", "conditions")

        self.core.methods = (CompositionOnly(),)

    def test_recipe_replay_and_stage_four_use_of_autonomous_result(self):
        self.component_archive()
        self.composition_only()
        first, steps = self.finish(self.submit())
        summary = self.core.inspect({"ref": first["state_ref"]})["research_overview"][
            "autonomous"
        ]
        self.assertTrue(summary["recipe_refs"])
        req = json.loads((ROOT / "examples/autonomous_clamp.json").read_text())
        req["autonomous"]["parameters"] = {"lo": "4", "hi": "9"}
        second, new_steps = self.finish(
            self.core.submit(req, base_dir=ROOT / "examples")
        )
        records = [
            self.core.inspect({"ref": r})["content"]
            for s in new_steps
            for r in s["evidence_refs"]
        ]
        self.assertTrue(
            any(
                r["outcome"]["reason"] == "recipe_replayed_with_new_judgment"
                for r in records
            ),
            [r["outcome"] for r in records],
        )
        self.assertNotEqual(first["judgment_refs"], second["judgment_refs"])
        shutil.rmtree(self.core.knowledge_dir)
        self.core.methods = (AdoptionMethod(),)
        old = json.loads((ROOT / "examples/native_adopt_clamp.json").read_text())
        submitted = self.core.submit(old, base_dir=ROOT / "examples")
        for _ in range(16):
            adopted = self.advance(submitted)
            if not adopted["open_problem_refs"]:
                break
        self.assertFalse(adopted["open_problem_refs"], adopted)
        self.assertTrue(adopted["judgment_refs"])

    def test_complementary_branch_is_constructed_without_shrinking_root_domain(self):
        directory = self.component_archive()
        p = directory / "source/components.mmt"
        p.write_text("""namespace http://noema.local/autonomous❚
import core http://noema.local/arith❚
theory Identity : http://cds.omdoc.org/urtheories?LF =
 include core?Ints_Core ❙
 pre : Int ⟶ Bool ❘ = [a : Int] true ❙
 post : Int ⟶ Int ⟶ Bool ❘ = [a : Int, b : Int] int_eq b a ❙
 body : Int ⟶ Int ❘ = [a : Int] a ❘
 tag http://noema.local/discovery?Contract?integer_function ❘
 link http://noema.local/discovery?Contract?precondition http://noema.local/autonomous?Identity?pre ❘
 link http://noema.local/discovery?Contract?postcondition http://noema.local/autonomous?Identity?post ❙
❚
""")

        class WithoutDirect(AutonomousResearchMethod):
            def ready(self, r):
                return (
                    super().ready(r)
                    and r.contents["spec"].get("route_kind") != "construct"
                )

        self.core.methods = (WithoutDirect(),)
        result, steps = self.finish(self.submit("autonomous_absolute"))
        records = [
            self.core.inspect({"ref": r})["content"]
            for s in steps
            for r in s["evidence_refs"]
        ]
        self.assertTrue(
            any(
                r["outcome"]["reason"]
                in (
                    "complementary_branch_constructed",
                    "complementary_branches_cover_target",
                )
                for r in records
            )
        )
        accepted = self.core.inspect({"ref": result["result_refs"][0]})["content"]
        self.assertEqual(accepted["autonomous_contract"]["target"]["domain"], "true")

    def test_worker_failure_retry_and_restart_preserve_target_and_candidate(self):
        s = self.submit()
        with patch(
            "kernal.semantic_session.MMTWorkerClient",
            side_effect=OSError("injected worker failure"),
        ):
            failed = self.advance(s)
        self.assertEqual(failed["method_outcome"]["operation_status"], "failed")
        repeated = self.advance(s)
        self.assertFalse(repeated["attempt_refs"])
        retried = self.core.advance(
            {
                "study_ref": s["study_ref"],
                "budget": {**BUDGET, "method_timeout_ms": 21000},
            }
        )
        self.assertEqual(
            retried["method_outcome"]["reason"], "goal_operationalized",
            [
                self.core.inspect({"ref": ref})["content"].get("diagnostics")
                for ref in retried["evidence_refs"]
            ],
        )
        self.core.close()
        self.core = ResearchCore(
            self.root / "db",
            methods=(AutonomousResearchMethod(),),
            knowledge_dir=self.knowledge,
        )
        self.addCleanup(self.core.close)
        completed, _ = self.finish(s)
        self.assertEqual(completed["method_outcome"]["contribution"], "answered")

    def test_transaction_rollback_does_not_advance_route_or_lose_retry(self):
        s = self.submit()
        self.advance(s)
        old = self.core.inspect({"ref": s["study_ref"]})["state_ref"]
        with patch.object(
            self.core,
            "_put_relation",
            side_effect=ResearchError("injected transaction failure"),
        ):
            with self.assertRaises(ResearchError):
                self.advance(s)
        self.assertEqual(self.core.inspect({"ref": s["study_ref"]})["state_ref"], old)
        retried = self.advance(s)
        self.assertTrue(retried["attempt_refs"])

    def test_readonly_inspect_never_scans_sources_or_calls_worker(self):
        s = self.submit()
        first = self.advance(s)
        with (
            patch(
                "kernal.semantic_session.MMTWorkerClient",
                side_effect=AssertionError("must not execute"),
            ),
            patch(
                "kernal.knowledge_query.author_snapshot",
                side_effect=AssertionError("must not scan"),
            ),
        ):
            viewed = self.core.inspect({"ref": first["state_ref"]})
        self.assertEqual(
            viewed["research_overview"]["autonomous"]["root_status"], "open"
        )

    def test_unknown_composition_does_not_starve_another_route(self):
        s = self.submit()
        with patch(
            "kernal.autonomous_method.synthesize_graph",
            return_value=(None, {"result": "unknown"}),
        ):
            final, steps = self.finish(s)
        reasons = [x.get("method_outcome", {}).get("reason") for x in steps]
        self.assertIn("search_unknown", reasons)
        self.assertIn("constructed_candidate", reasons)
        self.assertEqual(final["method_outcome"]["contribution"], "answered")

    def test_formal_proof_only_does_not_accept_method_support(self):
        req = json.loads((ROOT / "examples/autonomous_absolute.json").read_text())
        req["goal"]["acceptable_evidence"] = ["formal_proof"]
        s = self.core.submit(req, base_dir=ROOT / "examples")
        result = self.core.run(
            {
                "study_ref": s["study_ref"],
                "budget": {"max_method_calls": 6, "total_timeout_ms": 60000},
            }
        )
        self.assertEqual(result["root_status"], "open")
        self.assertFalse(result["accepted_result_refs"])

    def test_dag_validation_rejects_cycles_and_allows_shared_intermediate(self):
        from kernal.composition import validate_graph

        providers = {"f": {"arity": 1}, "g": {"arity": 2}}
        shared = {
            "nodes": [
                {
                    "id": "n0",
                    "provider": "f",
                    "arguments": [
                        {"variables": ["x"], "coefficients": ["1"], "offset": "0"}
                    ],
                },
                {
                    "id": "n1",
                    "provider": "g",
                    "arguments": [
                        {"variables": ["n0"], "coefficients": ["1"], "offset": "0"},
                        {"variables": ["n0"], "coefficients": ["1"], "offset": "0"},
                    ],
                },
            ],
            "output": {"variable": "n1", "coefficient": "1", "offset": "0"},
        }
        validate_graph(shared, providers, ["x"])
        cyclic = json.loads(json.dumps(shared))
        cyclic["nodes"][0]["arguments"][0]["variables"] = ["n0"]
        with self.assertRaisesRegex(ResearchError, "cyclic"):
            validate_graph(cyclic, providers, ["x"])

    def test_new_property_and_refinement_rule_work_without_core_changes(self):
        self.component_archive()
        source = self.core.knowledge_dir / "source/new_goal.mmt"
        source.write_text("""namespace http://noema.local/newgoal❚
import core http://noema.local/arith❚
theory Tariff : http://cds.omdoc.org/urtheories?LF =
 include core?Ints_Core ❙
 charge : Int ⟶ Int ⟶ Bool ❘ = [units : Int, amount : Int] int_eq amount (int_add (int_mul 2 units) 3) ❙
 explicit : Int ⟶ Int ⟶ Bool ❘ = [count : Int, cost : Int] int_eq cost (int_add 3 (int_add count count)) ❙
 refine : Bool ❘ = true ❘
 tag http://noema.local/research?Contract?refinement_rule ❘
 link http://noema.local/research?Contract?conclusion http://noema.local/newgoal?Tariff?charge ❘
 link http://noema.local/research?Contract?premise http://noema.local/newgoal?Tariff?explicit ❙
❚
""")
        req = json.loads((ROOT / "examples/autonomous_absolute.json").read_text())
        req["autonomous"]["properties"] = [
            {
                "ref": "http://noema.local/newgoal?Tariff?charge",
                "arguments": ["x", "result"],
            }
        ]
        submitted = self.core.submit(req, base_dir=ROOT / "examples")
        first = self.advance(submitted)
        record = self.core.inspect({"ref": first["evidence_refs"][0]})["content"]
        self.assertEqual(
            record["target"]["refinements"][0]["assessment"], "established"
        )
        self.assertNotEqual(record["target"]["post"], record["target"]["root_post"])
        result, steps = self.finish(submitted)
        self.assertEqual(result["method_outcome"]["contribution"], "answered")

    def test_invalid_refinement_and_conflicting_properties_do_not_gain_support(self):
        self.component_archive()
        source = self.core.knowledge_dir / "source/bad_rule.mmt"
        source.write_text("""namespace http://noema.local/newgoal❚
import core http://noema.local/arith❚
theory Wrong : http://cds.omdoc.org/urtheories?LF =
 include core?Ints_Core ❙
 wanted : Int ⟶ Int ⟶ Bool ❘ = [x : Int, y : Int] int_eq y x ❙
 wrong : Int ⟶ Int ⟶ Bool ❘ = [x : Int, y : Int] int_eq y (int_add x 1) ❙
 refine : Bool ❘ = true ❘
 tag http://noema.local/research?Contract?refinement_rule ❘
 link http://noema.local/research?Contract?conclusion http://noema.local/newgoal?Wrong?wanted ❘
 link http://noema.local/research?Contract?premise http://noema.local/newgoal?Wrong?wrong ❙
❚
""")
        req = json.loads((ROOT / "examples/autonomous_absolute.json").read_text())
        req["autonomous"]["properties"] = [
            {
                "ref": "http://noema.local/newgoal?Wrong?" + name,
                "arguments": ["x", "result"],
            }
            for name in ("wanted", "wrong")
        ]
        submitted = self.core.submit(req, base_dir=ROOT / "examples")
        result = self.advance(submitted)
        record = self.core.inspect({"ref": result["evidence_refs"][0]})["content"]
        self.assertEqual(record["target"]["refinements"][0]["assessment"], "unknown")
        self.assertEqual(record["target"]["obligations"]["consistency"], "unknown")
        self.assertEqual(result["method_outcome"]["contribution"], "inconclusive")

    def test_recipe_local_repair_preserves_other_nodes(self):
        from test_autonomous_semantics import arg, component, target

        from kernal.autonomous_method import AutonomousResearchMethod
        from kernal.methods import MethodRequest
        from kernal.recipes import make_recipe
        from kernal.state import Ref

        old_component = component("old", 1, "s0")
        old_component["source"] = {"query": {"function_ref": "http://old?T?body"}}
        first = component("first", 1, ["+", "s0", "1"])
        first["source"] = {"query": {"function_ref": "http://known?T?first"}}
        replacement = component("replacement", 1, ["+", "s0", "2"])
        replacement["source"] = {"query": {"function_ref": "http://new?T?replacement"}}
        graph = {
            "schema": 1,
            "nodes": [
                {"id": "n0", "provider": "first", "arguments": [arg(["x"], ["1"])]},
                {"id": "n1", "provider": "old", "arguments": [arg(["n0"], ["1"])]},
            ],
            "output": {"variable": "n1", "coefficient": "1", "offset": "0"},
        }
        goal = {
            **target(["=", "answer", ["+", "x", "3"]]),
            "signature": "repair",
            "parameters": {},
        }
        recipe = make_recipe(
            graph,
            {"first": first, "old": old_component},
            goal,
            [{"role": "node_applicability", "query": "original justification"}],
        )
        request = MethodRequest(
            Ref("problem", 1),
            "autonomous_research_v1",
            {},
            {
                "research": {
                    "recipes": [
                        {"ref": {"id": "recipe", "revision": 1}, "content": recipe}
                    ]
                }
            },
            (),
            (),
            (),
            {},
            {},
            10000,
        )

        class Session:
            def remaining(self):
                return 10000

        progress = {}
        method = AutonomousResearchMethod()
        record = {"method_results": []}
        result = None
        for _ in range(6):
            result, reason = method._replay(
                Session(),
                request,
                {"first": first, "replacement": replacement},
                goal,
                progress,
                record,
                [],
            )
            if result:
                break
        self.assertEqual(reason, "recipe_locally_repaired")
        self.assertEqual(result["graph"]["nodes"][0], graph["nodes"][0])
        self.assertEqual(result["graph"]["nodes"][1]["provider"], "replacement")
        self.assertEqual(record["replay"]["repaired_node"], "n1")

    def test_recipe_rebinding_keeps_reasons_and_rechecks_new_parameters(self):
        from kernal.recipes import make_recipe, rebind

        graph = {
            "schema": 1,
            "nodes": [
                {
                    "id": "n0",
                    "provider": "p",
                    "arguments": [
                        {"variables": ["x"], "coefficients": ["1"], "offset": "3"}
                    ],
                }
            ],
            "output": {"variable": "n0", "coefficient": "1", "offset": "0"},
        }
        target = {
            "names": ["x"],
            "domain": "true",
            "post": "true",
            "parameters": {"low": "3"},
            "signature": "same",
        }
        recipe = make_recipe(
            graph,
            {"p": {"arity": 1}},
            target,
            [{"reason": "source domain covers target"}],
        )
        changed = {**target, "parameters": {"low": "4"}}
        self.assertEqual(
            rebind(recipe, changed)["nodes"][0]["arguments"][0]["offset"], "4"
        )
        self.assertTrue(recipe["reasons"])
        self.assertEqual(recipe["basis_type"], "method_support")

    def test_old_query_entrypoint_and_v3_workspace_remain_available(self):
        old = json.loads((ROOT / "examples/native_clamp.json").read_text())
        submitted = self.core.submit(old, base_dir=ROOT / "examples")
        a = self.advance(submitted)
        self.assertTrue(a["result_refs"])
        version = self.core.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, 3)

    def test_cli_automatic_run_returns_budget_stop_and_root_summary(self):
        s = self.submit()
        result = self.core.run(
            {
                "study_ref": s["study_ref"],
                "budget": {
                    "max_method_calls": 1,
                    "method_timeout_ms": 20000,
                    "total_timeout_ms": 20000,
                },
            }
        )
        self.assertIn(result["stop_reason"], ("incomplete", "answered"))
        self.assertIn(result["root_status"], ("open", "answered"))
        self.assertEqual(result["budget"]["max_method_calls"], 1)

    def test_autonomous_entry_rejects_mathematical_json_ast_and_provider_hints(self):
        req = json.loads((ROOT / "examples/autonomous_clamp.json").read_text())
        req["autonomous"]["provider_ref"] = "http://x?y?z"
        with self.assertRaisesRegex(ResearchError, "provider or route hints"):
            self.core.submit(req, base_dir=ROOT / "examples")


if __name__ == "__main__":
    unittest.main()
