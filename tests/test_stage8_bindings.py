import json
import shutil
import tempfile
import time
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from kernal import native_math
from kernal.autonomous_input import interpretations_for, prepare_submission
from kernal.autonomous_method import AutonomousResearchMethod
from kernal.autonomous_semantics import operationalize
from kernal.composition import translated
from kernal.semantic_session import SemanticSession
from kernal.state import ResearchCore, ResearchError


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BASE = "http://noema.local/stage8?Planning?"
NEGATIVE = "-123456789012345678901234567890123456789"


def example(name="stage8_joint_parameters"):
    return json.loads((EXAMPLES / (name + ".json")).read_text())


class InterpretationInputTests(unittest.TestCase):
    def test_uniqueness_defaults_only_unresolved_and_preserves_explicit_empty(self):
        raw = example()["autonomous"]
        raw["parameters"]["q"] = "3"
        self.assertEqual(interpretations_for(raw)[0]["require_unique_parameters"], ["p"])
        raw["require_unique_parameters"] = []
        self.assertEqual(interpretations_for(raw)[0]["require_unique_parameters"], [])
        for invalid in (None, "p", ["q"], ["p", "p"]):
            raw["require_unique_parameters"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ResearchError):
                interpretations_for(raw)

    def test_previously_normalized_flat_snapshot_preserves_original_declaration(self):
        raw = example()["autonomous"]
        branch = interpretations_for(raw)[0]
        raw["interpretations"] = [{**branch, "require_unique_parameters": []}]
        saved = deepcopy(raw)
        recovered = interpretations_for(raw)[0]
        self.assertEqual(recovered["require_unique_parameters"], ["p", "q"])
        recovered["properties"].clear()
        self.assertEqual(raw, saved)

    def test_delivery_default_and_explicit_bundle_are_multi_interpretation_only(self):
        request = example("stage8_interpretations")
        value = request["autonomous"]
        value.pop("interpretation_delivery", None)
        with patch("kernal.autonomous_input.freeze_sources", return_value=([], [])):
            for mode in (None, "common_artifact", "per_interpretation"):
                if mode is not None:
                    value["interpretation_delivery"] = mode
                saved = prepare_submission(request, EXAMPLES, EXAMPLES / "absent-knowledge")
                raw = saved["declarations"][0]["content"]["input"]
                self.assertEqual(raw["interpretation_delivery"], mode or "common_artifact")
                self.assertEqual(interpretations_for(raw), raw["interpretations"])
            for invalid in (None, [], "separate"):
                value["interpretation_delivery"] = invalid
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ResearchError, "delivery"):
                    prepare_submission(request, EXAMPLES, EXAMPLES)
            request = example()
            request["autonomous"]["interpretation_delivery"] = "common_artifact"
            with self.assertRaisesRegex(ResearchError, "delivery"):
                prepare_submission(request, EXAMPLES, EXAMPLES)


class IntegerProjectionTests(unittest.TestCase):
    def test_projection_blocks_only_requested_coordinates_and_checks_both_models(self):
        problem = translated(["=", "p", NEGATIVE], ["p", "q"])
        for required, expected in ((["p"], "unique"), (["q"], "multiple"), ([], "not_required")):
            with self.subTest(required=required):
                result = native_math.solve_integer_constraints(problem, 2000, required)
                self.assertTrue(result["substitution_checked"])
                self.assertEqual(result["model"]["p"], NEGATIVE)
                self.assertEqual(result["alternative_model"]["p"], NEGATIVE)
                self.assertTrue(result["uniqueness_check"]["substitution_checked"])
                self.assertEqual(result["solution_status"], "multiple")
                self.assertEqual(result["projection_status"], expected)
                if required:
                    query = result["projection_check"]["query"]
                    self.assertIn("(distinct " + required[0] + " ", query)
                    self.assertNotIn("(distinct " + ("q" if required == ["p"] else "p") + " ", query)

    def test_model_extraction_does_not_depend_on_python_decimal_digit_limit(self):
        value = "-" + "9" * 4500
        result = native_math.solve_integer_constraints(translated(["=", "p", value], ["p"]), 2000)
        self.assertEqual(result["model"], {"p": value})
        self.assertTrue(result["substitution_checked"])
        self.assertEqual(result["solution_status"], "unique")

    def test_budget_cannot_start_another_query_after_expiration(self):
        problem = translated(["=", "p", "7"], ["p"])
        with patch("kernal.native_math.time.monotonic", side_effect=[0.0, 0.0, 1.0]):
            result = native_math.solve_integer_constraints(problem, 100)
        self.assertEqual(result["solution_status"], "timeout")
        self.assertEqual(result["projection_status"], "timeout")
        self.assertIsNone(result["uniqueness_query"])
        self.assertEqual(result["uniqueness_check"]["reason"], "budget_exhausted")


