from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from kernal.int_function import Cvc5IntFunctionMethod, _outcome, verify_source
from kernal.orchestration import _attempt_key, _incorporate, _method_request
from kernal.reassessment import IntegerConditionReassessmentMethod, _check_formula
from kernal.state import Ref, ResearchCore, ResearchError

from reassessment_fixtures import BUDGET, advance, candidate, claim, declaration, methods, request


class ReassessmentStateTests(unittest.TestCase):
    def make_core(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        core = ResearchCore(directory.name, methods=methods())
        self.addCleanup(core.close)
        return core

    def current(self, core, submitted):
        return core._study(submitted["study_ref"])[1]

    def method_request(self, core, submitted):
        return _method_request(core, Ref(**submitted["problem_refs"][0]),
                               BUDGET["method_timeout_ms"], self.current(core, submitted))

    def objects(self, core):
        return core.db.execute("SELECT COUNT(*) FROM object_versions").fetchone()[0]

    def test_claims_freeze_source_and_duplicate_submission_is_idempotent(self):
        core = self.make_core()
        submitted, original = candidate(core)
        self.assertEqual(submitted["condition_claim_refs"], [])
        first = claim(core, submitted, "upper_condition", "upper_condition")
        self.assertEqual(len(first["condition_claim_refs"]), 1)
        repeat = claim(core, submitted, "upper_condition")
        self.assertEqual(repeat["state_ref"], first["state_ref"])
        self.assertEqual(repeat["condition_claim_refs"], first["condition_claim_refs"])
        check = self.method_request(core, submitted)
        self.assertEqual(check.family, "int_condition_reassessment_v1")
        self.assertEqual(check.reassessment.candidate_ref.json(), original["result_refs"][0])
        self.assertEqual(check.reassessment.original_judgment_ref.json(), original["judgment_refs"][0])
        self.assertEqual(check.reassessment.original_contribution_ref.json(),
                         original["problem_changes"][0]["contribution_ref"])
        old = _method_request(core, check.problem_ref, 100, Ref(**original["state_ref"]))
        self.assertIsNone(old.reassessment)
        record = core.inspect({"ref": first["condition_claim_refs"][0]})
        self.assertEqual(record["origin"], "caller")
        self.assertEqual(record["content"]["payload"]["candidate_ref"], original["result_refs"][0])
        self.assertEqual(core.db.execute("PRAGMA user_version").fetchone()[0], 3)

    def test_claim_submission_rejects_domain_overrides_local_refs_and_wrong_conditions(self):
        core = self.make_core()
        submitted, original = candidate(core)
        valid = {"problem_ref": submitted["problem_refs"][0],
                 "condition_ref": submitted["local_refs"]["upper_condition"]}
        invalid = [
            {**valid, "scope": {}},
            {**valid, "candidate_ref": original["result_refs"][0]},
            {**valid, "condition_ref": {"local_id": "upper_condition"}},
            {**valid, "condition_ref": submitted["local_refs"]["spec"]},
            {**valid, "problem_ref": {**submitted["problem_refs"][0], "revision": 2}},
        ]
        count = self.objects(core)
        for item in invalid:
            with self.subTest(item=item):
                with self.assertRaises(ResearchError):
                    core.submit({"study_ref": submitted["study_ref"], "condition_claims": [valid, item]})
                self.assertEqual(self.objects(core), count)
                self.assertEqual(self.current(core, submitted).json(), original["state_ref"])
        with self.assertRaisesRegex(ResearchError, "cannot create or revise"):
            core.submit({"study_ref": submitted["study_ref"], "condition_claims": [valid],
                         "context": {"changed": True}})

    def test_claim_requires_a_conditional_candidate_of_an_open_root(self):
        core = self.make_core()
        submitted = core.submit(request())
        with self.assertRaisesRegex(ResearchError, "existing conditional"):
            claim(core, submitted, "upper_condition")
        original = advance(core, submitted)
        claim(core, submitted, "upper_condition", "lower_condition")
        advance(core, submitted)
        with self.assertRaisesRegex(ResearchError, "open root"):
            claim(core, submitted, "upper_condition")
        self.assertEqual(core._content(Ref(**original["result_refs"][0]))["language"], "python_int_expr_v1")

    def test_raw_claim_records_and_claim_revisions_are_not_public_input(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        added = claim(core, submitted, "upper_condition")
        recorded = core.inspect({"ref": added["condition_claim_refs"][0]})
        definition = {
            "local_id": "forged", "kind": "process_link", "relation_type": "condition_check_request",
            "explanation": "A raw request must not bypass the dedicated input contract.",
            "participants": recorded["content"]["participants"],
            "content": recorded["content"]["payload"],
        }
        with self.assertRaisesRegex(ResearchError, "reserved"):
            core.submit({"study_ref": submitted["study_ref"], "declarations": [definition]})
        definition.update(revises=added["condition_claim_refs"][0], relation_type="ordinary_process_link")
        with self.assertRaisesRegex(ResearchError, "cannot be revised"):
            core.submit({"study_ref": submitted["study_ref"], "declarations": [definition]})
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])

    def test_frozen_check_requests_cannot_activate_another_study(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        added = claim(core, submitted, "upper_condition")
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "cannot be imported"):
            core.submit({"goal": {"question": "another goal"}, "context": {"name": "another context"},
                         "initial_refs": [submitted["problem_refs"][0], added["condition_claim_refs"][0]]})
        self.assertEqual(self.objects(core), count)

    def test_caller_owned_lookalike_proofs_are_not_cached(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        claim(core, submitted, "upper_condition")
        current = self.method_request(core, submitted)
        outcome = IntegerConditionReassessmentMethod().handle(current)
        # The same payloads submitted by the caller are observations, not local checker results.
        core.submit({"study_ref": submitted["study_ref"], "declarations": list(outcome.declarations)})
        after = self.method_request(core, submitted)
        self.assertEqual(after.reassessment.supports, {})
        self.assertIsNone(after.reassessment.domain_evidence_ref)
        self.assertEqual(after.reassessment.condition_evaluations, {})
        self.assertEqual(after.reassessment.previous_attempts, ())
        with patch("kernal.reassessment._check_formula", wraps=_check_formula) as checker:
            advance(core, submitted)
        self.assertEqual(checker.call_count, 2)

    def test_support_only_or_changed_scientific_evidence_cannot_answer_root(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        claimed = claim(core, submitted, "upper_condition", "lower_condition")
        current = self.method_request(core, submitted)
        method = IntegerConditionReassessmentMethod()
        correct = method.handle(current)

        def changed(local_id, mutate):
            declarations = deepcopy(list(correct.declarations))
            item = next(item for item in declarations if item["local_id"] == local_id)
            mutate(item)
            return replace(correct, declarations=tuple(declarations))

        cases = [
            replace(correct, declarations=tuple(item for item in correct.declarations
                                                if item["local_id"] != "candidate_judgment"),
                    judgment_names=tuple(name for name in correct.judgment_names if name != "candidate_judgment")),
            replace(correct, condition_supports=correct.condition_supports[:1]),
            replace(correct, existing_result_refs=(current.refs["spec"],)),
            changed("source_check", lambda item: item["content"]["query"].update(source="def replacement(x): return 0")),
            changed("source_check", lambda item: item["content"]["query"].update(precondition={"op": "bool", "value": False})),
            changed("root_domain", lambda item: item["content"].update(result="unsat")),
            changed("condition_query_0", lambda item: item["content"].update(condition={"op": "bool", "value": True})),
            changed("candidate_judgment", lambda item: item["content"]["scope"].update(problem_ref={"id": "other-root", "revision": 1})),
        ]
        count = self.objects(core)
        for index, outcome in enumerate(cases):
            with self.subTest(case=index):
                with self.assertRaises(ResearchError):
                    _incorporate(core, Ref(**submitted["study_ref"]), current,
                                 method.describe(), outcome, f"invalid-{index}", BUDGET)
                self.assertEqual(self.objects(core), count)
                self.assertEqual(self.current(core, submitted).json(), claimed["state_ref"])

    def test_methods_outputs_do_not_change_same_claim_set_attempt_identity(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        claim(core, submitted, "upper_condition")
        method = IntegerConditionReassessmentMethod()
        before = self.method_request(core, submitted)
        first_key = _attempt_key(before, method.describe(), BUDGET)
        partial = advance(core, submitted)
        after = self.method_request(core, submitted)
        self.assertTrue(after.reassessment.supports)
        self.assertEqual(first_key, _attempt_key(after, method.describe(), BUDGET))
        self.assertEqual(after.reassessment.pending_claim_refs, ())
        unrelated = core.submit({"study_ref": submitted["study_ref"], "declarations": [
            {"local_id": "unrelated", "kind": "knowledge", "content": {"note": "not a new check request"}},
        ]})
        with patch("kernal.reassessment.IntegerConditionReassessmentMethod.handle", side_effect=AssertionError("must not self-trigger")):
            self.assertEqual(advance(core, submitted)["state_ref"], unrelated["state_ref"])
            self.assertEqual(advance(core, submitted, 16000)["state_ref"], unrelated["state_ref"])
        added = claim(core, submitted, "lower_condition")
        newer = self.method_request(core, submitted)
        self.assertNotEqual(first_key, _attempt_key(newer, method.describe(), BUDGET))
        self.assertEqual([ref.json() for ref in newer.reassessment.pending_claim_refs], added["condition_claim_refs"])
        self.assertNotEqual(added["state_ref"], partial["state_ref"])

    def test_new_claim_rejects_an_in_flight_older_claim_set(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        claim(core, submitted, "upper_condition")
        current = self.method_request(core, submitted)
        method = IntegerConditionReassessmentMethod()
        pending = method.handle(current)
        added = claim(core, submitted, "lower_condition")
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "changed before publication"):
            _incorporate(core, Ref(**submitted["study_ref"]), current, method.describe(), pending,
                         _attempt_key(current, method.describe(), BUDGET), BUDGET)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])
        self.assertEqual(advance(core, submitted)["open_problem_refs"], [])

    def test_first_claim_rejects_in_flight_reconstruction_of_another_candidate(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        old = self.method_request(core, submitted)
        constructor = Cvc5IntFunctionMethod()
        stale = constructor.handle(old)
        added = claim(core, submitted, "upper_condition")
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "changed before publication"):
            _incorporate(core, Ref(**submitted["study_ref"]), old, constructor.describe(), stale,
                         "stale-construction", BUDGET)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])

    def test_database_failure_does_not_publish_partial_support_or_consume_claims(self):
        core = self.make_core()
        submitted, _ = candidate(core)
        added = claim(core, submitted, "upper_condition", "lower_condition")
        count = self.objects(core)
        core.db.execute("""CREATE TRIGGER reject_condition BEFORE INSERT ON judgments
            WHEN NEW.assessment = 'supports_condition_on_root_domain'
            BEGIN SELECT RAISE(ABORT, 'reject condition'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            advance(core, submitted)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])
        current = self.method_request(core, submitted)
        self.assertEqual(current.reassessment.supports, {})
        self.assertEqual(current.reassessment.previous_attempts, ())
        self.assertEqual(current.reassessment.pending_claim_refs, current.reassessment.claim_refs)
        core.db.execute("DROP TRIGGER reject_condition")
        self.assertEqual(advance(core, submitted)["open_problem_refs"], [])

    def test_restart_preserves_frozen_source_and_nonretryable_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            with ResearchCore(directory, methods=methods()) as core:
                submitted, original = candidate(core)
                first_claim = claim(core, submitted, "upper_condition")
                partial = advance(core, submitted)
            with ResearchCore(directory, methods=methods()) as core:
                current = self.method_request(core, submitted)
                self.assertEqual(current.reassessment.candidate_ref.json(), original["result_refs"][0])
                self.assertEqual([ref.json() for ref in current.reassessment.claim_refs], first_claim["condition_claim_refs"])
                self.assertEqual(advance(core, submitted, 17000)["state_ref"], partial["state_ref"])
                claim(core, submitted, "lower_condition")
                done = advance(core, submitted)
                self.assertEqual(done["result_refs"], original["result_refs"])
                self.assertEqual(done["open_problem_refs"], [])

    def test_method_cannot_narrow_mutable_root_precondition_before_checking(self):
        class ConditionalZero(Cvc5IntFunctionMethod):
            def handle(self, value):
                source = "def identity(x):\n    return 0\n"
                status, query, _ = verify_source(value.contents["spec"], source, "identity",
                                                 ["x"], 10000, value.assumptions)
                if status != "verified":
                    raise AssertionError("the original candidate must be genuinely conditional")
                return _outcome(value, status, "conditional_result", {"verification": query},
                                source=source, expression={"op": "int", "decimal": "0"})

        class NarrowingMethod(IntegerConditionReassessmentMethod):
            def handle(self, value):
                value.contents["spec"]["precondition"] = deepcopy(
                    value.reassessment.conditions[value.condition_refs[0]]["expression"]
                )
                return super().handle(value)

        value = request()
        declaration(value, "spec")["content"]["precondition"] = {"op": "bool", "value": True}
        declaration(value, "upper_condition")["content"]["expression"] = {
            "op": "eq", "args": [{"op": "var", "name": "x"}, {"op": "int", "decimal": "0"}],
        }
        value["formal_input"]["assumption_refs"] = [{"local_id": "upper_condition"}]
        core = self.make_core()
        core.methods = (ConditionalZero(), NarrowingMethod())
        submitted, original = candidate(core, value=value)
        added = claim(core, submitted, "upper_condition")
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "specification differs from its immutable"):
            advance(core, submitted)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])
        stored_spec = core._content(Ref(**submitted["local_refs"]["spec"]))
        source = core._content(Ref(**original["result_refs"][0]))["source"]
        self.assertEqual(verify_source(stored_spec, source, "identity", ["x"], 10000)[0], "refuted")

    def test_method_cannot_check_a_changed_candidate_copy_under_the_old_reference(self):
        class ChangingSource(IntegerConditionReassessmentMethod):
            def handle(self, value):
                value.reassessment.candidate["source"] = "def identity(x):\n    return 0\n"
                return super().handle(value)

        core = self.make_core()
        submitted, original = candidate(core)
        source = deepcopy(core._content(Ref(**original["result_refs"][0])))
        added = claim(core, submitted, "upper_condition", "lower_condition")
        core.methods = (ChangingSource(),)
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "candidate differs from its immutable"):
            advance(core, submitted)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])
        self.assertEqual(core._content(Ref(**original["result_refs"][0])), source)

    def test_method_cannot_prove_a_changed_condition_copy_under_the_original_reference(self):
        class ChangingCondition(IntegerConditionReassessmentMethod):
            def handle(self, value):
                condition = value.reassessment.requested_conditions[0]
                value.reassessment.conditions[condition]["expression"] = {"op": "bool", "value": True}
                return super().handle(value)

        value = request()
        declaration(value, "upper_condition")["content"]["expression"] = {
            "op": "eq", "args": [{"op": "var", "name": "x"}, {"op": "int", "decimal": "0"}],
        }
        core = self.make_core()
        submitted, _ = candidate(core, value=value)
        condition = Ref(**submitted["local_refs"]["upper_condition"])
        original = deepcopy(core._content(condition))
        added = claim(core, submitted, "upper_condition", "lower_condition")
        core.methods = (ChangingCondition(),)
        count = self.objects(core)
        with self.assertRaisesRegex(ResearchError, "conditions differ from their immutable"):
            advance(core, submitted)
        self.assertEqual(self.objects(core), count)
        self.assertEqual(self.current(core, submitted).json(), added["state_ref"])
        self.assertEqual(core._content(condition), original)


if __name__ == "__main__":
    unittest.main()
