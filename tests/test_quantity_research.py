"""Real quantity research acceptance, evidence boundaries, and durable recovery."""

import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from kernal.quantity_method import QuantityResearchMethod
from kernal.state import ResearchCore, ResearchError


T = "http://noema.local/quantity-integration?Types?"
M = "http://noema.local/quantity-integration?Models?"
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}
TYPES = """namespace http://noema.local/quantity-integration❚
import q http://noema.local/quantities❚
theory Types : http://cds.omdoc.org/urtheories?LF =
 include q?Core ❙
 temperature_dimension : Dimension ❙
 temperature : QuantityKind ❘ = quantity_kind temperature_dimension ❙
 other_kind : QuantityKind ❘ = quantity_kind temperature_dimension ❙
 celsius : Unit ❘ = unit temperature (rat 1 1) (rat 27315 100) ❙
 kelvin : Unit ❘ = unit temperature (rat 1 1) (rat 0 1) ❙
 other_unit : Unit ❘ = unit other_kind (rat 1 1) (rat 0 1) ❙
 celsius_point : Port ❘ = port temperature celsius point ❙
 kelvin_point : Port ❘ = port temperature kelvin point ❙
 celsius_difference : Port ❘ = port temperature celsius difference ❙
 kelvin_difference : Port ❘ = port temperature kelvin difference ❙
 other_point : Port ❘ = port other_kind other_unit point ❙
 sensor : Subject ❙
 other_sensor : Subject ❙
 lab : Environment ❙
 other_lab : Environment ❙
❚
"""
MODELS = """namespace http://noema.local/quantity-integration❚
theory Models : http://cds.omdoc.org/urtheories?LF =
 include ?Types ❙
 provider : AffineModel ❘ = affine celsius_point celsius_point sensor lab (rat 1 1) (rat 1 10) (rat 0 1) (rat 100 1) ❙
❚
"""


class QuantityResearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "archive"
        (self.archive / "META-INF").mkdir(parents=True)
        (self.archive / "source").mkdir()
        (self.archive / "META-INF/MANIFEST.MF").write_text(
            "id: Noema/quantity-integration\ncontent-base: http://noema.local/quantity-integration\n"
            "dependencies: Noema/core,MMT/urtheories\n"
        )
        (self.archive / "source/types.mmt").write_text(TYPES)
        (self.archive / "source/models.mmt").write_text(MODELS)
        self.csv = self.root / "observations.csv"
        self.csv.write_text("id,x,y\na,0,0.1\nb,50,50.1\nc,100,100.1\n")
        self.core = self.open_core()
        self.addCleanup(lambda: self.core.close())

    def open_core(self, readonly=False):
        return ResearchCore(self.root / "db", methods=(QuantityResearchMethod(),),
                            knowledge_dir=self.root / "absent-knowledge", readonly=readonly)

    def request(self, observations=False):
        value = {
            "goal": {
                "question": "Express this sensor model with Celsius input and Kelvin output.",
                "interpretation_basis": "The quantity ports, sensor, environment and domain define this model analysis.",
            },
            "context": {"object": "synthetic sensor example", "reality_claim": False},
            "quantity": {
                "input_port": T + "celsius_point", "output_port": T + "kelvin_point",
                "subject": T + "sensor", "environment": T + "lab",
                "domain": ["0", "100"], "claim": "model_analysis",
                "output_range": ["273.25", "373.25"],
                "archives": [{"path": str(self.archive),
                              "sources": ["source/types.mmt", "source/models.mmt"]}],
            },
        }
        if observations:
            value["quantity"]["claim"] = "sample_agreement"
            value["quantity"]["observations"] = {
                "path": str(self.csv), "input_port": T + "celsius_point",
                "output_port": T + "celsius_point", "subject": T + "sensor",
                "environment": T + "lab", "origin": "synthetic", "purpose": "illustration",
                "source": "Exactly generated fixture; no real instrument was measured.",
                "used_for_model_building": False, "training_observation_ids": [],
                "reference_uncertainty": "negligible",
                "reference_uncertainty_basis": "The fixture coordinates are specified exact rationals.",
                "tolerance": "0.01",
            }
        return value

    def submit(self, request=None):
        return self.core.submit(request or self.request(), base_dir=self.root)

    def advance(self, submitted, timeout=20000):
        return self.core.advance({"study_ref": submitted["study_ref"],
                                  "budget": {**BUDGET, "method_timeout_ms": timeout}})

    def run_study(self, submitted):
        return self.core.run({"study_ref": submitted["study_ref"],
                              "budget": {"max_method_calls": 12, "method_timeout_ms": 20000,
                                         "total_timeout_ms": 120000}})

    def records(self, result):
        return [self.core.inspect({"ref": ref})["content"]
                for step in result["steps"] for ref in step["evidence_refs"]]

    def test_discovers_adapts_and_rechecks_native_model(self):
        submitted = self.submit()
        result = self.run_study(submitted)
        self.assertEqual(result["root_status"], "answered", self.records(result))
        model = self.core.inspect({"ref": result["accepted_result_refs"][0]})["content"]
        self.assertEqual(model["model"]["intercept"], "1093/4")
        self.assertEqual(model["model"]["slope"], "1")
        self.assertEqual(model["model"]["domain"], ["0", "100"])
        self.assertTrue(model["reuse_contract"]["files"])
        checks = {check["role"]: check for check in self.records(result)[-1]["checks"]}
        self.assertEqual(checks["exact_quantity_adaptation"]["solver"]["result"], "unsat")
        self.assertEqual(checks["final_native_correspondence"]["solver"]["result"], "unsat")
        self.assertEqual(checks["output_range"]["image"], ["1093/4", "1493/4"])

    def test_historical_result_is_discovered_with_new_independent_judgments(self):
        first = self.run_study(self.submit())
        self.assertEqual(first["root_status"], "answered", self.records(first))
        first_ref = first["accepted_result_refs"][0]
        value = self.request()
        value["quantity"]["archives"][0]["sources"] = ["source/types.mmt"]
        value["quantity"]["domain"] = ["20", "80"]
        value["quantity"]["output_range"] = ["293.25", "353.25"]
        second = self.run_study(self.submit(value))
        self.assertEqual(second["root_status"], "answered", self.records(second))
        second_ref = second["accepted_result_refs"][0]
        self.assertNotEqual(second_ref, first_ref)
        accepted = self.core.inspect({"ref": second_ref})["content"]
        self.assertEqual(accepted["source_ref"], first_ref)
        record = self.records(second)[-1]
        self.assertEqual(record["source_result_ref"], first_ref)
        self.assertTrue(record["source_evidence_refs"])
        self.assertEqual(accepted["model"]["domain"], ["20", "80"])

    def test_identical_domain_reuse_preserves_generated_archive(self):
        first = self.run_study(self.submit())
        value = self.request()
        value["quantity"]["archives"][0]["sources"] = ["source/types.mmt"]
        second = self.run_study(self.submit(value))
        self.assertEqual(second["root_status"], "answered", self.records(second))
        before = self.core.inspect({"ref": first["accepted_result_refs"][0]})["content"]
        after = self.core.inspect({"ref": second["accepted_result_refs"][0]})["content"]
        self.assertEqual(before["reuse_contract"], after["reuse_contract"])

    def test_unknown_candidate_does_not_starve_another_model(self):
        path = self.archive / "source/models.mmt"
        path.write_text(MODELS.replace("❚\n", "❚\n", 1).replace(
            "\n❚\n", "\n provider_second : AffineModel ❘ = affine celsius_point celsius_point sensor lab (rat 1 1) (rat 1 10) (rat 0 1) (rat 100 1) ❙\n❚\n"))
        submitted = self.submit()
        self.advance(submitted)
        with patch("kernal.quantity_method.check_model_adaptation", return_value={
            "result": "unknown", "query": "injected unknown", "solver": "cvc5"}):
            pending = self.advance(submitted)
        self.assertNotEqual(pending["method_outcome"]["contribution"], "answered")
        result = self.run_study(submitted)
        self.assertEqual(result["root_status"], "answered", self.records(result))

    def test_approximation_solver_disagreement_cannot_answer(self):
        value = self.request()
        # A target reference is checked but never offered as its own solution.
        path = self.archive / "source/models.mmt"
        path.write_text(MODELS.replace("\n❚\n",
            "\n ideal : AffineModel ❘ = affine celsius_point celsius_point sensor lab (rat 1 1) (rat 0 1) (rat 0 1) (rat 100 1) ❙\n❚\n"))
        value["quantity"]["reference"] = {"ref": M + "ideal", "max_error": "0.2"}
        submitted = self.submit(value)
        self.advance(submitted)
        with patch("kernal.quantity_method.check_approximation_bound", return_value={
            "result": "sat", "query": "injected disagreement", "solver": "cvc5"}):
            result = self.advance(submitted)
        self.assertNotEqual(result["method_outcome"]["contribution"], "answered")
        record = self.core.inspect({"ref": result["evidence_refs"][0]})["content"]
        self.assertTrue(any(c["role"] == "deterministic_model_approximation" and c["assessment"] == "unknown"
                            for c in record["checks"]))

    def test_frozen_source_and_observation_bytes_survive_author_edits(self):
        value = self.request(observations=True)
        original = self.csv.read_bytes()
        submitted = self.submit(value)
        self.csv.write_text("id,x,y\nchanged,0,999\n")
        (self.archive / "source/models.mmt").write_text("invalid changed source")
        result = self.run_study(submitted)
        self.assertEqual(result["root_status"], "answered", self.records(result))
        record = self.records(result)[-1]
        self.assertEqual(base64.b64decode(record["observation_material"]["bytes_base64"]), original)
        check = next(c for c in record["checks"] if c["role"] == "finite_observation_agreement")
        self.assertEqual(check["evaluation"]["max_abs_error"], "0")
        self.assertEqual(check["basis_type"], "method_support")
        self.assertEqual(check["scope"]["origin"], "synthetic")
        self.assertEqual(check["scope"]["kind"], "finite_observations")

    def test_synthetic_samples_cannot_satisfy_measured_requirement(self):
        value = self.request(observations=True)
        value["quantity"]["observations"]["require_measured"] = True
        result = self.run_study(self.submit(value))
        self.assertEqual(result["root_status"], "open")
        check = next(c for c in self.records(result)[-1]["checks"]
                     if c["role"] == "finite_observation_agreement")
        self.assertEqual(check["assessment"], "unknown")
        self.assertIn("measured_data_required", [x["code"] for x in check["evaluation"]["obligations"]])

    def test_historical_model_keeps_known_training_material(self):
        value = self.request(observations=True)
        value["quantity"]["observations"].update(used_for_model_building=True, purpose="calibration")
        first = self.run_study(self.submit(value))
        self.assertEqual(first["root_status"], "answered", self.records(first))
        value["quantity"]["archives"][0]["sources"] = ["source/types.mmt"]
        value["quantity"]["observations"].update(used_for_model_building=False, purpose="validation", require_holdout=True)
        second = self.run_study(self.submit(value))
        self.assertEqual(second["root_status"], "open")
        checks = [c for r in self.records(second) for c in r["checks"] if c["role"] == "finite_observation_agreement"]
        self.assertTrue(checks)
        self.assertTrue(all(c["assessment"] == "unknown" for c in checks))

    def test_sample_agreement_does_not_establish_real_world_prediction(self):
        value = self.request(observations=True)
        value["quantity"]["claim"] = "real_world_prediction"
        result = self.run_study(self.submit(value))
        self.assertEqual(result["root_status"], "open")
        record = self.records(result)[-1]
        checks = {c["role"]: c for c in record["checks"]}
        self.assertEqual(checks["finite_observation_agreement"]["assessment"], "supported")
        self.assertEqual(checks["requested_claim"]["assessment"], "unsupported")

    def test_uncertainty_keeps_covariance_and_requires_input_support(self):
        value = self.request()
        value["quantity"]["uncertainty"] = {
            "means": ["50", "0"], "covariance": [["4", "1"], ["1", "1"]],
            "source": "Declared fixture moments for bounded X and correlated additive E.",
            "input_support": ["40", "60"], "support_basis": "Fixture X is supported within this interval.",
        }
        complete = self.run_study(self.submit(value))
        self.assertEqual(complete["root_status"], "answered", self.records(complete))
        check = next(c for c in self.records(complete)[-1]["checks"] if c["role"] == "affine_uncertainty_propagation")
        self.assertEqual(check["calculation"]["variance"], "7")
        self.assertFalse(check["scope"]["coverage_probability_claimed"])
        del value["quantity"]["uncertainty"]["input_support"]
        incomplete = self.run_study(self.submit(value))
        self.assertEqual(incomplete["root_status"], "open")
        self.assertTrue(any(c["role"] == "affine_uncertainty_propagation" and c["assessment"] == "unknown"
                            for r in self.records(incomplete) for c in r["checks"]))

    def test_approximation_bound_and_output_requirement_are_both_required(self):
        declaration = (" reference : AffineModel ❘ = affine celsius_point celsius_point sensor lab "
                       "(rat 1 1) (rat 0 1) (rat 0 1) (rat 100 1) ❙\n")
        (self.archive / "source/models.mmt").write_text(MODELS.rsplit("❚", 1)[0] + declaration + "❚\n")
        value = self.request()
        value["quantity"]["reference"] = {"ref": M + "reference", "max_error": "0.1"}
        good = self.run_study(self.submit(value))
        self.assertEqual(good["root_status"], "answered", self.records(good))
        check = next(c for c in self.records(good)[-1]["checks"] if c["role"] == "deterministic_model_approximation")
        self.assertEqual(check["calculation"]["max_error"], "1/10")
        self.assertEqual(check["solver"]["result"], "unsat")
        self.assertFalse(check["scope"]["reality_claimed"])
        value["quantity"]["reference"]["max_error"] = "0.05"
        bad = self.run_study(self.submit(value))
        self.assertEqual(bad["root_status"], "open")
        checks = [c for r in self.records(bad) for c in r["checks"]]
        self.assertTrue(any(c["role"] == "deterministic_model_approximation"
                            and c["assessment"] == "counterexample" for c in checks))
        value["quantity"]["reference"]["max_error"] = "0.1"
        value["quantity"]["output_range"] = ["273.25", "373.2"]
        range_failure = self.run_study(self.submit(value))
        self.assertEqual(range_failure["root_status"], "open")
        checks = [c for r in self.records(range_failure) for c in r["checks"]]
        self.assertTrue(any(c["role"] == "output_range" and c["assessment"] == "counterexample" for c in checks))

    def test_interpretation_extra_requirements_and_proof_strength_stay_open(self):
        for change in ("interpretation", "extra", "proof"):
            with self.subTest(change=change):
                value = self.request()
                if change == "interpretation":
                    value["goal"].pop("interpretation_basis")
                elif change == "extra":
                    value["goal"]["constraints"] = ["also prove hardware reliability"]
                else:
                    value["goal"]["acceptable_evidence"] = ["formal_proof"]
                result = self.run_study(self.submit(value))
                self.assertEqual(result["root_status"], "open")
                self.assertTrue(self.records(result)[-1]["open_obligations"])

    def test_roles_kinds_context_and_domain_cannot_be_silently_changed(self):
        for field, replacement in (("input_port", T + "celsius_difference"),
                                   ("input_port", T + "other_point"),
                                   ("subject", T + "other_sensor"),
                                   ("environment", T + "other_lab"),
                                   ("domain", ["-1", "100"])):
            with self.subTest(field=field, replacement=replacement):
                value = self.request()
                value["quantity"][field] = replacement
                result = self.run_study(self.submit(value))
                self.assertEqual(result["root_status"], "open")
                self.assertFalse(result["accepted_result_refs"])
                self.assertTrue(self.records(result)[-1]["open_obligations"])

    def test_difference_conversion_omits_point_offset(self):
        (self.archive / "source/models.mmt").write_text(
            MODELS.replace("celsius_point celsius_point", "celsius_difference celsius_difference")
        )
        value = self.request()
        value["quantity"].update(input_port=T + "celsius_difference", output_port=T + "kelvin_difference",
                                    output_range=["0.1", "100.1"])
        result = self.run_study(self.submit(value))
        self.assertEqual(result["root_status"], "answered", self.records(result))
        model = self.core.inspect({"ref": result["accepted_result_refs"][0]})["content"]["model"]
        self.assertEqual(model["intercept"], "1/10")

    def test_timeout_retries_only_with_more_budget_and_survives_restart(self):
        submitted = self.submit()
        with patch("kernal.quantity_method.SemanticSession.__enter__", side_effect=TimeoutError("injected timeout")):
            failed = self.advance(submitted)
        self.assertEqual(failed["method_outcome"]["operation_status"], "failed")
        self.assertFalse(self.advance(submitted)["attempt_refs"])
        retried = self.advance(submitted, 21000)
        self.assertTrue(retried["attempt_refs"])
        self.core.close()
        self.core = self.open_core()
        result = self.run_study(submitted)
        self.assertEqual(result["root_status"], "answered", self.records(result))

    def test_solver_unknown_is_not_refutation_and_can_retry(self):
        submitted = self.submit()
        self.advance(submitted)
        with patch("kernal.quantity_method.check_model_adaptation", return_value={
            "solver": "cvc5", "result": "unknown",
            "query": "injected unknown response for recovery-contract test",
        }):
            unresolved = self.advance(submitted)
        self.assertEqual(unresolved["method_outcome"]["contribution"], "conditional_result")
        record = self.core.inspect({"ref": unresolved["evidence_refs"][0]})["content"]
        self.assertTrue(record["progress"]["retryable"])
        self.assertFalse(any(c["assessment"] == "counterexample" for c in record["checks"]))
        self.assertFalse(self.advance(submitted)["attempt_refs"])
        retried = self.advance(submitted, 21000)
        self.assertEqual(retried["method_outcome"]["contribution"], "answered")

    def test_worker_start_failure_is_retryable_execution_failure(self):
        submitted = self.submit()
        with patch("kernal.semantic_session.MMTWorkerClient", side_effect=OSError("injected startup failure")):
            failed = self.advance(submitted)
        self.assertEqual(failed["method_outcome"]["operation_status"], "failed")
        self.assertEqual(failed["method_outcome"]["contribution"], "inconclusive")
        record = self.core.inspect({"ref": failed["evidence_refs"][0]})["content"]
        self.assertTrue(record["progress"]["retryable"])
        self.assertFalse(self.advance(submitted)["attempt_refs"])
        self.assertTrue(self.advance(submitted, 21000)["attempt_refs"])

    def test_save_failure_rolls_back_candidate_and_search_position(self):
        submitted = self.submit()
        self.advance(submitted)
        before = self.core.inspect({"ref": submitted["study_ref"]})["state_ref"]
        with patch.object(self.core, "_put_relation", side_effect=ResearchError("injected save failure")):
            with self.assertRaises(ResearchError):
                self.advance(submitted)
        self.assertEqual(self.core.inspect({"ref": submitted["study_ref"]})["state_ref"], before)
        result = self.run_study(submitted)
        self.assertEqual(result["root_status"], "answered", self.records(result))

    def test_readonly_view_has_scientific_checks_without_new_work(self):
        result = self.run_study(self.submit())
        self.assertEqual(result["root_status"], "answered", self.records(result))
        with self.open_core(readonly=True) as reader:
            with (patch("kernal.semantic_session.MMTWorkerClient", side_effect=AssertionError("worker during inspect")),
                  patch("kernal.quantity_context.prepare", side_effect=AssertionError("search during inspect")),
                  patch("kernal.knowledge_query.author_snapshot", side_effect=AssertionError("scan during inspect"))):
                view = reader.inspect({"ref": result["state_ref"]})
            quantity = view["research_overview"]["quantities"][0]
            self.assertEqual(quantity["status"], "answered")
            self.assertTrue(quantity["checks"])
            self.assertFalse(quantity["open_obligations"])

    def test_public_input_rejects_provider_and_mathematical_ast_hints(self):
        for key, value in (("provider", M + "provider"), ("formula", {"add": ["x", "1"]})):
            request = self.request()
            request["quantity"][key] = value
            with self.assertRaises(ResearchError):
                self.submit(request)


if __name__ == "__main__":
    unittest.main()