class MMTBindingTests(unittest.TestCase):
    def test_old_workspace_reopens_and_binds_without_rewriting_the_saved_spec(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = example("autonomous_equation_clamp")
            prepared = prepare_submission(request, EXAMPLES, root / "knowledge")
            old_spec = prepared["declarations"][0]["content"]
            old_spec["input"] = deepcopy(request["autonomous"])
            with ResearchCore(root / "workspace", knowledge_dir=root / "knowledge") as core:
                submitted = core.submit(prepared)
            with ResearchCore(root / "workspace", methods=(AutonomousResearchMethod(),),
                              knowledge_dir=root / "knowledge") as core:
                spec_ref = submitted["local_refs"]["spec"]
                saved = core.inspect({"ref": spec_ref})["content"]
                branch, = interpretations_for(saved["input"])
                self.assertEqual(branch["id"], "default")
                self.assertEqual(branch["require_unique_parameters"], ["hi"])
                step = core.advance({
                    "study_ref": submitted["study_ref"],
                    "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
                })
                record = core.inspect({"ref": step["evidence_refs"][0]})["content"]
                self.assertEqual(record["target"]["parameters"]["hi"], "7")
                self.assertTrue(step["created_problem_refs"])
                self.assertEqual(core.inspect({"ref": spec_ref})["content"], old_spec)

    def test_rule_derived_single_parameter_equation_and_runtime_dependent_rule(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "stage8"
            shutil.copytree(EXAMPLES / "stage8", archive)
            source = archive / "source/planning.mmt"
            source.write_text(source.read_text().rstrip().removesuffix("❚") + f"""
 fixed : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [a : Int, b : Int, c : Int] int_eq b {NEGATIVE} ❙
 fixed_goal : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [v : Int, k : Int, y : Int]
   and (int_eq k {NEGATIVE}) (int_eq y v) ❙
 product : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [a : Int, b : Int, c : Int] int_eq (int_mul a b) c ❙
 dynamic : Int ⟶ Int ⟶ Int ⟶ Bool ❘ = [a : Int, b : Int, c : Int] int_eq b a ❙
 fixed_rule : Bool ❘ = true ❘
 tag http://noema.local/research?Contract?refinement_rule ❘
 link http://noema.local/research?Contract?conclusion {BASE}fixed_goal ❘
 link http://noema.local/research?Contract?parameter_equation {BASE}fixed ❙
 dynamic_rule : Bool ❘ = true ❘
 tag http://noema.local/research?Contract?refinement_rule ❘
 link http://noema.local/research?Contract?conclusion {BASE}dynamic ❘
 link http://noema.local/research?Contract?parameter_equation {BASE}dynamic ❙
❚
""")
            request = example()
            request["autonomous"].update(
                parameters={"p": None}, facts=[],
                properties=[{"ref": BASE + "fixed_goal", "arguments": ["x", "p", "result"]}],
            )
            spec = prepare_submission(request, root, root / "knowledge")["declarations"][0]["content"]
            branch, = interpretations_for(spec["input"])
            record = {"diagnostics": []}
            with SemanticSession(spec["files"], time.monotonic() + 30, record) as session:
                target = operationalize(session, spec, record, branch)
                self.assertEqual(target["parameters"], {"p": NEGATIVE})
                checks = {item["role"]: item for item in record["method_results"]}
                self.assertEqual(checks["parameter_rule_coverage"]["result"], "unsat")
                self.assertEqual(checks["parameter_fact"]["result"], "unsat")
                self.assertTrue(checks["parameter_equation"]["substitution_checked"])
                branch["properties"][0]["ref"] = BASE + "dynamic"
                target = operationalize(session, spec, record, branch)
                self.assertEqual(target["missing_parameters"], ["p"])

                # The product becomes a one-parameter linear equation after
                # p is fixed. Put it first to catch order-dependent solving.
                branch.update(
                    parameters={"p": None, "q": None},
                    require_unique_parameters=["p", "q"],
                    properties=[{"ref": BASE + "identity", "arguments": ["x", "result"]}],
                    facts=[
                        {"ref": BASE + "product", "arguments": ["p", "q", "8"]},
                        {"ref": BASE + "difference_constraint", "arguments": ["p", "1"]},
                    ],
                )
                target = operationalize(session, spec, record, branch)
                self.assertEqual(target["parameters"], {"p": "2", "q": "4"})

    def test_mmt_binding_policies_recheck_facts_and_leave_unknowns_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = prepare_submission(example(), EXAMPLES, root / "knowledge")["declarations"][0]["content"]
            raw = spec["input"]
            raw["facts"] = [{"ref": BASE + "difference_constraint", "arguments": ["p", NEGATIVE]}]
            record = {"diagnostics": []}
            with SemanticSession(spec["files"], time.monotonic() + 30, record) as session:
                def evaluate(**options):
                    return operationalize(session, spec, record, {**raw, **options})

                self.assertEqual(evaluate()["reason"], "parameter_not_uniquely_established")
                for required in ([], ["p"]):
                    target = evaluate(require_unique_parameters=required)
                    self.assertEqual(target["parameters"]["p"], str(int(NEGATIVE) + 1))
                    self.assertEqual(target["parameter_solution"]["status"], "multiple")
                self.assertEqual(evaluate(require_unique_parameters=["q"])["reason"],
                                 "parameter_not_uniquely_established")
                # Corrupt a checked witness in transit: the independently reapplied
                # MMT fact must still prevent publication of that binding.
                solve = native_math.solve_integer_constraints

                def corrupt_model(*args):
                    result = solve(*args)
                    result["model"]["p"] = "0"
                    return result

                with patch.object(native_math, "solve_integer_constraints", side_effect=corrupt_model):
                    self.assertEqual(evaluate(require_unique_parameters=[])["reason"], "inconsistent_facts")

                real_check = native_math.check
                for why, reason in (("INCOMPLETE", "parameter_constraints_unknown"),
                                    ("TIMEOUT", "parameter_constraints_budget_exhausted")):
                    def undecided(problem, timeout, **kwargs):
                        if kwargs.get("blocking_model") is not None:
                            return {"result": "unknown", "unknown_explanation": why, "model": None}
                        return real_check(problem, timeout, **kwargs)

                    with patch.object(native_math, "check", side_effect=undecided):
                        self.assertEqual(evaluate()["reason"], reason)
                        self.assertEqual(evaluate(require_unique_parameters=[])["reason"], reason)
