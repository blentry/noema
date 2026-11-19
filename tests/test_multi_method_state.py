from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import tempfile
import unittest

from kernal.methods import MethodCapability, MethodOutcome
from kernal.orchestration import _attempt_key, _method_request
from kernal.state import Ref, ResearchCore, ResearchError


def local(name: str) -> dict:
    return {"local_id": name}


def interpretation(name: str, spec: str, target: str, role: str) -> dict:
    return {
        "local_id": name, "kind": "semantic_relation",
        "relation_type": "operational_definition",
        "explanation": "The specification explicitly defines this research question.",
        "participants": [{"role": role, "ref": local(target)},
                         {"role": "spec", "ref": local(spec)}],
    }


def joint_request() -> dict:
    return {
        "goal": {"question": "Use an explicitly interpreted child result."},
        "context": {"name": "software contract"},
        "root_input": {"family": "parent_v1", "refs": {
            "spec": local("parent_spec"),
            "interpretation": local("parent_interpretation"),
            "child": local("child"),
        }},
        "declarations": [
            # The binding and interpretation deliberately use forward references.
            {"local_id": "child", "kind": "problem",
             "content": {"question": "Produce a child result."},
             "method_input": {"family": "child_v1", "refs": {
                 "spec": local("child_spec"),
                 "interpretation": local("child_interpretation"),
             }}},
            interpretation("parent_interpretation", "parent_spec", "$goal", "goal"),
            interpretation("child_interpretation", "child_spec", "child", "problem"),
            {"local_id": "parent_spec", "kind": "knowledge",
             "content": {"family": "parent_v1"}},
            {"local_id": "child_spec", "kind": "knowledge",
             "content": {"family": "child_v1"}},
        ],
    }


def budget() -> dict:
    return {"max_method_calls": 1, "method_timeout_ms": 100}


class RecordingMethod:
    def __init__(self, family: str):
        self.family = family
        self.requests = []

    def describe(self):
        return MethodCapability(self.family, "1", self.family)

    def ready(self, request):
        return self.family != "parent_v1" or "child" in request.child_results

    def handle(self, request):
        self.requests.append(request)
        effect = "conditional_result" if request.condition_refs else "answered"
        return MethodOutcome(
            "checked", effect, "A synthetic contract result.",
            (
                {"local_id": "result", "kind": "knowledge",
                 "content": {"family": self.family, "value": "synthetic"}},
                {"local_id": "evidence", "kind": "evidence",
                 "content": {"role": "synthetic_check"}},
                {"local_id": "judgment", "kind": "judgment",
                 "target_ref": local("result"), "assessment": "synthetic_support",
                 "claim": "A software-contract-only judgment.",
                 "basis_refs": [local("evidence")],
                 "content": {"spec_ref": request.refs["spec"].json(),
                             "condition_refs": [r.json() for r in request.condition_refs]}},
            ), ("result",), ("evidence",), ("judgment",),
        )


class MultiMethodStateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = self.temporary.name

    def test_forward_bindings_select_child_then_parent_and_preserve_inputs(self):
        child, parent = RecordingMethod("child_v1"), RecordingMethod("parent_v1")
        with ResearchCore(self.root, methods=(parent, child)) as core:
            submitted = core.submit(joint_request())
            request = {"study_ref": submitted["study_ref"], "budget": budget()}
            first = core.advance(request)
            self.assertEqual(first["problem_changes"][0]["problem_ref"],
                             submitted["local_refs"]["child"])
            second = core.advance(request)
            self.assertEqual(second["open_problem_refs"], [])
            self.assertEqual(len(child.requests), 1)
            self.assertEqual(len(parent.requests), 1)
            received = parent.requests[0]
            self.assertEqual(received.ref_kinds, {
                "spec": "knowledge", "interpretation": "semantic_relation",
                "child": "problem",
            })
            self.assertEqual(received.child_results["child"][0][0].json(),
                             first["result_refs"][0])
            self.assertEqual(received.child_judgments["child"][0].json(),
                             first["judgment_refs"][0])
            details = received.child_judgment_details["child"][0]
            self.assertEqual(details["target_ref"], first["result_refs"][0])
            self.assertEqual(details["content"]["assessment"], "synthetic_support")
            attempt = core.inspect({"ref": second["attempt_refs"][0]})["content"]
            self.assertIn(first["result_refs"][0], attempt["input_refs"])
            self.assertIn(first["judgment_refs"][0], attempt["input_refs"])
            self.assertEqual(core.advance(request)["state_ref"], second["state_ref"])

    def test_unrelated_or_incorrect_interpretations_roll_back_submission(self):
        variants = []
        wrong_root = joint_request()
        wrong_root["declarations"][1]["participants"][1]["ref"] = local("child_spec")
        variants.append(wrong_root)
        wrong_child = joint_request()
        wrong_child["declarations"][2]["participants"][0]["ref"] = local("$initial_problem")
        variants.append(wrong_child)
        wrong_type = joint_request()
        wrong_type["declarations"][1]["relation_type"] = "candidate_mapping"
        variants.append(wrong_type)
        wrong_kind = joint_request()
        wrong_kind["root_input"]["refs"]["interpretation"] = local("child_spec")
        variants.append(wrong_kind)
        missing = joint_request()
        del missing["root_input"]["refs"]["interpretation"]
        variants.append(missing)
        wrong_assumption = joint_request()
        wrong_assumption["root_input"]["assumption_refs"] = [local("child_spec")]
        variants.append(wrong_assumption)
        with ResearchCore(self.root) as core:
            for request in variants:
                with self.subTest(request=request):
                    with self.assertRaises(ResearchError):
                        core.submit(request)
                    self.assertEqual(core.db.execute("SELECT COUNT(*) FROM studies").fetchone()[0], 0)

    def test_revised_problem_reopens_without_reusing_old_answer(self):
        with ResearchCore(self.root, methods=(RecordingMethod("child_v1"),)) as core:
            submitted = core.submit(joint_request())
            first = core.advance({"study_ref": submitted["study_ref"], "budget": budget()})
            old_child = submitted["local_refs"]["child"]
            old_interpretation = submitted["local_refs"]["child_interpretation"]
            new_child = {
                "local_id": "new_child", "kind": "problem", "revises": old_child,
                "content": {"question": "A revised child question."},
                "method_input": {"family": "child_v1", "refs": {
                    "spec": submitted["local_refs"]["child_spec"],
                    "interpretation": local("new_interpretation"),
                }},
            }
            new_interpretation = interpretation("new_interpretation", "unused", "new_child", "problem")
            new_interpretation["revises"] = old_interpretation
            new_interpretation["participants"][1]["ref"] = submitted["local_refs"]["child_spec"]
            revised = core.submit({"study_ref": submitted["study_ref"],
                                   "declarations": [new_child, new_interpretation]})
            new_ref = revised["local_refs"]["new_child"]
            self.assertEqual(new_ref, {"id": old_child["id"], "revision": 2})
            current = core.inspect({"ref": revised["state_ref"]})
            self.assertIn(new_ref, current["open_problem_refs"])
            self.assertNotIn(old_child, core.inspect({"ref": first["state_ref"]})["open_problem_refs"])
            parent_ref = Ref(**submitted["problem_refs"][0])
            parent_request = _method_request(core, parent_ref, 100, Ref(**revised["state_ref"]))
            self.assertEqual(parent_request.child_results, {})
            self.assertIn("child", _method_request(core, parent_ref, 100,
                                                  Ref(**first["state_ref"])).child_results)

    def test_reframing_with_revised_spec_preserves_old_root_binding(self):
        with ResearchCore(self.root) as core:
            submitted = core.submit(joint_request())
            request = {
                "study_ref": submitted["study_ref"],
                "root_input": {"family": "parent_v1", "refs": {
                    "spec": local("new_spec"),
                    "interpretation": local("new_interpretation"),
                }},
                "declarations": [
                    {"local_id": "new_spec", "kind": "knowledge",
                     "revises": submitted["local_refs"]["parent_spec"],
                     "content": {"family": "parent_v1", "revision_meaning": "changed"}},
                    interpretation("new_interpretation", "new_spec", "$goal", "goal"),
                ],
            }
            revised = core.submit(request)
            current = core.inspect({"ref": revised["state_ref"]})
            self.assertNotIn(submitted["problem_refs"][0], current["open_problem_refs"])
            old_problem = core.inspect({"ref": submitted["problem_refs"][0]})
            self.assertEqual(old_problem["content"]["method_input"]["refs"]["spec"],
                             submitted["local_refs"]["parent_spec"])
            stale = deepcopy(request["root_input"])
            stale["refs"] = {
                "spec": submitted["local_refs"]["parent_spec"],
                "interpretation": submitted["local_refs"]["parent_interpretation"],
            }
            with self.assertRaises(ResearchError):
                core.submit({"study_ref": submitted["study_ref"], "root_input": stale})
            self.assertEqual(core.inspect({"ref": submitted["study_ref"]})["state_ref"],
                             revised["state_ref"])

    def test_conditions_from_interpretation_and_mapping_survive_parent_attempt(self):
        request = joint_request()
        request["declarations"].extend([
            {"local_id": "condition", "kind": "assumption",
             "content": {"statement": "The mapping needs further support."}},
            {"local_id": "mapping", "kind": "semantic_relation",
             "relation_type": "candidate_mapping", "explanation": "A conditional mapping.",
             "participants": [{"role": "source", "ref": local("child_spec")},
                              {"role": "target", "ref": local("parent_spec")}],
             "condition_refs": [local("condition")]},
        ])
        request["root_input"]["refs"]["mapping"] = local("mapping")
        request["declarations"][1]["condition_refs"] = [local("condition")]
        parent = RecordingMethod("parent_v1")
        with ResearchCore(self.root, methods=(parent, RecordingMethod("child_v1"))) as core:
            submitted = core.submit(request)
            advance = {"study_ref": submitted["study_ref"], "budget": budget()}
            core.advance(advance)
            outcome = core.advance(advance)
            self.assertEqual(outcome["problem_changes"][0]["effect"], "conditional_result")
            self.assertIn(submitted["problem_refs"][0], outcome["open_problem_refs"])
            condition = submitted["local_refs"]["condition"]
            self.assertEqual(parent.requests[0].condition_refs, (Ref(**condition),))
            contribution = core.inspect({"ref": outcome["problem_changes"][0]["contribution_ref"]})
            self.assertEqual(contribution["conditions"], [condition])
            attempt = core.inspect({"ref": outcome["attempt_refs"][0]})
            self.assertIn(condition, attempt["content"]["input_refs"])

    def test_conditional_child_is_not_available_as_answered_result(self):
        request = joint_request()
        request["declarations"].append({"local_id": "condition", "kind": "assumption",
                                        "content": {"statement": "A child condition."}})
        request["declarations"][2]["condition_refs"] = [local("condition")]
        parent = RecordingMethod("parent_v1")
        with ResearchCore(self.root, methods=(parent, RecordingMethod("child_v1"))) as core:
            submitted = core.submit(request)
            advance = {"study_ref": submitted["study_ref"], "budget": budget()}
            child = core.advance(advance)
            self.assertEqual(child["problem_changes"][0]["effect"], "conditional_result")
            repeated = core.advance(advance)
            self.assertEqual(repeated["state_ref"], child["state_ref"])
            self.assertEqual(parent.requests, [])
            parent_request = _method_request(core, Ref(**submitted["problem_refs"][0]),
                                             100, Ref(**child["state_ref"]))
            self.assertEqual(parent_request.child_results, {})

    def test_child_judgment_identity_changes_attempt_key(self):
        parent = RecordingMethod("parent_v1")
        with ResearchCore(self.root, methods=(RecordingMethod("child_v1"),)) as core:
            submitted = core.submit(joint_request())
            outcome = core.advance({"study_ref": submitted["study_ref"], "budget": budget()})
            request = _method_request(core, Ref(**submitted["problem_refs"][0]),
                                      100, Ref(**outcome["state_ref"]))
            changed = replace(request, child_judgments={"child": (Ref("another-judgment", 1),)})
            self.assertNotEqual(_attempt_key(request, parent.describe(), budget()),
                                _attempt_key(changed, parent.describe(), budget()))


if __name__ == "__main__":
    unittest.main()
