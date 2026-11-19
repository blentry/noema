import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from kernal.autonomous_input import FAMILY
from kernal.autonomous_method import AutonomousResearchMethod
from kernal.methods import MethodCapability, MethodOutcome, PlanningOperation
from kernal.plan_inputs import input_refs
from kernal.semantic_session import digest
from kernal.state import ResearchCore, ResearchError


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 20000}


class Coordinator(AutonomousResearchMethod):
    def describe(self):
        return replace(super().describe(), planning_operations=())


class LocalOperation:
    def __init__(self, name, obligation, requires, output):
        self.contract = MethodCapability(
            name, "1", FAMILY, operations=(name,),
            planning_operations=(PlanningOperation(name, (obligation,), (requires,), (output,)),),
        )
        self.name, self.output = name, output
        self.calls = []

    def ready(self, request):
        return request.contents["spec"].get("route_kind") == self.name

    def describe(self):
        return self.contract

    def check_planning_result(self, request, product):
        return product["value"] == request.contents["spec"]["target"]["parameters"]

    def handle(self, request):
        spec = request.contents["spec"]
        bindings = request.contents["planning_inputs"]
        self.calls.append(input_refs(bindings))
        product = {"schema": 1, "root_problem_ref": request.root_problem_ref.json(),
                   "route_problem_ref": request.problem_ref.json(),
                   "interpretation_id": spec["interpretation_id"]}
        if self.output == "candidate":
            endpoints = bindings["joint_bindings"][0]["value"]
            lower, upper = endpoints["lo"], endpoints["hi"]
            body = ["ite", ["<", "x", lower], lower, ["ite", [">", "x", upper], upper, "x"]]
            product.update(role="ResearchCandidate", assessment="supported", body=body,
                           files=spec["files"], open_conditions=[])
        else:
            product.update(role="PlanningResult", product_type=self.output,
                           target_key=digest(spec["target"]), input_refs=input_refs(bindings),
                           value=spec["target"]["parameters"])
        return MethodOutcome("completed", "inconclusive", "Applied a local operation.", (
            {"local_id": "result", "kind": "knowledge", "content": product},
            {"local_id": "basis", "kind": "evidence", "content": {
                "role": "StudyRecord", "family": FAMILY, "schema": 1,
                "input_refs": {name: ref.json() for name, ref in request.refs.items()},
                "task_ref": request.problem_ref.json(), "operation": self.name}},
            {"local_id": "checked", "kind": "judgment", "target_ref": {"local_id": "result"},
             "claim": "Checked bindings in the declared target.", "assessment": "method_support",
             "basis_refs": [{"local_id": "basis"}]},
        ), ("result",), ("basis",), ("checked",), "scoped_operation")


class PlanningDataflowTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Path(temporary.name)
        self.knowledge = self.workspace / "absent"
        self.source = LocalOperation("provide", "bind_parameters", "target", "joint_bindings")
        self.consumer = LocalOperation("consume", "candidate_generation", "joint_bindings", "candidate")
        self.methods = (Coordinator(), self.consumer, self.source)
        self.request = json.loads((EXAMPLES / "autonomous_clamp.json").read_text())

    def test_producer_checked_once_consumer_resumes_with_exact_ref(self):
        with ResearchCore(self.workspace, methods=self.methods, knowledge_dir=self.knowledge) as core:
            study = core.submit(self.request, base_dir=EXAMPLES)["study_ref"]
            step = {"study_ref": study, "budget": BUDGET}
            core.advance(step)
            made = core.advance(step)
            self.assertEqual(len(self.source.calls), 1)
            self.assertEqual(self.consumer.calls, [])
            committed = made["result_refs"][0]
        with ResearchCore(self.workspace, methods=self.methods, knowledge_dir=self.knowledge) as core:
            result = core.run({"study_ref": study})
            self.assertEqual(result["root_status"], "answered", result["stop_reason"])
            self.assertEqual(len(self.source.calls), 1)
            self.assertEqual(self.consumer.calls, [{"joint_bindings": [committed]}])
            edges = core.inspect({"ref": committed})["relations"]
            self.assertTrue(any(core.inspect({"ref": edge})["content"]["relation_type"] == "planning_input"
                                for edge in edges))

    def test_invalid_product_does_not_commit_or_unblock_consumer(self):
        with ResearchCore(self.workspace, methods=self.methods, knowledge_dir=self.knowledge) as core:
            study = core.submit(self.request, base_dir=EXAMPLES)["study_ref"]
            step = {"study_ref": study, "budget": BUDGET}
            initial = core.advance(step)["state_ref"]
            with patch.object(self.source, "check_planning_result", return_value=False):
                with self.assertRaisesRegex(ResearchError, "checked, scoped"):
                    core.advance(step)
            self.assertEqual(core.inspect({"ref": study})["state_ref"], initial)
            self.assertEqual(self.consumer.calls, [])
