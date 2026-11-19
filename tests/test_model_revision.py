"""Public research contracts using real MMT sessions and exact numerical methods."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kernal.quantity_method import QuantityResearchMethod
from kernal.revision_method import ModelRevisionMethod
from kernal.revision_methods import QuantityTaskMethod, AffineEstimationMethod, ResidualFeasibilityMethod
from kernal.state import ResearchCore, ResearchError, Ref

from test_quantity_research import TYPES, MODELS, T

METHODS = (ModelRevisionMethod(), QuantityTaskMethod(), AffineEstimationMethod(), ResidualFeasibilityMethod(), QuantityResearchMethod())
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}


class RevisionCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="noema-revision-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "archive"
        (self.archive / "source").mkdir(parents=True)
        (self.archive / "META-INF").mkdir()
        (self.archive / "META-INF/MANIFEST.MF").write_text(
            "id: Noema/quantity-integration\ncontent-base: http://noema.local/quantity-integration\n"
            "dependencies: Noema/core,MMT/urtheories\n")
        (self.archive / "source/types.mmt").write_text(TYPES)
        (self.archive / "source/models.mmt").write_text(MODELS)
        self.core = self.open_core()
        self.addCleanup(lambda: self.core.close())

    def open_core(self, readonly=False):
        return ResearchCore(self.root / "db", methods=METHODS, knowledge_dir=self.root / "no-author", readonly=readonly)

    def batch(self, name, use, points, **changes):
        path = self.root / (name + ".csv")
        path.write_text("id,x,y\n" + "".join(f"{name}-{i},{x},{y}\n" for i, (x, y) in enumerate(points)))
        return {"batch_id": name, "path": str(path), "input_port": T + "celsius_point",
                "output_port": T + "celsius_point", "subject": T + "sensor", "environment": T + "lab",
                "origin": "synthetic", "source": "Specified arithmetic fixture, not a measured sensor.",
                "used_for_model_building": use == "development", "reference_uncertainty": "negligible",
                "reference_uncertainty_basis": "The fixture input coordinates are stipulated exact.", **changes}

    def request(self, *, provider=True, development=None, final=None, tolerance="0.01", domain=None):
        if development is None:
            development = [self.batch("dev", "development", [(0, 1), (1, 3), (2, 5)])]
        if final is None:
            final = [self.batch("final", "final_validation", [("1/2", 2), ("3/2", 4)])]
        return {"goal": {"question": "Develop and evaluate a forward affine response model.",
                         "interpretation_basis": "The structured ports, domain and finite evaluation requirements define this target."},
                "context": {"object": "illustrative sensor", "environment": "laboratory"},
                "quantity": {"input_port": T + "celsius_point", "output_port": T + "celsius_point",
                    "subject": T + "sensor", "environment": T + "lab", "domain": domain or ["0", "2"],
                    "claim": "sample_agreement", "validation": {"tolerance": tolerance},
                    "archives": [{"path": str(self.archive), "sources": ["source/types.mmt"] + (["source/models.mmt"] if provider else [])}],
                    "development": development, "final_validation": final}}

    def advance(self, study, timeout=20000):
        return self.core.advance({"study_ref": study["study_ref"], "budget": {**BUDGET, "method_timeout_ms": timeout}})

    def run_study(self, study, calls=40):
        return self.core.run({"study_ref": study["study_ref"],
            "budget": {"max_method_calls": calls, "method_timeout_ms": 20000, "total_timeout_ms": 180000}})

    def view(self, study):
        return self.core.inspect({"ref": study["study_ref"]})["research_overview"]["model_revision"]

    def tasks(self, study):
        from kernal.research_tasks import task_views, root_problem
        _, state, members = self.core._study(study["study_ref"])
        return task_views(self.core, state, root_problem(self.core, state, members))

    def result_model(self, result):
        return self.core.inspect({"ref": result["accepted_result_refs"][0]})["content"]


class ModelRevisionTests(RevisionCase):
    def test_failed_existing_model_drives_estimation_independent_evaluation_and_acceptance(self):
        s = self.core.submit(self.request())
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        model = self.result_model(result)
        self.assertEqual((model["model"]["slope"], model["model"]["intercept"]), ("2", "1"))
        tasks = self.tasks(s)
        diagnosis = next(t for t in tasks if t["operation"] == "diagnose_model")
        self.assertEqual(diagnosis["status"], "answered")
        self.assertEqual(diagnosis["results"][0]["content"]["assessment"], "counterexample")
        self.assertIn("accept_revision", [t["operation"] for t in tasks])
        self.assertEqual(model["reuse_contract"]["parameter_uncertainty"], "not_evaluated")
        self.assertEqual(len(model["reuse_contract"]["evaluation_uses"]), 1)

    def test_no_provider_can_form_new_native_model(self):
        s = self.core.submit(self.request(provider=False))
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        self.assertFalse(any(t["operation"] == "diagnose_model" for t in self.tasks(s)))
        self.assertTrue(self.result_model(result)["reuse_contract"]["files"])

    def test_qualified_existing_model_skips_estimation(self):
        dev = [self.batch("dev", "development", [(0, "0.1"), (1, "1.1"), (2, "2.1")])]
        final = [self.batch("final", "final_validation", [("0.5", "0.6")])]
        s = self.core.submit(self.request(development=dev, final=final))
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        self.assertFalse(any(t["operation"] in {"estimate_affine", "residual_feasibility"} for t in self.tasks(s)))

    def test_criterion_mismatch_opens_residual_feasibility_route(self):
        points = [(0, 0), (1, 0), (2, 3)]
        s = self.core.submit(self.request(provider=False, tolerance="4/5",
            development=[self.batch("dev", "development", points)],
            final=[self.batch("final", "final_validation", points)]))
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        tasks = self.tasks(s)
        self.assertTrue(any(t["operation"] == "residual_feasibility" for t in tasks))
        materialized = [t["results"][0]["content"]["value"] for t in tasks if t["operation"] == "materialize_model"]
        self.assertTrue(any(x["development_check"]["assessment"] == "counterexample" for x in materialized))

    def test_given_precision_selects_wls_without_exposing_holdout_to_estimator(self):
        dev = self.batch("dev", "development", [(0, 0), (1, 1), (2, 3)],
            precision={"relative_variance": {"dev-0": "1", "dev-1": "1", "dev-2": "1/4"},
                       "scale": "common fixture response-variance scale", "basis": "Specified relative precision."})
        final = self.batch("final", "final_validation", [("1/2", "25/42"), ("3/2", "13/6")])
        s = self.core.submit(self.request(provider=False, development=[dev], final=[final], tolerance="1/2"))
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        m = self.result_model(result)["model"]
        self.assertEqual((m["slope"], m["intercept"]), ("11/7", "-4/21"))
        task = next(t for t in self.tasks(s) if t["operation"] == "estimate_affine")
        final_ref = next(b["material_ref"] for b in self.view(s)["materials"] if b["use"] == "final_validation")
        self.assertNotIn(final_ref, task["method_input"]["refs"].values())
        serialized = json.dumps(task["record"]["content"]["input_refs"])
        self.assertNotIn(final_ref["id"], serialized)

    def test_missing_material_supplement_is_same_root_and_idempotent(self):
        s = self.core.submit(self.request(provider=False, development=[], final=[]))
        before = self.view(s)["root_problem_ref"]
        self.assertEqual(self.run_study(s)["stop_reason"], "waiting_for_development_material")
        dev = self.batch("dev", "development", [(0, 1), (1, 3), (2, 5)])
        request = {"study_ref": s["study_ref"], "supplement": {"development": [dev]}}
        added = self.core.submit(request)
        self.assertEqual(self.core.submit(request)["state_ref"], added["state_ref"])
        self.assertEqual(self.run_study(s)["stop_reason"], "waiting_for_fresh_validation")
        final = self.batch("final", "final_validation", [(1, 3)])
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"final_validation": [final]}})
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        self.assertEqual(self.view(s)["root_problem_ref"], before)

    def test_sources_and_materials_are_frozen(self):
        q = self.request(provider=False)
        s = self.core.submit(q)
        for key in ("development", "final_validation"):
            Path(q["quantity"][key][0]["path"]).write_text("id,x,y\nchanged,0,999\n")
        (self.archive / "source/types.mmt").write_text("changed invalid archive")
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))

    def test_no_extrapolation_and_reference_uncertainty_remain_obligations(self):
        for mode in ("span", "reference", "precision"):
            q = self.request(provider=False)
            if mode == "span":
                q["quantity"]["domain"] = ["0", "3"]
            elif mode == "reference":
                q["quantity"]["development"][0]["reference_uncertainty"] = "unknown"
            else:
                q["quantity"]["development"][0]["precision"] = {"relative_variance": {"dev-0": "1"},
                    "scale": "common", "basis": "Partial precision information."}
            s = self.core.submit(q)
            result = self.run_study(s)
            self.assertEqual(result["root_status"], "open")
            self.assertTrue(result["open_obligation_refs"])
            self.assertFalse(any(t["operation"] in {"estimate_affine", "evaluate_holdout"} for t in self.tasks(s)))

    def test_final_material_reused_for_development_is_not_a_fresh_holdout(self):
        q = self.request(provider=False)
        q["quantity"]["final_validation"][0]["path"] = q["quantity"]["development"][0]["path"]
        s = self.core.submit(q)
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "open")
        self.assertFalse(any(t["operation"] == "evaluate_holdout" for t in self.tasks(s)))

    def test_synthetic_data_cannot_answer_measured_evidence_requirement(self):
        q = self.request(provider=False)
        q["quantity"]["validation"]["require_measured"] = True
        s = self.core.submit(q)
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "open")
        self.assertFalse(result["accepted_result_refs"])

    def test_snapshot_and_transaction_failure_do_not_publish_half_input(self):
        q = self.request()
        with patch.object(self.core, "_put_relation", side_effect=ResearchError("injected save failure")):
            with self.assertRaises(ResearchError):
                self.core.submit(q)
        self.assertEqual(self.core.db.execute("SELECT count(*) FROM studies").fetchone()[0], 0)
        original = self.core._material
        def mutate(item, *args):
            Path(item["path"]).write_text("id,x,y\nrace,0,0\n")
            return original(item, *args)
        with patch.object(self.core, "_material", side_effect=mutate):
            with self.assertRaisesRegex(ResearchError, "changed while freezing"):
                self.core.submit(q)
        self.assertEqual(self.core.db.execute("SELECT count(*) FROM studies").fetchone()[0], 0)

    def test_public_input_cannot_supply_methods_or_change_target_in_supplement(self):
        q = self.request()
        q["quantity"]["method"] = "least_squares"
        with self.assertRaises(ResearchError):
            self.core.submit(q)
        s = self.core.submit(self.request(development=[], final=[]))
        with self.assertRaises(ResearchError):
            self.core.submit({"study_ref": s["study_ref"], "goal": {"question": "weakened"}, "supplement": {"development": []}})
        dev = self.batch("dev", "development", [(0, 1), (2, 5)])
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"development": [dev]}})
        Path(dev["path"]).write_text("id,x,y\nchanged,0,0\n")
        with self.assertRaisesRegex(ResearchError, "batch_id"):
            self.core.submit({"study_ref": s["study_ref"], "supplement": {"development": [dev]}})

    def test_multiple_rounds_preserve_old_requirements_and_need_fresh_validation(self):
        q = self.request(provider=False, tolerance="3/5",
            development=[self.batch("dev", "development", [(0, 0), (2, 2)])],
            final=[self.batch("old-final", "final_validation", [(1, "27/10")])])
        s = self.core.submit(q)
        root_ref = self.view(s)["root_problem_ref"]
        self.assertEqual(self.run_study(s)["root_status"], "open")
        more = self.batch("new-dev", "development", [(1, "27/10")] * 5)
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"development": [more]}})
        pending = self.run_study(s)
        self.assertEqual(pending["root_status"], "open", self.view(s))
        self.assertEqual(pending["stop_reason"], "waiting_for_fresh_validation", self.view(s))
        fresh = self.batch("new-final", "final_validation", [(1, "27/10")])
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"final_validation": [fresh]}})
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", self.view(s))
        self.assertEqual(self.view(s)["root_problem_ref"], root_ref)
        model = self.result_model(result)
        self.assertEqual(len(model["revision_evidence"]["required_batches"]), 2)
        self.assertIn("old-final-0", model["reuse_contract"]["training_observation_ids"])
        self.assertNotIn("new-final-0", model["reuse_contract"]["training_observation_ids"])
        # Development mismatch is disclosed; it was not silently added as a
        # requirement to the original finite final-material target.
        self.assertTrue(any(t["operation"] == "materialize_model" and t["results"]
            and t["results"][0]["content"]["value"].get("development_check", {}).get("assessment") == "counterexample"
            for t in self.tasks(s)))

    def test_easy_new_final_data_cannot_erase_previous_counterexample(self):
        q = self.request(provider=False, tolerance="1/10",
            development=[self.batch("dev", "development", [(0, 0), (2, 2)])],
            final=[self.batch("old-final", "final_validation", [(1, 4)])])
        s = self.core.submit(q)
        self.assertEqual(self.run_study(s)["root_status"], "open")
        easy = self.batch("easy-final", "final_validation", [(1, 1)])
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"final_validation": [easy]}})
        self.assertEqual(self.run_study(s)["root_status"], "open")

    def test_task_execution_failure_recovers_with_more_budget_and_restart(self):
        s = self.core.submit(self.request(provider=False))
        self.advance(s)
        with patch("kernal.revision_methods.SemanticSession.__enter__", side_effect=OSError("injected worker failure")):
            failed = self.advance(s)
        self.assertEqual(failed["method_outcome"]["operation_status"], "failed")
        self.run_study(s)
        self.assertFalse(self.advance(s)["attempt_refs"])
        retried = self.advance(s, 21000)
        self.assertEqual(retried["method_outcome"]["reason"], "development_interpreted")
        self.core.close()
        self.core = self.open_core()
        self.assertEqual(self.run_study(s)["root_status"], "answered", self.view(s))

    def test_task_save_failure_does_not_commit_completion_or_retry_cursor(self):
        s = self.core.submit(self.request(provider=False))
        self.advance(s)
        before = self.core.inspect({"ref": s["study_ref"]})["state_ref"]
        with patch.object(self.core, "_put_relation", side_effect=ResearchError("injected task save failure")):
            with self.assertRaises(ResearchError):
                self.advance(s)
        self.assertEqual(self.core.inspect({"ref": s["study_ref"]})["state_ref"], before)
        self.assertEqual(self.tasks(s)[0]["status"], "open")
        self.assertEqual(self.advance(s)["method_outcome"]["contribution"], "task_completed")

    def test_readonly_summary_does_not_scan_sources_or_execute_methods(self):
        s = self.core.submit(self.request(provider=False))
        self.advance(s)
        with self.open_core(readonly=True) as reader:
            with (patch("kernal.semantic_session.MMTWorkerClient", side_effect=AssertionError("worker during inspect")),
                  patch("kernal.quantity_context.prepare", side_effect=AssertionError("scan during inspect"))):
                view = reader.inspect({"ref": s["study_ref"]})["research_overview"]["model_revision"]
        self.assertEqual(view["root_status"], "open")
        self.assertEqual(view["routes"][0]["operation"], "prepare_development")

    def test_historical_adoption_preserves_estimation_provenance_and_conditional_uncertainty(self):
        first = self.run_study(self.core.submit(self.request(provider=False)))
        self.assertEqual(first["root_status"], "answered")
        legacy = self.request(provider=False)
        q = legacy["quantity"]
        for field in ("development", "final_validation", "validation"):
            q.pop(field)
        q.update(claim="model_analysis", domain=["1/2", "3/2"], uncertainty={
            "means": ["1", "0"], "covariance": [["1/16", "0"], ["0", "0"]],
            "input_support": ["1/2", "3/2"], "support_basis": "Stipulated bounded example input.",
            "source": "Given finite moments; not a total measurement-uncertainty statement."})
        unknown = self.run_study(self.core.submit(legacy))
        self.assertEqual(unknown["root_status"], "open")
        q["uncertainty"]["coefficient_treatment"] = "fixed_estimates"
        conditional = self.run_study(self.core.submit(legacy))
        self.assertEqual(conditional["root_status"], "answered")
        model = self.result_model(conditional)
        self.assertEqual(model["reuse_contract"]["parameter_origin"], "estimated")
        self.assertEqual(model["reuse_contract"]["parameter_uncertainty"], "not_evaluated")
        self.assertIn("dev-0", model["reuse_contract"]["training_observation_ids"])
        q["uncertainty"]["coefficient_treatment"] = "total_measurement"
        self.assertEqual(self.run_study(self.core.submit(legacy))["root_status"], "open")

    def test_formal_proof_or_uninterpreted_goal_cannot_be_answered(self):
        for case in ("proof", "interpretation", "extra"):
            q = self.request(provider=False)
            if case == "proof":
                q["goal"]["acceptable_evidence"] = ["formal_proof"]
            elif case == "interpretation":
                q["goal"].pop("interpretation_basis")
            else:
                q["goal"]["restrictions"] = ["also certify physical reliability"]
            s = self.core.submit(q)
            self.assertEqual(self.run_study(s)["root_status"], "open", self.view(s))

    def test_duplicate_observation_id_with_changed_values_is_not_silently_replaced(self):
        q = self.request(provider=False)
        other = self.batch("other", "development", [(0, 99)])
        Path(other["path"]).write_text("id,x,y\ndev-0,0,99\n")
        q["quantity"]["development"].append(other)
        s = self.core.submit(q)
        self.assertEqual(self.run_study(s)["root_status"], "open")
        kinds = [o["kind"] for o in self.view(s)["obligations"]]
        self.assertIn("development_observation_identity_conflict", kinds)


if __name__ == "__main__":
    unittest.main()
