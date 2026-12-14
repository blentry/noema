"""Only an independently checked implication may narrow an open question."""

from copy import deepcopy
import unittest

from noema import context, inquiry


CONDITION = {
    "scope": "urn:test:price",
    "relation": "urn:test:at-least",
    "arguments": {"price": "urn:test:price", "threshold": "urn:test:threshold"},
}
GIVEN = {"urn:test:threshold": 3}


def answer(verdict, *, role="author", **changes):
    observed = {
        "question": "urn:test:question", "respondent": "urn:test:operator", "role": role,
        "source": "tariff office", "basis": "official price floor", "conditions": [],
        "verdict": verdict, **changes,
    }
    return {**CONDITION, "given": GIVEN, "observation": observed}


class ConditionTests(unittest.TestCase):
    def setUp(self):
        self.request = {
            "condition": CONDITION, "given": GIVEN, "concept": "urn:test:price",
            "branches": {"pass": {"verdict": "pass", "basis": "certified interval"},
                         "fail": {"verdict": "fail", "basis": "strict alternative"}},
        }
        self.original = {
            "proposition": "urn:test:optimum", "verdict": "unknown",
            "evidence": [{"verdict": "unknown", "checks": ["urn:test:audit"],
                          "event": "urn:test:method", "usable": True,
                          "conditions": [], "questions": [self.request]}],
        }

    def resolve(self, *answers):
        (item,) = inquiry.resolve_conditions([self.original], answers)
        self.assertEqual(item["proposition"], self.original["proposition"])
        self.assertEqual(self.original["verdict"], "unknown")
        return item

    def test_attributed_observation_preserves_the_original_checker_and_basis(self):
        good, bad = answer("pass"), answer("fail")
        self.assertEqual(self.resolve(good, bad)["verdict"], "conflict")
        result = self.resolve(good)
        self.assertEqual(result["verdict"], "pass")
        original, derived = result["evidence"]
        self.assertEqual(derived["checks"], original["checks"])
        self.assertEqual(derived["basis"], "certified interval")
        self.assertEqual(derived["condition_answer"], good)
        self.assertEqual(self.resolve(bad)["verdict"], "fail")
        with self.assertRaises(ValueError):
            self.resolve(answer("pass", source=""))

    def test_ai_and_measurement_limits_survive_an_inference(self):
        result = self.resolve(answer("pass", role="ai", conditions=["check calibration"]))
        self.assertEqual(result["verdict"], "conditional")
        self.assertEqual(result["conditions"], ["check calibration", "urn:test:question"])
        self.original["evidence"][0]["conditions"] = ["model assumption"]
        self.assertEqual(self.resolve(answer("fail"))["conditions"], ["model assumption"])

    def test_a_one_way_criterion_has_no_implicit_converse(self):
        del self.request["branches"]["fail"]
        self.assertEqual(self.resolve(answer("fail"))["verdict"], "unknown")
        self.original["evidence"][0]["usable"] = False
        self.assertEqual(self.resolve(answer("pass"))["verdict"], "unknown")

    def test_altered_threshold_scope_or_argument_cannot_answer_the_condition(self):
        for change in [{"given": {"urn:test:threshold": 1}}, {"scope": "urn:test:other"},
                       {"arguments": {"price": "urn:test:other"}}]:
            self.assertEqual(self.resolve(answer("pass") | change)["verdict"], "unknown")
        self.request["branches"]["pass"]["basis"] = ""
        with self.assertRaises(ValueError):
            inquiry.decision({"verdict": "unknown", "questions": [self.request]})

    def test_checked_price_and_threshold_require_a_concrete_witness(self):
        identity = {**CONDITION, "arguments": {"price": context.digest(5), "threshold": context.digest(3)}}
        evidence = {"usable": True, "checks": ["urn:test:check"], "event": "urn:test:read", "verdict": "pass"}
        proof = {**CONDITION, "identity": identity, "proposition": "urn:noema:proposition:" + context.digest(identity),
                 "verdict": "pass", "direction": "pass", "evidence": [evidence]}
        self.assertEqual(self.resolve(proof)["verdict"], "pass")
        for field, value in (("checks", []), ("usable", False)):
            changed = deepcopy(proof)
            changed["evidence"][0][field] = value
            self.assertEqual(self.resolve(changed)["verdict"], "unknown")
        identity["arguments"]["threshold"] = context.digest(1)
        proof["proposition"] = "urn:noema:proposition:" + context.digest(identity)
        self.assertEqual(self.resolve(proof)["verdict"], "unknown")
