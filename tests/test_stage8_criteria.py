"""Quantity planning through the public Core, including the stage-seven acceptance path."""

from unittest.mock import patch

from kernal.methods import PlanningOperation
from kernal.planning import validate_generation
from kernal.quantity_math import parse_exact
from kernal.revision_method import ModelRevisionMethod
from kernal.revision_methods import QuantityTaskMethod, TaskMethod

from test_model_revision import RevisionCase


class CriterionPlanningTests(RevisionCase):
    def test_missing_development_publishes_an_open_plan_without_reading_material(self):
        s = self.core.submit(self.request(provider=False, development=[], final=[]))
        with patch("kernal.semantic_session.MMTWorkerClient", side_effect=AssertionError("unexpected worker")):
            result = self.run_study(s)
            plans = self.view(s)["plan_generations"]
        self.assertEqual(result["root_status"], "open")
        self.assertEqual(result["stop_reason"], "waiting_for_development_material")
        self.assertEqual(result["research"]["plan_generations"], plans)
        self.assertEqual(len(plans), 1)
        validate_generation(plans[0])
        self.assertEqual(plans[0]["candidates"], [])
        self.assertEqual(plans[0]["open_obligations"][0]["kind"], "development_material_required")
        fit_nodes = [n for n in plans[0]["nodes"] if "affine_fit" in n.get("produces", [])]
        self.assertCountEqual([n["handles_obligations"] for n in fit_nodes],
                              [["development_square_loss"], ["development_max_abs_residual"]])

    def test_registration_selects_by_contribution_inputs_and_criterion_and_pins_provider(self):
        class Probe(TaskMethod):
            operations = ("propose",)

            def __init__(self, name, handles, needs, produces):
                self.method_id = name
                self.planning_operations = (PlanningOperation("propose", (handles,), needs, (produces,)),)
                self.calls = []

            def execute(self, request, record, deadline):
                self.calls.append((set(request.refs), dict(request.material_paths)))
                return "unknown", "finite_fit_undecided", {}

        probes = [
            Probe("other-result", "development_square_loss", ("development",), "diagnosis"),
            Probe("other-criterion", "probability_coverage", ("development",), "affine_fit"),
            Probe("needs-final", "development_square_loss", ("development", "holdout"), "affine_fit"),
            Probe("square-probe", "development_square_loss", ("development",), "affine_fit"),
            Probe("residual-probe", "development_max_abs_residual", ("development",), "affine_fit"),
        ]
        # Isolate registry/dispatch. Neither of these fixture tasks starts MMT.
        self.core.methods = (ModelRevisionMethod(), QuantityTaskMethod(), *probes)
        s = self.core.submit(self.request(provider=False))
        with (patch.object(QuantityTaskMethod, "_prepare_development", return_value=("supported", "fixture", {})),
              patch.object(QuantityTaskMethod, "_discover_models", return_value=(
                  "supported", "fixture", {"candidates": [], "complete": True})),
              patch("kernal.semantic_session.MMTWorkerClient", side_effect=AssertionError("unexpected worker"))):
            result = self.run_study(s)
        self.assertEqual([len(probe.calls) for probe in probes], [0, 0, 0, 1, 1])
        for probe in probes[-2:]:
            self.assertEqual(probe.calls, [({"spec", "input", "development", "interpretation"}, {})])
        self.assertEqual(result["root_status"], "open")
        self.assertFalse(result["accepted_result_refs"])
        last = result["research"]["plan_generations"][-1]
        self.assertEqual(last["evaluations"], [])
        self.assertEqual({n["method_id"] for n in last["nodes"] if "method_id" in n},
                         {"square-probe", "residual-probe"})
        self.assertEqual({o["kind"] for o in last["open_obligations"]}, {"finite_fit_undecided"})
        tasks = [t for t in self.tasks(s) if t["operation"] == "propose"]
        self.assertEqual(len({t["plan_task_id"] for t in tasks}), 2)

    def test_fit_operation_named_accept_revision_still_requires_independent_acceptance(self):
        class UncheckedFit(TaskMethod):
            method_id = "unchecked-fit"
            operations = ("accept_revision",)
            planning_operations = (PlanningOperation("accept_revision", ("development_square_loss",),
                                                      ("development",), ("affine_fit",)),)

            def execute(self, request, record, deadline):
                return "supported", "proposal", {"assessment": "supported", "criterion": "unrecognized"}

        self.core.methods = (ModelRevisionMethod(), UncheckedFit(), QuantityTaskMethod())
        s = self.core.submit(self.request(provider=False))
        with (patch.object(QuantityTaskMethod, "_prepare_development", return_value=("supported", "fixture", {"weights": None})),
              patch.object(QuantityTaskMethod, "_discover_models", return_value=(
                  "supported", "fixture", {"candidates": [], "complete": True}))):
            result = self.run_study(s)
        self.assertEqual(result["root_status"], "open")
        self.assertFalse(result["accepted_result_refs"])
        self.assertFalse(result["research"]["plan_generations"][-1]["evaluations"])
        self.assertIn("unsupported_fit_criterion",
                      [o.get("detail", {}).get("reason") for o in result["research"]["obligations"]])


