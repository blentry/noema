from __future__ import annotations

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from kernal.equation import SympyIntegerEquationMethod
from kernal.int_function import Cvc5IntFunctionMethod
from kernal.state import ResearchCore, ResearchError
from kernal.transfer import IntegerFunctionInstantiationMethod


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "joint_clamp.json"
BUDGET = {"max_method_calls": 1, "method_timeout_ms": 15000}


def joint_request() -> dict:
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def declaration(request: dict, name: str) -> dict:
    return next(item for item in request["declarations"] if item["local_id"] == name)


class CountingInstantiation(IntegerFunctionInstantiationMethod):
    def __init__(self):
        self.calls = 0

    def handle(self, request):
        self.calls += 1
        return super().handle(request)


class WrongEquationJudgment(SympyIntegerEquationMethod):
    """A faulty method response exercises the consumer's identity check."""

    def __init__(self, wrong_field: str):
        self.wrong_field = wrong_field

    def handle(self, request):
        outcome = deepcopy(super().handle(request))
        item = next(item for item in outcome.declarations if item["kind"] == "judgment")
        if self.wrong_field == "target_ref":
            item["target_ref"] = request.refs["spec"].json()
        else:
            item["content"]["equation_ref"] = request.refs["interpretation"].json()
        return outcome


class JointMethodTests(unittest.TestCase):
    def make_core(self, equation=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        transfer = CountingInstantiation()
        core = ResearchCore(temporary.name, methods=(
            Cvc5IntFunctionMethod(), equation or SympyIntegerEquationMethod(), transfer,
        ))
        self.addCleanup(core.close)
        return core, transfer

    def advance(self, core, submitted):
        return core.advance({"study_ref": submitted["study_ref"], "budget": BUDGET})

    def content(self, core, ref):
        return core.inspect({"ref": ref})["content"]

    def query(self, core, step):
        return next(self.content(core, ref)["query"] for ref in step["evidence_refs"]
                    if "query" in self.content(core, ref))

    def state(self, core, submitted):
        return core.inspect({"ref": submitted["study_ref"]})["state_ref"]

    def children(self, core, submitted, transfer):
        first = self.advance(core, submitted)
        self.assertEqual(transfer.calls, 0)
        second = self.advance(core, submitted)
        self.assertEqual(transfer.calls, 0)
        return first, second

    def test_three_steps_answer_children_then_root_with_final_source_evidence(self):
        core, transfer = self.make_core()
        submitted = core.submit(joint_request())
        root = submitted["problem_refs"][0]
        function, equation = self.children(core, submitted, transfer)
        self.assertEqual(function["problem_changes"][0]["problem_ref"],
                         submitted["local_refs"]["function_problem"])
        self.assertEqual(equation["problem_changes"][0]["problem_ref"],
                         submitted["local_refs"]["equation_problem"])
        self.assertEqual(equation["open_problem_refs"], [root])
        self.assertEqual(function["problem_changes"][0]["effect"], "answered")
        self.assertEqual(equation["problem_changes"][0]["effect"], "answered")
        function_query = self.query(core, function)
        self.assertEqual(function_query["verification"]["result"], "unsat")
        solution = self.content(core, equation["result_refs"][0])
        self.assertEqual(solution["values"], [{"kind": "math_integer", "decimal": "7"}])
        self.assertTrue(self.query(core, equation)["substitution_checked"])

        completed = self.advance(core, submitted)
        self.assertEqual(transfer.calls, 1)
        self.assertEqual(completed["problem_changes"][0]["problem_ref"], root)
        self.assertEqual(completed["problem_changes"][0]["effect"], "answered")
        self.assertEqual(completed["open_problem_refs"], [])
        final_source = self.content(core, completed["result_refs"][0])["source"]
        final_query = self.query(core, completed)
        self.assertEqual(final_query["verification"]["result"], "unsat")
        self.assertEqual(final_query["verification"]["source"], final_source)
        self.assertEqual(final_query["verification"]["parameters"], ["x"])
        self.assertEqual(final_query["function_ref"], function["result_refs"][0])
        self.assertEqual(final_query["solution_ref"], equation["result_refs"][0])
        self.assertEqual(final_query["mapping_ref"], submitted["local_refs"]["mapping"])
        self.assertEqual(final_query["child_judgment_refs"],
                         function["judgment_refs"] + equation["judgment_refs"])
        judgment = core.inspect({"ref": completed["judgment_refs"][0]})
        self.assertEqual(judgment["target_ref"], completed["result_refs"][0])
        for ref in function["judgment_refs"] + equation["judgment_refs"]:
            self.assertIn(ref, judgment["evidence_refs"])
        self.assertIn(submitted["local_refs"]["mapping"], judgment["evidence_refs"])

        # These examples supplement the recorded universal cvc5 checks above.
        namespace = {}
        exec(self.content(core, function["result_refs"][0])["source"], namespace)
        for args, expected in (((-3, 0, 10), 0), ((5, 0, 10), 5), ((15, 0, 10), 10),
                               ((0, 0, 10), 0), ((10, 0, 10), 10), ((7, 4, 4), 4),
                               ((-3, -5, -2), -3)):
            self.assertEqual(namespace["clamp"](*args), expected)
        exec(final_source, namespace)
        for value, expected in ((-10**100, 3), (3, 3), (4, 4), (7, 7), (10**100, 7)):
            self.assertEqual(namespace["clamp_instance"](value), expected)
        repeated = self.advance(core, submitted)
        self.assertEqual(repeated["state_ref"], completed["state_ref"])
        self.assertEqual(repeated["reason"], "no_applicable_method")
        self.assertEqual(transfer.calls, 1)
        self.assertEqual(core.inspect({"ref": submitted["state_ref"]})["open_problem_refs"],
                         submitted["problem_refs"])

    def test_mapping_condition_preserves_result_but_root_remains_open(self):
        request = joint_request()
        request["declarations"].append({
            "local_id": "mapping_condition", "kind": "assumption",
            "content": {"statement": "The requested interpretation is still conditional."},
        })
        declaration(request, "mapping")["condition_refs"] = [{"local_id": "mapping_condition"}]
        core, transfer = self.make_core()
        submitted = core.submit(request)
        self.children(core, submitted, transfer)
        result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "conditional_result")
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        self.assertEqual(self.query(core, result)["verification"]["result"], "unsat")
        condition = submitted["local_refs"]["mapping_condition"]
        judgment = self.content(core, result["judgment_refs"][0])
        self.assertEqual(judgment["payload"]["condition_refs"], [condition])
        contribution = core.inspect({"ref": result["problem_changes"][0]["contribution_ref"]})
        self.assertEqual(contribution["conditions"], [condition])

    def test_source_domain_failure_keeps_root_open_without_refuting_its_candidate(self):
        request = joint_request()
        declaration(request, "mapping")["content"]["fixed_bindings"]["lo"]["decimal"] = "8"
        core, transfer = self.make_core()
        submitted = core.submit(request)
        self.children(core, submitted, transfer)
        result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        self.assertEqual(self.query(core, result)["applicability"]["result"], "sat")
        self.assertNotIn("verification", self.query(core, result))
        attempt = self.content(core, result["attempt_refs"][0])
        self.assertEqual(attempt["status"], "inapplicable")
        self.assertEqual(attempt["reason"], "source_precondition_not_established")
        evidence = [self.content(core, ref) for ref in result["evidence_refs"]]
        counterexample = next(item for item in evidence
                              if item["role"] == "source_precondition_counterexample")
        self.assertEqual(counterexample["values"]["x"]["kind"], "math_integer")
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(self.query(core, result)["source_precondition"]["args"],
                         [{"op": "int", "decimal": "8"}, {"op": "int", "decimal": "7"}])

    def test_correct_identity_candidate_is_not_refuted_by_failed_source_precondition(self):
        request = joint_request()
        variable = lambda name: {"op": "var", "name": name}
        declaration(request, "function_spec")["content"].update(
            name="identity_source", parameters=["x", "l", "u"],
            precondition={"op": "le", "args": [variable("l"), variable("u")]},
            postcondition={"op": "eq", "args": [variable("result"), variable("x")]},
        )
        declaration(request, "spec")["content"].update(
            name="identity_instance",
            postcondition={"op": "eq", "args": [variable("result"), variable("x")]},
        )
        declaration(request, "equation_spec")["content"].update(
            lhs=variable("h"), rhs={"op": "int", "decimal": "6"},
        )
        declaration(request, "mapping")["content"].update(
            solution_parameter="u", fixed_bindings={"l": {"kind": "math_integer", "decimal": "10"}},
        )
        core, transfer = self.make_core()
        submitted = core.submit(request)
        self.children(core, submitted, transfer)
        result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        query = self.query(core, result)
        self.assertEqual(query["applicability"]["result"], "sat")
        self.assertNotIn("verification", query)
        namespace = {}
        exec(self.content(core, result["result_refs"][0])["source"], namespace)
        for value in (-100, 0, 6, 10, 100):
            self.assertEqual(namespace["identity_instance"](value), value)

    def test_wrong_root_property_is_refuted_only_after_source_domain_passes(self):
        request = joint_request()
        declaration(request, "spec")["content"]["postcondition"] = {
            "op": "eq", "args": [
                {"op": "var", "name": "result"}, {"op": "int", "decimal": "42"},
            ],
        }
        core, transfer = self.make_core()
        submitted = core.submit(request)
        self.children(core, submitted, transfer)
        result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "candidate_refuted")
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        query = self.query(core, result)
        self.assertEqual(query["applicability"]["result"], "unsat")
        self.assertEqual(query["verification"]["result"], "sat")
        self.assertEqual(self.content(core, result["judgment_refs"][0])["assessment"],
                         "refutes_candidate")
        evidence = [self.content(core, ref) for ref in result["evidence_refs"]]
        witness = next(item for item in evidence if item["role"] == "counterexample")
        namespace = {}
        exec(self.content(core, result["result_refs"][0])["source"], namespace)
        self.assertNotEqual(namespace["clamp_instance"](int(witness["values"]["x"]["decimal"])), 42)

    def test_multiple_or_absent_equation_solutions_leave_root_waiting(self):
        h = {"op": "var", "name": "h"}
        for lhs, rhs, status in (
            ({"op": "mul", "args": [h, h]}, {"op": "int", "decimal": "1"}, "multiple"),
            ({"op": "mul", "args": [{"op": "int", "decimal": "2"}, h]},
             {"op": "int", "decimal": "1"}, "no_solution"),
        ):
            with self.subTest(status=status):
                request = joint_request()
                declaration(request, "equation_spec")["content"].update(lhs=lhs, rhs=rhs)
                core, transfer = self.make_core()
                submitted = core.submit(request)
                function, equation = self.children(core, submitted, transfer)
                self.assertEqual(function["problem_changes"][0]["effect"], "answered")
                self.assertEqual(equation["problem_changes"][0]["effect"], "inconclusive")
                self.assertEqual(self.content(core, equation["attempt_refs"][0])["status"], status)
                self.assertEqual(equation["judgment_refs"], [])
                self.assertIn(submitted["problem_refs"][0], equation["open_problem_refs"])
                self.assertIn(submitted["local_refs"]["equation_problem"], equation["open_problem_refs"])
                repeated = self.advance(core, submitted)
                self.assertEqual(repeated["state_ref"], equation["state_ref"])
                self.assertEqual(repeated["reason"], "already_attempted")
                self.assertEqual(transfer.calls, 0)

    def test_unknown_final_check_preserves_candidate_and_reason_without_answer(self):
        core, transfer = self.make_core()
        submitted = core.submit(joint_request())
        self.children(core, submitted, transfer)
        with patch("kernal.transfer.verify_source",
                   side_effect=[("verified", {"result": "unsat"}, None),
                                ("unknown", {"result": "unknown"}, None)]):
            result = self.advance(core, submitted)
        self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        self.assertEqual(len(result["result_refs"]), 1)
        self.assertIn("source", self.content(core, result["result_refs"][0]))
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(self.content(core, result["attempt_refs"][0])["reason"],
                         "verification_unknown")
        self.assertEqual(self.query(core, result)["verification"]["result"], "unknown")
        repeated = self.advance(core, submitted)
        self.assertEqual(repeated["state_ref"], result["state_ref"])
        self.assertEqual(transfer.calls, 1)

    def test_unknown_source_applicability_does_not_attempt_root_verification(self):
        core, transfer = self.make_core()
        submitted = core.submit(joint_request())
        self.children(core, submitted, transfer)
        with patch("kernal.transfer.verify_source",
                   return_value=("unknown", {"result": "unknown"}, None)) as verify:
            result = self.advance(core, submitted)
        self.assertEqual(verify.call_count, 1)
        self.assertEqual(result["problem_changes"][0]["effect"], "inconclusive")
        self.assertEqual(result["open_problem_refs"], [submitted["problem_refs"][0]])
        self.assertEqual(result["judgment_refs"], [])
        self.assertEqual(len(result["result_refs"]), 1)
        self.assertEqual(self.content(core, result["attempt_refs"][0])["reason"],
                         "applicability_unknown")
        self.assertEqual(self.query(core, result)["applicability"]["result"], "unknown")
        self.assertNotIn("verification", self.query(core, result))

    def test_mapping_wrong_object_is_rejected_without_publishing_state(self):
        request = joint_request()
        mapping = declaration(request, "mapping")
        for item in mapping["participants"]:
            if item["role"] == "equation_spec":
                item["ref"] = {"local_id": "function_spec"}
        core, transfer = self.make_core()
        submitted = core.submit(request)
        _, equation = self.children(core, submitted, transfer)
        before = core.inspect({"ref": equation["state_ref"]})
        with self.assertRaisesRegex(ResearchError, "exact equation_spec"):
            self.advance(core, submitted)
        self.assertEqual(self.state(core, submitted), equation["state_ref"])
        self.assertEqual(core.inspect({"ref": equation["state_ref"]}), before)

    def test_mapping_and_decomposition_require_their_declared_relation_kinds(self):
        for name, wrong_kind in (("mapping", "process_link"),
                                 ("decomposition", "semantic_relation")):
            with self.subTest(name=name):
                request = joint_request()
                declaration(request, name)["kind"] = wrong_kind
                core, transfer = self.make_core()
                submitted = core.submit(request)
                _, equation = self.children(core, submitted, transfer)
                before = core.inspect({"ref": equation["state_ref"]})
                with self.assertRaises(ResearchError):
                    self.advance(core, submitted)
                self.assertEqual(self.state(core, submitted), equation["state_ref"])
                self.assertEqual(core.inspect({"ref": equation["state_ref"]}), before)

    def test_wrong_child_judgment_identity_cannot_answer_root_or_publish_state(self):
        for field in ("target_ref", "equation_ref"):
            with self.subTest(field=field):
                core, transfer = self.make_core(WrongEquationJudgment(field))
                submitted = core.submit(joint_request())
                _, equation = self.children(core, submitted, transfer)
                before = core.inspect({"ref": equation["state_ref"]})
                with self.assertRaisesRegex(ResearchError, "exact result and spec"):
                    self.advance(core, submitted)
                self.assertEqual(self.state(core, submitted), equation["state_ref"])
                self.assertEqual(core.inspect({"ref": equation["state_ref"]}), before)

    def test_actual_child_results_and_judgments_are_reused_across_studies(self):
        core, transfer = self.make_core()
        first = core.submit(joint_request())
        function, equation = self.children(core, first, transfer)
        reused = (function["result_refs"] + function["judgment_refs"]
                  + equation["result_refs"] + equation["judgment_refs"])
        original = [core.inspect({"ref": ref}) for ref in reused]
        second = core.submit({
            "goal": {"question": "Reuse the checked function and integer boundary in a new study."},
            "context": {"purpose": "reuse review"},
            "initial_refs": reused,
            "declarations": [{
                "local_id": "reuse", "kind": "semantic_relation",
                "relation_type": "candidate_reuse",
                "explanation": "These exact checked results are available; new applicability is not automatic.",
                "participants": [
                    {"role": "source_function", "ref": function["result_refs"][0]},
                    {"role": "equation_solution", "ref": equation["result_refs"][0]},
                    {"role": "new_goal", "ref": {"local_id": "$goal"}},
                ],
                "basis_refs": function["judgment_refs"] + equation["judgment_refs"],
            }],
        })
        current = core.inspect({"ref": second["state_ref"]})
        members = [item["ref"] for item in current["members"]]
        for ref, original_item in zip(reused, original):
            self.assertIn(ref, members)
            inspected = core.inspect({"ref": ref})
            self.assertEqual(inspected["content"], original_item["content"])
            self.assertEqual(inspected["origin"], original_item["origin"])
            self.assertEqual(inspected["ref"], original_item["ref"])
        self.assertNotEqual(first["study_ref"], second["study_ref"])
        self.assertEqual(current["open_problem_refs"], second["problem_refs"])
        self.assertEqual(self.state(core, first), equation["state_ref"])
        self.assertEqual(transfer.calls, 0)


if __name__ == "__main__":
    unittest.main()
