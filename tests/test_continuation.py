from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import sqlite3
import tempfile
import unittest

from kernal.methods import MethodCapability, MethodOutcome
from kernal.orchestration import _attempt_key, _incorporate, _method_request
from kernal.state import Ref, ResearchCore, ResearchError


def local(name):
    return {"local_id": name}


def request(*, assumed=False, conditional=False):
    declarations = [
        {"local_id": "spec", "kind": "knowledge", "content": {"family": "target_v1"}},
        {"local_id": "interpretation", "kind": "semantic_relation",
         "relation_type": "operational_definition", "explanation": "This specification defines the goal.",
         "participants": [{"role": "goal", "ref": local("$goal")},
                          {"role": "spec", "ref": local("spec")}],
         "condition_refs": [local("condition")] if conditional else []},
    ]
    if assumed or conditional:
        declarations.append({"local_id": "condition", "kind": "assumption",
                             "content": {"statement": "A retained premise."}})
    return {
        "goal": {"question": "Exercise generated research continuation."},
        "context": {"name": "software contract"}, "declarations": declarations,
        "root_input": {"family": "organize_v1", "refs": {
            "spec": local("spec"), "interpretation": local("interpretation"),
        }, "assumption_refs": [local("condition")] if assumed else []},
    }


def budget(timeout=100):
    return {"max_method_calls": 1, "method_timeout_ms": timeout}


class Organizer:
    def __init__(self, change=None):
        self.calls = 0
        self.change = change

    def describe(self):
        return MethodCapability("organize", "1", "organize_v1")

    def ready(self, request):
        return True

    def handle(self, request):
        self.calls += 1
        declarations = []
        for name in ("left", "right"):
            declarations.extend([
                {"local_id": name, "kind": "problem", "content": {"question": name},
                 "method_input": {"family": "child_v1", "refs": {
                     "spec": local(name + "_spec"),
                     "interpretation": local(name + "_interpretation"),
                 }}},
                {"local_id": name + "_spec", "kind": "knowledge",
                 "content": {"family": "child_v1", "name": name}},
                {"local_id": name + "_interpretation", "kind": "semantic_relation",
                 "relation_type": "operational_definition", "explanation": "A child specification.",
                 "participants": [{"role": "problem", "ref": local(name)},
                                  {"role": "spec", "ref": local(name + "_spec")}]},
            ])
        declarations.extend([
            {"local_id": "decomposition", "kind": "process_link",
             "relation_type": "problem_decomposition", "explanation": "Two prerequisites for a later check.",
             "participants": [{"role": "parent", "ref": request.problem_ref.json()},
                              {"role": "left", "ref": local("left")},
                              {"role": "right", "ref": local("right")}]},
            {"local_id": "resume", "kind": "process_link",
             "relation_type": "method_continuation", "explanation": "Resume this exact parent after the children.",
             "participants": [{"role": "problem", "ref": request.problem_ref.json()},
                              {"role": "decomposition", "ref": local("decomposition")}],
             "condition_refs": [ref.json() for ref in request.condition_refs],
             "content": {"method_input": {
                 "family": "resume_v1", "refs": {
                     "spec": request.refs["spec"].json(),
                     "interpretation": request.refs["interpretation"].json(),
                     "left": local("left"), "right": local("right"),
                     "decomposition": local("decomposition"),
                 }, "assumption_refs": [ref.json() for ref in request.assumption_refs],
             }}},
        ])
        if self.change:
            self.change(declarations)
        return MethodOutcome("organized", "decomposed", "The root now has a route.",
                             tuple(declarations), continuation_name="resume")


class Worker:
    def __init__(self, family):
        self.family = family
        self.requests = []

    def describe(self):
        return MethodCapability(self.family, "1", self.family)

    def ready(self, request):
        return self.family != "resume_v1" or {"left", "right"} <= request.child_results.keys()

    def handle(self, request):
        self.requests.append(request)
        return MethodOutcome(
            "checked", "conditional_result" if request.condition_refs else "answered",
            "Synthetic check for the continuation contract.",
            (
                {"local_id": "result", "kind": "knowledge", "content": {"value": self.family}},
                {"local_id": "evidence", "kind": "evidence", "content": {"check": "synthetic"}},
                {"local_id": "judgment", "kind": "judgment", "target_ref": local("result"),
                 "assessment": "synthetic_support", "claim": "A software-contract judgment.",
                 "basis_refs": [local("evidence")],
                 "content": {"condition_refs": [r.json() for r in request.condition_refs]}},
            ), ("result",), ("evidence",), ("judgment",),
        )


