"""A finite comparison keeps alternatives, observations and evidence separate."""

from copy import deepcopy
import unittest

from noema import studies
from tests.support.vocabulary import BASE, ProtocolCase


CHOICE = BASE + "controller"
LOAD = BASE + "load"
METER = BASE + "meter"
REPORT = BASE + "performance"
LIMIT = BASE + "error"


def question():
    return {
        "request": "compare",
        "want": [REPORT],
        "study": {
            "choice": CHOICE,
            "scenarios": [
                {"name": BASE + name, "given": {LOAD: load, METER: load}, "available": [METER]}
                for name, load in [("low", 1), ("high", 4)]
            ],
            "options": [
                {"name": BASE + name, "given": {CHOICE: gain}}
                for name, gain in [("first", 1), ("second", 4)]
            ],
            "depends_on": [METER],
            "metrics": [
                {"name": LIMIT, "output": REPORT, "pointer": "/error", "unitCode": "K", "max": 1}
            ],
        },
    }


def observations(p):
    rows = []
    for i, task in enumerate(studies.expand(p)):
        given = {s["concept"]: s["value"] for s in task["given"]}
        rows.append(
            {
                "status": "completed",
                "accepted": True,
                "study_context": task["study_context"],
                "plans": [BASE + f"plan/{i}"],
                "executions": [BASE + f"run/{i}"],
                "outputs": {REPORT: {"error": abs(given[LOAD] - given[CHOICE])}},
            }
        )
    return rows


class StudyTests(unittest.TestCase):
    def test_same_observation_requires_the_same_choice(self):
        p = question()
        study = p["study"]
        for case in study["scenarios"]:
            case["given"][METER] = 7
        rows = observations(p)
        result = studies.compare(study, rows)
        self.assertEqual(result["shared"]["verdict"], "fail")
        self.assertEqual(result["per_scenario"]["verdict"], "pass")
        self.assertEqual(result["adjustable"]["verdict"], "fail")
        self.assertEqual(result["verdict"], "fail")
        self.assertTrue(studies.check(study, rows, result))
        study["depends_on"] = []
        self.assertEqual(studies.compare(study, observations(p))["verdict"], "fail")

    def test_refuse_future_or_unnamed_information_and_cross_case_changes(self):
        for key in (LOAD, REPORT, BASE + "not_observed"):
            p = question()
            p["study"]["depends_on"] = [key]
            with self.assertRaisesRegex(ValueError, "available"):
                studies.expand(p)
        p = question()
        p["study"]["scenarios"][1]["given"][CHOICE] = 4
        with self.assertRaises(ValueError):
            studies.expand(p)
        p = question()
        p["study"]["scenarios"][1]["available"] = []
        with self.assertRaisesRegex(ValueError, "available"):
            studies.expand(p)

    def test_incomplete_runs_and_failed_checks_are_not_counterexamples(self):
        p = question()
        study, rows = p["study"], observations(p)
        for field, value in [
            ("status", "limit"),
            ("accepted", False),
            ("accepted", None),
            ("conditions", ["outside surveyed range"]),
            ("outputs", {}),
            ("outputs", {REPORT: {"error": True}}),
        ]:
            copy = deepcopy(rows)
            copy[0][field] = value
            result = studies.compare(study, copy)
            self.assertFalse(result["complete"])
            self.assertEqual(result["verdict"], "unknown")
        result = studies.compare(study, rows[:1])
        self.assertFalse(result["complete"])
        self.assertEqual(result["verdict"], "unknown")
        self.assertEqual(len(result["remaining"]), 3)

    def test_no_authorized_tradeoff_or_unbounded_automatic_search(self):
        p = question()
        study = p["study"]
        del study["metrics"][0]["max"]
        result = studies.compare(study, observations(p))
        self.assertTrue(result["complete"])
        self.assertIsNone(result["verdict"])
        self.assertEqual(len(result["rows"]), 4)
        study["options"].extend({"name": BASE + str(i), "given": {CHOICE: i}} for i in (7, 9))
        with self.assertRaisesRegex(ValueError, "limit"):
            studies.expand(p)
        study["limit"] = 4
        self.assertEqual(len(studies.expand(p)), 8)

    def test_verify_rejects_substitution_and_tampering(self):
        p = question()
        study, rows = p["study"], observations(p)
        answer = studies.compare(study, rows)
        self.assertEqual(answer["verdict"], "pass")
        with self.assertRaises(ValueError):
            studies.check(study, rows[::-1], answer)
        reused = deepcopy(rows)
        reused[-1]["executions"] = rows[0]["executions"]
        with self.assertRaises(ValueError):
            studies.compare(study, reused)
        answer["shared"]["verdict"] = "pass"
        with self.assertRaises(ValueError):
            studies.check(study, rows, answer)
        answer = studies.compare(study, rows)
        rows[1]["outputs"][REPORT]["error"] = 2
        with self.assertRaises(ValueError):
            studies.check(study, rows, answer)


