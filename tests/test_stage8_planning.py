from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from kernal.autonomous_method import AutonomousResearchMethod
from kernal.composition import translated
from kernal.methods import MethodCapability, MethodOutcome, PlanningOperation
from kernal.native_math import solve_integer_constraints
from kernal.planning import build_generation, fair_operation_order, operation_record, validate_generation
from kernal.state import ResearchCore, ResearchError


class PlanningGraphTests(unittest.TestCase):
    def setUp(self):
        self.operations = [
            operation_record(
                "test-method", PlanningOperation("construct", ("candidate",), ("target",), ("candidate",)), "1"
            ),
            operation_record(
                "test-method", PlanningOperation("compose", ("candidate",), ("providers",), ("candidate",)), "1"
            ),
        ]

    def test_generation_has_shared_tasks_alternative_routes_and_root_acceptance(self):
        plan = build_generation(
            {"id": "root", "revision": 1}, {"id": "state", "revision": 1},
            self.operations, generation=1,
        )
        groups = {node["id"]: node for node in plan["nodes"] if node["kind"] != "task"}
        self.assertEqual(groups["candidate_generation"]["kind"], "any_of")
        self.assertEqual(groups["root_goal"]["kind"], "all_of")
        self.assertEqual(plan["published_state_ref"], {"id": "state", "revision": 2})
        validate_generation(plan)

    def test_cycle_and_dangling_reference_are_rejected(self):
        plan = build_generation(
            {"id": "root", "revision": 1}, {"id": "state", "revision": 1},
            self.operations, generation=1,
        )
        cyclic = deepcopy(plan)
        next(node for node in cyclic["nodes"] if node["id"] == "operationalize")["depends_on"] = [
            "root_goal"
        ]
        with self.assertRaisesRegex(ResearchError, "acyclic"):
            validate_generation(cyclic)
        dangling = deepcopy(plan)
        next(node for node in dangling["nodes"] if node["id"] == "root_goal")["members"].append(
            "missing"
        )
        with self.assertRaisesRegex(ResearchError, "unknown node"):
            validate_generation(dangling)

    def test_alternatives_rotate_after_their_last_attempt(self):
        ordered = fair_operation_order(self.operations, [self.operations[0]["task_id"]])
        self.assertEqual(
            [item["operation_id"] for item in ordered],
            ["compose", "construct"],
        )

    def test_capability_rejects_unregistered_or_duplicate_planning_operations(self):
        with self.assertRaisesRegex(ValueError, "registered method operation"):
            MethodCapability(
                "bad", "1", "autonomous_research_v1",
                operations=("construct",),
                planning_operations=(PlanningOperation("unknown"),),
            )
        duplicate = PlanningOperation("construct", ("candidate_generation",))
        with self.assertRaisesRegex(ValueError, "unique per method"):
            MethodCapability(
                "bad", "1", "autonomous_research_v1",
                operations=("construct",),
                planning_operations=(duplicate, duplicate),
            )


class JointIntegerConstraintTests(unittest.TestCase):
    def solve(self, formula, names):
        return solve_integer_constraints(translated(formula, names), 2000)

    def test_joint_constraints_find_and_check_unique_shared_parameters(self):
        result = self.solve(
            ["and", ["=", ["+", "p", "q"], "7"], ["=", ["-", "p", "q"], "1"]],
            ["p", "q"],
        )
        self.assertEqual(result["result"], "sat")
        self.assertEqual(result["solution_status"], "unique")
        self.assertEqual(result["model"], {"p": "4", "q": "3"})
        self.assertIn("uniqueness_query", result)

    def test_nonunique_solution_is_a_witness_not_a_uniqueness_claim(self):
        result = self.solve(["=", ["+", "p", "q"], "7"], ["p", "q"])
        self.assertEqual(result["result"], "sat")
        self.assertEqual(result["solution_status"], "multiple")
        self.assertNotEqual(result["model"], result["alternative_model"])

    def test_joint_unsat_is_scoped_to_the_supplied_constraints(self):
        result = self.solve(
            ["and", ["=", ["+", "p", "q"], "7"], ["=", ["+", "p", "q"], "8"]],
            ["p", "q"],
        )
        self.assertEqual(result["result"], "unsat")
        self.assertEqual(result["solution_status"], "unsat")


class RegisteredPlanningOperationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from kernal.mmt_runtime import load_runtime

        load_runtime()

    def test_registered_method_operation_appears_without_planner_branch(self):
        examples = Path(__file__).resolve().parents[1] / "examples"

        class ExtensionMethod:
            calls = 0

            def describe(self):
                return MethodCapability(
                    "example-extension", "1", "autonomous_research_v1",
                    operations=("compose_variant",),
                    planning_operations=(
                        PlanningOperation(
                            "compose_variant", ("candidate_generation",),
                            ("target", "provider_contract"), ("candidate",),
                        ),
                    ),
                )

            def ready(self, request):
                return request.contents.get("spec", {}).get("route_kind") == "compose_variant"

            def handle(self, request):
                self.calls += 1
                return MethodOutcome("completed", "inconclusive", "unused by this test")

        extension = ExtensionMethod()
        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            import shutil
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(AutonomousResearchMethod(), extension),
                knowledge_dir=knowledge,
            ) as core:
                request = json.loads((examples / "autonomous_clamp.json").read_text())
                submitted = core.submit(request, base_dir=examples)
                advanced = core.advance({
                    "study_ref": submitted["study_ref"],
                    "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
                })
                overview = core.inspect({"ref": advanced["state_ref"]})[
                    "research_overview"
                ]["autonomous"]
                plan = overview["plan_generations"][-1]
                task_id = "example-extension@1:compose_variant"
                self.assertTrue(any(node.get("id") == task_id for node in plan["nodes"]))
                route_kinds = {route["kind"] for route in overview["routes"]}
                self.assertIn("compose_variant", route_kinds)
                self.assertEqual(extension.calls, 0)

    def run_joint_request(self, *, remove_difference=False, require_unique=False):
        examples = Path(__file__).resolve().parents[1] / "examples"
        request = json.loads((examples / "stage8_joint_parameters.json").read_text())
        if remove_difference:
            request["autonomous"]["facts"].pop()
            request["autonomous"]["require_unique_parameters"] = []
        if require_unique:
            request["autonomous"]["require_unique_parameters"] = ["p"]
        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(AutonomousResearchMethod(),),
                knowledge_dir=knowledge,
            ) as core:
                submitted = core.submit(request, base_dir=examples)
                advanced = core.advance({
                    "study_ref": submitted["study_ref"],
                    "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
                })
                record = core.inspect({"ref": advanced["evidence_refs"][0]})["content"]
                return advanced, record, core.inspect({"ref": advanced["state_ref"]})[
                    "research_overview"
                ]["autonomous"]

    def test_mmt_joint_facts_operationalize_shared_integer_parameters(self):
        advanced, record, overview = self.run_joint_request()
        self.assertEqual(record["target"]["parameters"], {"p": "4", "q": "3"})
        self.assertEqual(record["target"]["parameter_solution"]["status"], "unique")
        self.assertTrue(any(
            item.get("role") == "joint_parameter_constraints"
            and item["result"] == "sat"
            for item in record["method_results"]
        ))
        self.assertTrue(overview["plan_generations"])
        self.assertTrue(advanced["created_problem_refs"])

    def test_underdetermined_parameters_are_witnesses_unless_uniqueness_is_required(self):
        _, record, _ = self.run_joint_request(remove_difference=True)
        solution = record["target"]["parameter_solution"]
        self.assertEqual(solution["status"], "multiple")
        self.assertNotEqual(solution["model"], solution["alternative_model"])

        advanced, required_record, overview = self.run_joint_request(
            remove_difference=True, require_unique=True
        )
        self.assertEqual(required_record["outcome"]["reason"], "parameter_not_uniquely_established")
        self.assertNotEqual(advanced["problem_changes"][0]["effect"], "answered")
        self.assertEqual(overview["root_status"], "open")

    def test_unselected_interpretations_form_required_root_branches(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        request = json.loads((examples / "stage8_interpretations.json").read_text())
        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(AutonomousResearchMethod(),),
                knowledge_dir=knowledge,
            ) as core:
                submitted = core.submit(request, base_dir=examples)
                advanced = core.advance({
                    "study_ref": submitted["study_ref"],
                    "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
                })
                overview = core.inspect({"ref": advanced["state_ref"]})[
                    "research_overview"
                ]["autonomous"]
                plan = overview["plan_generations"][-1]
                root = next(node for node in plan["nodes"] if node["id"] == "root_goal")
                self.assertEqual(
                    {item["id"] for item in overview["interpretations"]},
                    {"shifted_absolute", "identity"},
                )
                self.assertIn("candidate_generation:identity", root["members"])
                self.assertIn("candidate_generation:shifted_absolute", root["members"])
                self.assertEqual(overview["root_status"], "open")
                self.assertIsNotNone(plan["published_state_ref"])

    def test_explicit_interpretation_selection_plans_only_that_branch(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        request = json.loads((examples / "stage8_interpretations.json").read_text())
        request["autonomous"]["selected_interpretation"] = "identity"
        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(AutonomousResearchMethod(),),
                knowledge_dir=knowledge,
            ) as core:
                submitted = core.submit(request, base_dir=examples)
                advanced = core.advance({
                    "study_ref": submitted["study_ref"],
                    "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
                })
                overview = core.inspect({"ref": advanced["state_ref"]})[
                    "research_overview"
                ]["autonomous"]
                plan = overview["plan_generations"][-1]
                root = next(node for node in plan["nodes"] if node["id"] == "root_goal")
                self.assertIn("candidate_generation:identity", root["members"])
                self.assertNotIn("candidate_generation:shifted_absolute", root["members"])
                statuses = {item["id"]: item["status"] for item in overview["interpretations"]}
                self.assertEqual(statuses["identity"], "ready")
                self.assertEqual(statuses["shifted_absolute"], "not_selected")

    def test_root_waits_for_a_valid_candidate_for_each_interpretation(self):
        from kernal.autonomous_input import FAMILY

        examples = Path(__file__).resolve().parents[1] / "examples"

        class CandidateProducer:
            calls = 0

            def describe(self):
                return MethodCapability(
                    "a-test-producer", "1", FAMILY,
                    operations=("supply_candidate",),
                    planning_operations=(
                        PlanningOperation(
                            "supply_candidate", ("candidate_generation",),
                            ("target",), ("candidate",),
                        ),
                    ),
                )

            def ready(self, request):
                return request.contents["spec"].get("route_kind") == "supply_candidate"

            def handle(self, request):
                self.calls += 1
                interpretation = request.contents["spec"]["interpretation_id"]
                body = (
                    ["+", ["ite", ["<", "x", "4"], ["-", "4", "x"], ["-", "x", "4"]], "3"]
                    if interpretation == "shifted_absolute" else "x"
                )
                refs = {name: ref.json() for name, ref in request.refs.items()}
                declarations = (
                    {
                        "local_id": "candidate", "kind": "knowledge",
                        "content": {
                            "role": "ResearchCandidate", "schema": 1,
                            "root_problem_ref": request.root_problem_ref.json(),
                            "route_problem_ref": request.problem_ref.json(),
                            "interpretation_id": interpretation,
                            "assessment": "supported", "body": body,
                            "files": request.contents["spec"]["files"],
                            "open_conditions": [],
                        },
                    },
                    {"local_id": "record", "kind": "evidence", "content": {
                        "role": "StudyRecord", "family": FAMILY, "schema": 1,
                        "task_ref": request.problem_ref.json(), "operation": "supply_candidate",
                        "input_refs": refs,
                    }},
                    {"local_id": "judgment", "kind": "judgment",
                     "target_ref": {"local_id": "candidate"},
                     "assessment": "supports_within_formal_encoding",
                     "claim": "Candidate proposal; the root checker will re-evaluate it.",
                     "basis_refs": [{"local_id": "record"}]},
                )
                return MethodOutcome(
                    "completed", "inconclusive", "Proposed a scoped candidate.",
                    declarations, ("candidate",), ("record",), ("judgment",),
                    "candidate_proposed",
                )

        class CoordinatorOnly(AutonomousResearchMethod):
            def describe(self):
                return replace(super().describe(), operations=(), planning_operations=())

        producer = CandidateProducer()
        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(CoordinatorOnly(), producer),
                knowledge_dir=knowledge,
            ) as core:
                request = json.loads((examples / "stage8_interpretations.json").read_text())
                submitted = core.submit(request, base_dir=examples)
                result = core.run({
                    "study_ref": submitted["study_ref"],
                    "budget": {
                        "max_method_calls": 16,
                        "total_timeout_ms": 60000,
                        "method_timeout_ms": 10000,
                    },
                })
                trace = [
                    (
                        step.get("method_outcome", {}).get("reason"),
                        step.get("problem_changes", [{}])[0].get("problem_ref"),
                        [
                            (
                                core.inspect({"ref": evidence_ref})["content"].get("outcome", {}).get("reason"),
                                list(core.inspect({"ref": evidence_ref})["content"].get("interpretation_evaluations", {})),
                                list(core.inspect({"ref": evidence_ref})["content"].get("accepted_interpretations", {})),
                            )
                            for evidence_ref in step.get("evidence_refs", [])
                        ],
                    )
                    for step in result["steps"]
                ]
                self.assertEqual(result["root_status"], "answered", trace)
                self.assertEqual(len(result["accepted_result_refs"]), 2)
                self.assertEqual(producer.calls, 2)
                generations = result["research"]["plan_generations"]
                self.assertGreaterEqual(len(generations), 2)
                self.assertEqual(generations[1]["parent_ref"], generations[0]["ref"])
                self.assertEqual(
                    {item["status"] for item in result["research"]["interpretations"]},
                    {"accepted"},
                )

    def test_alternative_registered_methods_retain_and_root_check_candidates(self):
        from kernal.autonomous_input import FAMILY

        examples = Path(__file__).resolve().parents[1] / "examples"

        class CandidateMethod:
            def __init__(self, method_id, body):
                self.method_id = method_id
                self.body = body
                self.calls = 0

            def describe(self):
                return MethodCapability(
                    self.method_id, "1", FAMILY,
                    operations=("propose",),
                    planning_operations=(
                        PlanningOperation(
                            "propose", ("candidate_generation",),
                            ("target",), ("candidate",),
                        ),
                    ),
                )

            def ready(self, request):
                return request.contents["spec"].get("route_kind") == "propose"

            def handle(self, request):
                self.calls += 1
                content = request.contents["spec"]
                interpretation = content["interpretation_id"]
                candidate = {
                    "role": "ResearchCandidate", "schema": 1,
                    "root_problem_ref": request.root_problem_ref.json(),
                    "route_problem_ref": request.problem_ref.json(),
                    "interpretation_id": interpretation,
                    "assessment": "supported", "body": self.body,
                    "files": content["files"], "open_conditions": [],
                }
                record = {
                    "role": "StudyRecord", "family": FAMILY, "schema": 1,
                    "task_ref": request.problem_ref.json(),
                    "operation": "propose",
                    "input_refs": {key: ref.json() for key, ref in request.refs.items()},
                }
                return MethodOutcome(
                    "completed", "inconclusive", "Proposed a scoped candidate.",
                    (
                        {"local_id": "candidate", "kind": "knowledge", "content": candidate},
                        {"local_id": "record", "kind": "evidence", "content": record},
                        {"local_id": "judgment", "kind": "judgment",
                         "target_ref": {"local_id": "candidate"},
                         "assessment": "supports_within_formal_encoding",
                         "claim": "Candidate proposal; the root checker re-evaluates it.",
                         "basis_refs": [{"local_id": "record"}]},
                    ),
                    ("candidate",), ("record",), ("judgment",), "candidate_proposed",
                )

        bad = CandidateMethod("bad-candidate", "0")
        good_body = [
            "ite", ["<", "x", "3"], "3",
            ["ite", [">", "x", "7"], "7", "x"],
        ]
        good = CandidateMethod("good-candidate", good_body)
        class CoordinatorOnly(AutonomousResearchMethod):
            def describe(self):
                return replace(super().describe(), operations=(), planning_operations=())

        with tempfile.TemporaryDirectory() as directory:
            knowledge = Path(directory) / "knowledge"
            shutil.copytree(examples / "knowledge", knowledge)
            with ResearchCore(
                Path(directory) / "workspace",
                methods=(CoordinatorOnly(), bad, good),
                knowledge_dir=knowledge,
            ) as core:
                request = json.loads((examples / "autonomous_clamp.json").read_text())
                submitted = core.submit(request, base_dir=examples)
                result = core.run({
                    "study_ref": submitted["study_ref"],
                    "budget": {
                        "max_method_calls": 18,
                        "total_timeout_ms": 50000,
                        "method_timeout_ms": 7000,
                    },
                })
                self.assertEqual(
                    result["root_status"], "answered",
                    (result["stop_reason"], bad.calls, good.calls, [
                        (
                            step.get("method_outcome", {}).get("reason"),
                            [
                                (
                                    core.inspect({"ref": ref})["content"].get("outcome", {}).get("reason"),
                                    core.inspect({"ref": ref})["content"].get("diagnostics", []),
                                )
                                for ref in step.get("evidence_refs", [])
                            ],
                        )
                        for step in result["steps"]
                    ]),
                )
                self.assertGreaterEqual(bad.calls, 1)
                self.assertGreaterEqual(good.calls, 1)
                self.assertGreaterEqual(
                    len(result["research"]["plan_generations"]), 2
                )
                root_record_ref = result["steps"][-1]["evidence_refs"][0]
                accepted = core.inspect({"ref": root_record_ref})["content"]["accepted_candidate"]
                self.assertEqual(
                    core.inspect({"ref": accepted["ref"]})["origin"].split("@")[0],
                    "method:good-candidate",
                )