def named(declarations, name):
    return next(item for item in declarations if item["local_id"] == name)


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = temporary.name

    def advance(self, core, submitted, timeout=100):
        return core.advance({"study_ref": submitted["study_ref"], "budget": budget(timeout)})

    def count_objects(self, core):
        return core.db.execute("SELECT COUNT(*) FROM object_versions").fetchone()[0]

    def test_generated_children_resume_and_answer_the_same_root(self):
        organizer, child, parent = Organizer(), Worker("child_v1"), Worker("resume_v1")
        with ResearchCore(self.root, methods=(organizer, child, parent)) as core:
            submitted = core.submit(request())
            root = Ref(**submitted["problem_refs"][0])
            original = deepcopy(core._content(root))
            organized = self.advance(core, submitted)
            self.assertEqual(organized["problem_changes"][0]["effect"], "decomposed")
            self.assertEqual(len(organized["created_problem_refs"]), 2)
            self.assertEqual(len(organized["continuation_refs"]), 1)
            self.assertIn(root.json(), organized["open_problem_refs"])
            continuation = Ref(**organized["continuation_refs"][0])
            self.assertEqual(core._continuation(Ref(**organized["state_ref"]), root), continuation)
            self.assertIsNone(core._continuation(Ref(**submitted["state_ref"]), root))
            original_request = _method_request(core, root, 100, Ref(**submitted["state_ref"]))
            resumed = _method_request(core, root, 100, Ref(**organized["state_ref"]))
            self.assertEqual(original_request.family, "organize_v1")
            self.assertIsNone(original_request.continuation_ref)
            self.assertEqual(resumed.family, "resume_v1")
            self.assertEqual(resumed.continuation_ref, continuation)
            stored = core._content(continuation)["method_input"]
            self.assertTrue(all("id" in value for value in stored["refs"].values()))
            self.advance(core, submitted)
            self.advance(core, submitted)
            completed = self.advance(core, submitted)
            self.assertEqual(completed["open_problem_refs"], [])
            self.assertEqual(completed["problem_changes"][0]["problem_ref"], root.json())
            self.assertEqual(core._content(root), original)
            self.assertEqual(organizer.calls, 1)
            self.assertEqual(parent.requests[0].continuation_ref, continuation)
            attempt = core._content(Ref(**completed["attempt_refs"][0]))
            self.assertIn(continuation.json(), attempt["input_refs"])
            self.assertNotEqual(
                _attempt_key(parent.requests[0], parent.describe(), budget()),
                _attempt_key(replace(parent.requests[0], continuation_ref=None), parent.describe(), budget()),
            )
            self.assertEqual(completed["created_problem_refs"], [])
            self.assertEqual(completed["continuation_refs"], [])

    def test_budget_unrelated_update_and_restart_do_not_regenerate_route(self):
        organizer = Organizer()
        with ResearchCore(self.root, methods=(organizer,)) as core:
            submitted = core.submit(request())
            organized = self.advance(core, submitted)
            repeated = self.advance(core, submitted, 900)
            self.assertEqual(repeated["state_ref"], organized["state_ref"])
            self.assertEqual(repeated["created_problem_refs"], [])
            changed = core.submit({"study_ref": submitted["study_ref"], "declarations": [
                {"local_id": "unrelated", "kind": "knowledge", "content": {"note": "unrelated"}},
            ]})
            self.assertEqual(self.advance(core, submitted, 200)["state_ref"], changed["state_ref"])
            self.assertEqual(organizer.calls, 1)
        reopened_organizer = Organizer()
        with ResearchCore(self.root, methods=(reopened_organizer,)) as core:
            self.assertEqual(self.advance(core, submitted, 300)["state_ref"], changed["state_ref"])
            self.assertEqual(reopened_organizer.calls, 0)

    def test_conditions_and_assumptions_survive_continuation_selection(self):
        for assumed, conditional in ((True, False), (False, True), (True, True)):
            with self.subTest(assumed=assumed, conditional=conditional):
                with ResearchCore(self.root, methods=(Organizer(),)) as core:
                    submitted = core.submit(request(assumed=assumed, conditional=conditional))
                    organized = self.advance(core, submitted)
                    resumed = _method_request(core, Ref(**submitted["problem_refs"][0]),
                                              100, Ref(**organized["state_ref"]))
                    condition = Ref(**submitted["local_refs"]["condition"])
                    self.assertEqual(resumed.condition_refs, (condition,))
                    self.assertEqual(resumed.assumption_refs, (condition,) if assumed else ())

    def test_invalid_continuation_rolls_back_all_generated_objects(self):
        def wrong_root(items):
            named(items, "resume")["participants"][0]["ref"] = local("left")

        def changed_spec(items):
            named(items, "resume")["content"]["method_input"]["refs"]["spec"] = local("left_spec")

        def missing_child(items):
            del named(items, "resume")["content"]["method_input"]["refs"]["right"]

        def wrong_decomposition(items):
            named(items, "decomposition")["participants"][0]["ref"] = local("left")

        def missing_condition(items):
            named(items, "resume")["condition_refs"] = []

        def missing_assumption(items):
            named(items, "resume")["content"]["method_input"]["assumption_refs"] = []

        for change in (wrong_root, changed_spec, missing_child, wrong_decomposition,
                       missing_condition, missing_assumption):
            with self.subTest(change=change.__name__):
                with ResearchCore(self.root, methods=(Organizer(change),)) as core:
                    submitted = core.submit(request(assumed=True, conditional=True))
                    count = self.count_objects(core)
                    with self.assertRaises(ResearchError):
                        self.advance(core, submitted)
                    self.assertEqual(self.count_objects(core), count)
                    self.assertEqual(core._study(submitted["study_ref"])[1].json(), submitted["state_ref"])
                    self.assertIsNone(core._continuation(Ref(**submitted["state_ref"]),
                                                         Ref(**submitted["problem_refs"][0])))

    def test_database_failure_rolls_back_route_and_attempt_and_allows_retry(self):
        organizer = Organizer()
        with ResearchCore(self.root, methods=(organizer,)) as core:
            submitted = core.submit(request())
            count = self.count_objects(core)
            core.db.execute("""CREATE TRIGGER reject_continuation BEFORE INSERT ON relations
                WHEN NEW.relation_type = 'method_continuation'
                BEGIN SELECT RAISE(ABORT, 'reject continuation'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.advance(core, submitted)
            self.assertEqual(self.count_objects(core), count)
            self.assertEqual(core.db.execute("SELECT COUNT(*) FROM attempt_index").fetchone()[0], 0)
            core.db.execute("DROP TRIGGER reject_continuation")
            completed = self.advance(core, submitted)
            self.assertEqual(len(completed["continuation_refs"]), 1)

    def test_caller_cannot_publish_or_relabel_a_continuation(self):
        organizer = Organizer()
        with ResearchCore(self.root, methods=(organizer,)) as core:
            submitted = core.submit(request())
            root = Ref(**submitted["problem_refs"][0])
            method_request = _method_request(core, root, 100, Ref(**submitted["state_ref"]))
            declarations = organizer.handle(method_request).declarations
            count = self.count_objects(core)
            with self.assertRaisesRegex(ResearchError, "reserved"):
                core.submit({"study_ref": submitted["study_ref"], "declarations": list(declarations)})
            self.assertEqual(self.count_objects(core), count)
            organized = self.advance(core, submitted)
            with self.assertRaisesRegex(ResearchError, "cannot be revised"):
                core.submit({"study_ref": submitted["study_ref"], "declarations": [{
                    "local_id": "relabeled", "kind": "process_link",
                    "revises": organized["continuation_refs"][0],
                    "relation_type": "not_a_continuation", "explanation": "Attempted relabel.",
                    "participants": [{"role": "problem", "ref": root.json()},
                                     {"role": "other", "ref": submitted["local_refs"]["spec"]}],
                }]})
            self.assertEqual(core._study(submitted["study_ref"])[1].json(), organized["state_ref"])

    def test_second_route_and_stale_organization_cannot_publish(self):
        organizer = Organizer()
        with ResearchCore(self.root, methods=(organizer,)) as core:
            submitted = core.submit(request())
            root = Ref(**submitted["problem_refs"][0])
            old_request = _method_request(core, root, 100, Ref(**submitted["state_ref"]))
            stale_outcome = organizer.handle(old_request)
            organized = self.advance(core, submitted)
            count = self.count_objects(core)
            with self.assertRaisesRegex(ResearchError, "changed before publication"):
                _incorporate(core, Ref(**submitted["study_ref"]), old_request,
                             organizer.describe(), stale_outcome, "another-attempt", budget(500))
            resumed = _method_request(core, root, 100, Ref(**organized["state_ref"]))
            with self.assertRaisesRegex(ResearchError, "second continuation"):
                _incorporate(core, Ref(**submitted["study_ref"]), resumed,
                             organizer.describe(), stale_outcome, "another-attempt", budget(500))
            self.assertEqual(self.count_objects(core), count)
            self.assertEqual(core._study(submitted["study_ref"])[1].json(), organized["state_ref"])

    def test_reframed_root_rejects_in_flight_organization(self):
        organizer = Organizer()
        with ResearchCore(self.root, methods=(organizer,)) as core:
            submitted = core.submit(request())
            method_request = _method_request(core, Ref(**submitted["problem_refs"][0]),
                                             100, Ref(**submitted["state_ref"]))
            outcome = organizer.handle(method_request)
            revised = core.submit({"study_ref": submitted["study_ref"], "context": {"name": "changed"}})
            count = self.count_objects(core)
            with self.assertRaisesRegex(ResearchError, "no longer open"):
                _incorporate(core, Ref(**submitted["study_ref"]), method_request,
                             organizer.describe(), outcome, "stale-attempt", budget())
            self.assertEqual(self.count_objects(core), count)
            self.assertEqual(core._study(submitted["study_ref"])[1].json(), revised["state_ref"])

    def test_decomposed_requires_one_named_continuation(self):
        organizer = Organizer()
        with ResearchCore(self.root) as core:
            submitted = core.submit(request())
            method_request = _method_request(core, Ref(**submitted["problem_refs"][0]),
                                             100, Ref(**submitted["state_ref"]))
            outcome = organizer.handle(method_request)
            for broken in (replace(outcome, continuation_name=None),
                           replace(outcome, contribution="inconclusive")):
                with self.assertRaises(ResearchError):
                    _incorporate(core, Ref(**submitted["study_ref"]), method_request,
                                 organizer.describe(), broken, "bad-attempt", budget())
            self.assertEqual(core._study(submitted["study_ref"])[1].json(), submitted["state_ref"])


if __name__ == "__main__":
    unittest.main()