class CriterionAcceptanceTests(RevisionCase):
    def test_incomparable_fits_freeze_before_material_read_and_resume_through_acceptance(self):
        points = [(0, 0), (1, 0), (2, 3)]
        s = self.core.submit(self.request(provider=False, tolerance="4/5", final=[],
            development=[self.batch("dev", "development", points)]))
        pending = self.run_study(s)
        self.assertEqual(pending["stop_reason"], "waiting_for_fresh_validation")
        plans = pending["research"]["plan_generations"]
        last = plans[-1]
        self.assertFalse(last["evaluations"])
        by_criterion = {c["formation_criterion"]: c for c in last["candidates"]}
        square = by_criterion["least_squares"]
        feasible = by_criterion["finite_residual_feasibility"]
        self.assertEqual(square["development_criteria"]["square_loss"], "3/2")
        self.assertEqual(square["development_criteria"]["max_abs_residual"], "1")
        self.assertGreater(parse_exact(feasible["development_criteria"]["square_loss"]), parse_exact("3/2"))
        self.assertLessEqual(parse_exact(feasible["development_criteria"]["max_abs_residual"]), parse_exact("4/5"))
        self.assertEqual(last["development_tradeoffs"], [{
            "lower_square_loss_ref": square["candidate_ref"],
            "lower_max_abs_residual_ref": feasible["candidate_ref"],
        }])

        self.core.close()
        self.core = self.open_core()
        final = self.batch("final", "final_validation", points)
        self.core.submit({"study_ref": s["study_ref"], "supplement": {"final_validation": [final]}})
        self.advance(s)
        view = self.view(s)
        self.assertEqual(view["plan_generations"][:-1], plans)
        freeze = view["plan_generations"][-1]
        self.assertEqual(freeze["parent_ref"], last["ref"])
        self.assertEqual(freeze["decision"]["frozen_candidate_ref"], feasible["candidate_ref"])
        holdout = next(t for t in self.tasks(s) if t["operation"] == "evaluate_holdout")
        self.assertIsNone(holdout["record"])
        self.assertEqual(holdout["method_input"]["refs"]["candidate"], feasible["candidate_ref"])
        result = self.run_study(s)
        self.assertEqual(result["root_status"], "answered", result["stop_reason"])
        final_plan = result["research"]["plan_generations"][-1]
        self.assertEqual(final_plan["candidates"], last["candidates"])
        self.assertEqual(final_plan["evaluations"], [{
            "candidate_ref": feasible["candidate_ref"], "task_ref": holdout["ref"],
            "operation": "evaluate_holdout", "assessment": "supported",
        }])
        checked = next(t for t in self.tasks(s) if t["operation"] == "accept_revision")
        value = checked["results"][0]["content"]["value"]
        self.assertEqual(self.result_model(result), value["model"])
        self.assertTrue(all(value["acceptance"].values()))
        self.assertTrue(value["acceptance"]["fresh_holdout"])
        self.assertTrue(value["acceptance"]["all_current_materials"])
        self.assertEqual(value["model"]["revision_evidence"]["candidate_ref"], feasible["candidate_ref"])

    def test_original_holdout_obligations_survive_replanning_after_feedback(self):
        study = self.core.submit(self.request(provider=False, tolerance="3/5",
            development=[self.batch("dev", "development", [(0, 0), (2, 2)])],
            final=[self.batch("old-final", "final_validation", [(1, "27/10")])]))
        initial = self.run_study(study)
        self.assertEqual(initial["root_status"], "open")
        first_holdout = next(t for t in self.tasks(study) if t["operation"] == "evaluate_holdout")
        old = first_holdout["results"][0]["content"]
        self.assertEqual(old["assessment"], "counterexample")
        more = self.batch("new-dev", "development", [(1, "27/10")] * 5)
        self.core.submit({"study_ref": study["study_ref"], "supplement": {"development": [more]}})
        revised = self.run_study(study)
        self.assertEqual(revised["stop_reason"], "waiting_for_fresh_validation")
        evaluations = revised["research"]["plan_generations"][-1]["evaluations"]
        self.assertTrue(any(e["operation"] == "evaluate_history" and e["assessment"] == "supported"
                            for e in evaluations))
        self.assertFalse(any(e["operation"] == "evaluate_holdout" for e in evaluations))
        fresh = self.batch("new-final", "final_validation", [(1, "27/10")])
        self.core.submit({"study_ref": study["study_ref"], "supplement": {"final_validation": [fresh]}})
        accepted = self.run_study(study)
        self.assertEqual(accepted["root_status"], "answered")
        model = self.result_model(accepted)
        self.assertEqual(len(model["revision_evidence"]["required_batches"]), 2)
        self.assertTrue(set(old["value"]["batch_identities"]) <= set(model["revision_evidence"]["required_batches"]))
        self.assertIn("old-final-0", model["reuse_contract"]["training_observation_ids"])
        self.assertNotIn("new-final-0", model["reuse_contract"]["training_observation_ids"])
        tasks = self.tasks(study)
        final_refs = [b["material_ref"] for b in self.view(study)["materials"] if b["use"] == "final_validation"]
        for task in tasks:
            if task.get("planning_operation"):
                refs = task["record"]["content"]["input_refs"]
                self.assertEqual(set(refs), {"spec", "development", "input", "interpretation"})
                for final_ref in final_refs:
                    self.assertNotIn(final_ref, refs.values())