class PublicStudyTests(ProtocolCase):
    def install(self, effect="pure"):
        program = self.upload(
            "model.py", b"def run(d,p): return {'y': {'error': abs(d['a']-d['b'])}}"
        )
        check = self.upload(
            "check.py",
            b"def check(d,p): return d['y']['error']==max(d['b'],d['a'])-min(d['a'],d['b'])",
        )
        spec = dict(
            component=BASE + "test",
            version="1",
            effect=effect,
            scope="fixed integers",
            promise="absolute error",
            verification="difference of extrema",
            inputs=[
                {"name": k, "concept": v, "valueType": "integer"}
                for k, v in [("a", CHOICE), ("b", LOAD)]
            ],
            outputs=[
                {
                    "name": "y",
                    "concept": REPORT,
                    "fields": [{"pointer": "/error", "unitCode": "K", "valueType": "number"}],
                }
            ],
            execution={
                "mode": "bound",
                "source": "urn:noema:blob:" + program,
                "function": "run",
                "checker": {
                    "source": "urn:noema:blob:" + check,
                    "function": "check",
                    "effect": "pure",
                },
            },
        )
        self.publish(self.result("draft-component", spec=spec)["document"])

    def test_public_study_uses_real_checked_plans_and_survives_retry(self):
        self.install()
        p = question()
        summary = self.result("advance", **p)
        self.assertEqual(summary["status"], "completed", summary.get("questions"))
        result = summary["study"]
        self.assertEqual(result["shared"]["verdict"], "fail")
        self.assertEqual(result["adjustable"]["verdict"], "pass")
        self.assertEqual(len(set(summary["executions"])), 4)
        records = self.result("inspect", receipt=summary["receipt"], view="records")
        self.assertEqual(records["request"], p)
        self.assertEqual(len(records["rounds"]), 4)
        for i, row in enumerate(records["rounds"]):
            self.assertEqual(row["run"]["plan"], summary["plans"][i])
            self.assertTrue(row["run"]["accepted"])
            self.assertIn("study", row["draft"]["document"]["@graph"][0])
        self.assertEqual(self.result("advance", **p), summary)

    def test_read_is_not_automatically_an_independent_comparison(self):
        self.install("read")
        summary = self.result("advance", **question())
        self.assertFalse(summary["executions"])
        self.assertNotEqual(summary.get("accepted"), True)

    def test_comparison_budget_cannot_turn_a_single_result_into_a_universal_answer(self):
        self.install()
        response = self.result("advance", **question(), max_steps=1)
        self.assertIsNone(response["accepted"])
        self.assertEqual(len(response["executions"]), 1)
        self.assertEqual(response["study"]["shared"]["verdict"], "unknown")
        self.assertFalse(response["study"]["complete"])
        self.assertIn(
            "error",
            self.request(
                "advance", request="more-actions", base=response["receipt"], max_actions=2000
            ),
        )
        second = self.result("advance", request="more-steps", base=response["receipt"], max_steps=2)
        self.assertEqual(second["status"], "limit")
        self.assertEqual(second["coverage"]["steps"], 2)
        self.assertEqual(response["executions"], second["executions"])
        complete = self.result("advance", request="rest", base=second["receipt"])
        self.assertTrue(complete["study"]["complete"])
        self.assertEqual(complete["study"]["shared"]["verdict"], "fail")
        self.assertEqual(complete["executions"][:1], second["executions"])
        self.assertEqual(len(set(complete["executions"])), 4)
