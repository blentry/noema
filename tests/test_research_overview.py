from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch

from kernal.overview import research_overview
from kernal.state import Ref, ResearchCore

from test_continuation import Organizer, request as continuation_request
from test_method_loop import FakeMethod, formal_request, synthetic_outcome
from test_multi_method_state import RecordingMethod, joint_request, local


def ref(value: dict) -> Ref:
    return Ref(value["id"], value["revision"])


def overview(core: ResearchCore, state: dict) -> dict:
    state_ref = ref(state)
    return research_overview(core, state_ref, core._members(state_ref))


def problem(summary: dict, value: dict) -> dict:
    return next(item for item in summary["problems"] if item["problem_ref"] == value)


class ResearchOverviewTests(unittest.TestCase):
    def make_core(self, **kwargs) -> ResearchCore:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        core = ResearchCore(temporary.name, **kwargs)
        self.addCleanup(core.close)
        return core

    def advance(self, core: ResearchCore, submitted: dict, timeout: int = 100) -> dict:
        return core.advance({"study_ref": submitted["study_ref"], "budget": {
            "max_method_calls": 1, "method_timeout_ms": timeout,
        }})

    def test_unbound_legacy_research_has_an_open_root_without_a_plan(self):
        core = self.make_core()
        submitted = core.submit({"goal": {"question": "Research an open question."},
                                 "context": {"name": "unspecified"}})
        result = overview(core, submitted["state_ref"])
        self.assertEqual(result["root_problem_refs"], submitted["problem_refs"])
        root = result["problems"][0]
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["child_problem_refs"], [])
        self.assertEqual(root["waiting_on_problem_refs"], [])
        self.assertEqual(root["condition_refs"], [])
        self.assertIsNone(root["continuation_ref"])
        self.assertIsNone(root["latest_contribution_ref"])
        self.assertIsNone(root["latest_status"])

    def test_only_effective_inputs_describe_children_not_arbitrary_relations(self):
        core = self.make_core()
        request = joint_request()
        request["declarations"].extend([
            {"local_id": "unrelated", "kind": "problem",
             "content": {"question": "An independent research problem."}},
            {"local_id": "unrelated_decomposition", "kind": "process_link",
             "relation_type": "problem_decomposition",
             "explanation": "A declared relation that is not selected as a route.",
             "participants": [{"role": "parent", "ref": local("$initial_problem")},
                              {"role": "child", "ref": local("unrelated")}]},
        ])
        submitted = core.submit(request)
        root = problem(overview(core, submitted["state_ref"]), submitted["problem_refs"][0])
        self.assertEqual(root["child_problem_refs"], [submitted["local_refs"]["child"]])
        self.assertEqual(root["waiting_on_problem_refs"], root["child_problem_refs"])
        self.assertIsNone(root["continuation_ref"])

    def test_child_progress_and_parent_answer_are_scoped_to_each_state(self):
        child, parent = RecordingMethod("child_v1"), RecordingMethod("parent_v1")
        core = self.make_core(methods=(parent, child))
        submitted = core.submit(joint_request())
        initial = overview(core, submitted["state_ref"])
        first = self.advance(core, submitted)
        middle = overview(core, first["state_ref"])
        child_ref = submitted["local_refs"]["child"]
        root_ref = submitted["problem_refs"][0]
        child_entry = problem(middle, child_ref)
        self.assertEqual(child_entry["status"], "answered")
        self.assertEqual(child_entry["latest_status"], "checked")
        self.assertEqual(child_entry["latest_effect"], "answered")
        self.assertEqual(child_entry["latest_attempt_ref"], first["attempt_refs"][0])
        self.assertEqual(child_entry["result_refs"], first["result_refs"])
        self.assertEqual(child_entry["judgment_refs"], first["judgment_refs"])
        self.assertEqual(child_entry["evidence_refs"], first["evidence_refs"])
        self.assertEqual(problem(middle, root_ref)["waiting_on_problem_refs"], [])
        self.assertEqual(problem(middle, root_ref)["status"], "open")

        second = self.advance(core, submitted)
        final = overview(core, second["state_ref"])
        self.assertEqual(problem(final, root_ref)["status"], "answered")
        self.assertEqual(problem(final, root_ref)["waiting_on_problem_refs"], [])
        self.assertEqual(problem(final, root_ref)["result_refs"], second["result_refs"])
        self.assertEqual(overview(core, submitted["state_ref"]), initial)
        self.assertEqual(overview(core, first["state_ref"]), middle)

    def test_latest_attempt_reason_comes_from_that_states_contribution(self):
        method = FakeMethod(synthetic_outcome("unknown", "inconclusive", reason="first_unknown"))
        core = self.make_core(method=method)
        submitted = core.submit(formal_request())
        first = self.advance(core, submitted, 100)
        method.outcome = synthetic_outcome("unknown", "inconclusive", reason="later_timeout")
        second = self.advance(core, submitted, 200)
        root_ref = submitted["problem_refs"][0]
        earlier = problem(overview(core, first["state_ref"]), root_ref)
        later = problem(overview(core, second["state_ref"]), root_ref)
        self.assertEqual(earlier["latest_reason"], "first_unknown")
        self.assertEqual(later["latest_reason"], "later_timeout")
        self.assertEqual(earlier["latest_attempt_ref"], first["attempt_refs"][0])
        self.assertEqual(later["latest_attempt_ref"], second["attempt_refs"][0])
        self.assertEqual(earlier["evidence_refs"], first["evidence_refs"])
        self.assertEqual(later["evidence_refs"], second["evidence_refs"])

    def test_generated_route_and_its_conditions_do_not_appear_in_earlier_states(self):
        def add_route_condition(declarations):
            declarations.append({"local_id": "route_condition", "kind": "assumption",
                                 "content": {"claim": "A premise of this route."}})
            continuation = next(item for item in declarations if item["local_id"] == "resume")
            continuation["condition_refs"] = [local("route_condition")]

        core = self.make_core(methods=(Organizer(change=add_route_condition),))
        submitted = core.submit(continuation_request())
        initial = overview(core, submitted["state_ref"])
        root_ref = submitted["problem_refs"][0]
        self.assertEqual(problem(initial, root_ref)["child_problem_refs"], [])
        self.assertEqual(problem(initial, root_ref)["condition_refs"], [])
        organized = self.advance(core, submitted)
        root = problem(overview(core, organized["state_ref"]), root_ref)
        self.assertEqual(root["status"], "open")
        self.assertEqual(root["latest_status"], "organized")
        self.assertEqual(root["latest_effect"], "decomposed")
        self.assertEqual(root["continuation_ref"], organized["continuation_refs"][0])
        self.assertEqual(root["child_problem_refs"], organized["created_problem_refs"])
        self.assertEqual(root["waiting_on_problem_refs"], organized["created_problem_refs"])
        conditions = core.inspect({"ref": root["continuation_ref"]})["conditions"]
        self.assertEqual(len(conditions), 1)
        self.assertEqual(root["condition_refs"], conditions)
        self.assertEqual(overview(core, submitted["state_ref"]), initial)

    def test_later_judgments_about_a_result_do_not_leak_through_backlinks(self):
        method = FakeMethod(synthetic_outcome("verified", "answered", candidate=True))
        core = self.make_core(method=method)
        submitted = core.submit(formal_request())
        advanced = self.advance(core, submitted)
        original = overview(core, advanced["state_ref"])
        elsewhere = core.submit({
            "goal": {"question": "Reevaluate an existing result elsewhere."},
            "context": {"name": "another context"},
            "declarations": [{
                "local_id": "later_judgment", "kind": "judgment",
                "target_ref": advanced["result_refs"][0],
                "assessment": "unrelated_assessment", "claim": "A separate declaration.",
                "basis_refs": advanced["evidence_refs"],
            }],
        })
        global_judgments = core.inspect({"ref": advanced["result_refs"][0]})["judgment_refs"]
        self.assertIn(elsewhere["local_refs"]["later_judgment"], global_judgments)
        self.assertEqual(overview(core, advanced["state_ref"]), original)
        root = problem(original, submitted["problem_refs"][0])
        self.assertEqual(root["judgment_refs"], advanced["judgment_refs"])

    def test_conditional_child_remains_visible_as_an_open_dependency(self):
        request = joint_request()
        request["declarations"].append({
            "local_id": "condition", "kind": "assumption", "content": {"claim": "A premise."},
        })
        interpretation = next(item for item in request["declarations"]
                              if item["local_id"] == "child_interpretation")
        interpretation["condition_refs"] = [local("condition")]
        core = self.make_core(methods=(RecordingMethod("child_v1"),))
        submitted = core.submit(request)
        advanced = self.advance(core, submitted)
        result = overview(core, advanced["state_ref"])
        child_ref = submitted["local_refs"]["child"]
        child = problem(result, child_ref)
        self.assertEqual(child["status"], "open")
        self.assertEqual(child["latest_effect"], "conditional_result")
        self.assertEqual(child["condition_refs"], [submitted["local_refs"]["condition"]])
        self.assertEqual(problem(result, submitted["problem_refs"][0])
                         ["waiting_on_problem_refs"], [child_ref])

    def test_superseded_root_is_not_presented_as_waiting_for_old_children(self):
        core = self.make_core()
        submitted = core.submit(joint_request())
        reframed = core.submit({"study_ref": submitted["study_ref"],
                                "goal": {"question": "A new research goal."}})
        result = overview(core, reframed["state_ref"])
        previous_root = problem(result, submitted["problem_refs"][0])
        self.assertEqual(previous_root["status"], "superseded")
        self.assertEqual(previous_root["waiting_on_problem_refs"], [])
        self.assertEqual(previous_root["unavailable_problem_refs"], [])
        new_roots = [item for item in reframed["problem_refs"]
                     if item not in submitted["problem_refs"]]
        self.assertEqual(len(new_roots), 1)
        self.assertEqual(result["root_problem_refs"], new_roots)

    def test_changed_child_version_does_not_inherit_or_replace_old_dependency(self):
        core = self.make_core(methods=(RecordingMethod("child_v1"),))
        submitted = core.submit(joint_request())
        answered = self.advance(core, submitted)
        original_child = submitted["local_refs"]["child"]
        revised = core.submit({"study_ref": submitted["study_ref"], "declarations": [{
            "local_id": "revised_child", "kind": "problem", "revises": original_child,
            "content": {"question": "A different child problem."},
        }]})
        result = overview(core, revised["state_ref"])
        root = problem(result, submitted["problem_refs"][0])
        self.assertEqual(root["child_problem_refs"], [original_child])
        self.assertEqual(root["waiting_on_problem_refs"], [])
        self.assertEqual(root["unavailable_problem_refs"], [original_child])
        current_child = problem(result, revised["local_refs"]["revised_child"])
        self.assertEqual(current_child["status"], "open")
        self.assertIsNone(current_child["latest_attempt_ref"])
        self.assertEqual(problem(overview(core, answered["state_ref"]), original_child)
                         ["status"], "answered")

    def test_inspection_performs_no_method_selection_or_execution_and_no_writes(self):
        child, parent = RecordingMethod("child_v1"), RecordingMethod("parent_v1")
        core = self.make_core(methods=(parent, child))
        submitted = core.submit(joint_request())
        before = core.db.total_changes
        with patch.object(parent, "ready", side_effect=AssertionError("must not select")), \
                patch.object(child, "ready", side_effect=AssertionError("must not select")), \
                patch.object(parent, "handle", side_effect=AssertionError("must not execute")), \
                patch.object(child, "handle", side_effect=AssertionError("must not execute")):
            direct = overview(core, submitted["state_ref"])
            self.assertEqual(core.inspect({"ref": submitted["state_ref"]})
                             ["research_overview"], direct)
            self.assertEqual(core.inspect({"ref": submitted["study_ref"]})
                             ["research_overview"], direct)
        self.assertEqual(core.db.total_changes, before)


if __name__ == "__main__":
    unittest.main()
