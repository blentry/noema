"""Governance through the same local package and execution interface used by authors."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kernal import eligibility, qualification
from kernal.api import dispatch
from kernal.store import Store, digest


class QualificationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.request("discover", "describe", {})
        self.store = Store(self.directory)
        self.addCleanup(self.store.close)
        core = [self.store.get(r[0]) for r in self.store.db.execute("SELECT ref FROM packages")]
        self.package = next(
            p for p in core if any(c["id"] == "solve_integer" for c in p.get("cases", []))
        )
        self.case = next(c for c in self.package["cases"] if c["id"] == "solve_integer")

    def request(self, action, mode, payload, key=None, error=None):
        message = {"action": action, "payload": payload}
        if mode:
            message["projection" if action == "inspect" else "mode"] = mode
        if action in {"run", "resume", "submit", "register"} or mode in {"freeze", "change"}:
            message["request_key"] = key or digest(message)
        response = dispatch(self.directory, message)
        if error is not None:
            self.assertEqual(response["error"]["code"], error, response)
            return response["error"]
        self.assertNotIn("error", response, response)
        return response["result"]

    def suite(self, cases):
        package = {
            **self.package,
            "id": "urn:test:qual:" + digest(cases)[7:27],
            "cases": cases,
        }
        return self.request("register", "package", {"package": package})["package_ref"]

    def test_failure_is_scoped_append_only_and_requires_independent_pass(self):
        target = self.case["component_ref"]
        bad_checker = self.store.blob(b"def check(outputs, parameters):\n    return False\n")
        bad = dict(self.case, checker_ref="urn:noema:check:" + bad_checker)
        failed = self.request("register", "qualify", {"package_ref": self.suite([bad])})
        failure = failed["cases"][0]["judgment_ref"]
        self.assertEqual(failed["status"], "failed", failed)
        good = self.request("register", "qualify", {"package_ref": self.suite([self.case])})
        self.assertEqual(good["cases"][0]["status"], "passed")
        self.assertEqual(good["counterexamples"], [failure])
        current = self.request("inspect", "qualification", {"component_ref": target})
        self.assertEqual(current["realizations"][0]["status"], "challenged")
        record = self.store.get(failure)
        self.request(
            "register",
            "qualification",
            {
                "judgment_ref": failure,
                "reason": "Fixture checker used an incorrect reference.",
                "scope": record["scope"],
            },
        )
        self.assertEqual(
            self.request(
                "inspect",
                "qualification",
                {
                    "qualification_ref": good["qualification_ref"],
                },
            )["status"],
            "passed",
        )
        self.assertEqual(self.store.get(failure)["verdict"], "fail")
        self.assertEqual(
            self.request(
                "inspect",
                "qualification",
                {
                    "component_ref": target,
                },
            )["status"],
            "qualified",
        )
        # The failed run still reports its original case and judgment.
        self.assertEqual(
            self.request(
                "inspect",
                "qualification",
                {
                    "qualification_ref": failed["qualification_ref"],
                },
            )["cases"][0]["judgment_ref"],
            failure,
        )

    def test_suite_resumes_committed_cases_and_replays_receipt(self):
        cases = [self.case, dict(self.case, id="second")]
        pkg = self.suite(cases)
        original = qualification._run_case

        def interrupt(store, run, case, frozen):
            if case["id"] == "second":
                raise KeyboardInterrupt
            return original(store, run, case, frozen)

        with patch.object(qualification, "_run_case", interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.request("register", "qualify", {"package_ref": pkg}, key=digest("suite"))
        before = self.request("inspect", "qualification", {"package_ref": pkg})
        self.assertEqual([r["status"] for r in before["cases"]], ["passed", "pending"])
        self.request(
            "register",
            "package",
            {"package": self.package},
            key=digest("suite"),
            error="key_conflict",
        )
        complete = self.request("register", "qualify", {"package_ref": pkg}, key=digest("suite"))
        self.assertEqual(complete["status"], "passed", complete)
        self.assertEqual(complete["cases"][0], before["cases"][0])
        self.assertEqual(
            self.request("register", "qualify", {"package_ref": pkg}, key=digest("suite")),
            complete,
        )
        self.assertEqual(
            self.request(
                "register",
                "qualify",
                {
                    "qualification_ref": complete["qualification_ref"],
                },
            )["qualification_ref"],
            complete["qualification_ref"],
        )
        with patch.object(eligibility, "epoch", return_value=digest("other toolchain")):
            stale = self.request("inspect", "qualification", {"package_ref": pkg})
            self.assertEqual(stale["status"], "needs_revalidation")
            self.assertEqual(stale["cases"], complete["cases"])

    def test_public_execution_cannot_change_qualification_inputs_or_replay_as_project(
        self,
    ):
        case = self.request("register", "qualify", {"package_ref": self.suite([self.case])})["cases"][
            0
        ]
        frozen_ref = case["frozen_plan_ref"]
        plan_ref = self.store.get(frozen_ref)["plan_ref"]
        report_ref = next(
            row[0]
            for row in self.store.db.execute("SELECT ref FROM planning")
            if self.store.get(row[0]).get("plan_ref") == plan_ref
        )
        self.request(
            "plan",
            "freeze",
            {
                "report_ref": report_ref,
                "plan_ref": plan_ref,
                "budget": {"wall_ms": 10000, "expansions": 10},
            },
            error="invalid_plan",
        )
        self.request("run", None, {"frozen_plan_ref": frozen_ref}, error="invalid_plan")
        job = {"execution_ref": case["execution_ref"]}
        self.request("resume", None, job, error="invalid_plan")
        self.request(
            "submit",
            None,
            dict(job, step_id="input", artifact_ref=self.case["oracle_ref"]),
            error="invalid_plan",
        )

    def test_normal_handoff_and_resume_recheck_qualification(self):
        packages = [self.store.get(r[0]) for r in self.store.db.execute("SELECT ref FROM packages")]
        self.package = next(
            p for p in packages if any(c["id"] == "cartpole_plant" for c in p.get("cases", []))
        )
        suite = self.request("register", "qualify", {"package_ref": digest(self.package)})
        self.assertEqual(suite["status"], "passed", [(c["id"], c["status"], c.get("reason"))
                                                    for c in suite["cases"] if c["status"] != "passed"])
        plant = next(c for c in self.package["cases"] if c["id"] == "cartpole_plant")
        system = next(c for c in self.package["cases"] if c["id"] == "cartpole")
        report = self.request(
            "plan",
            "component",
            {
                "goal": system["goal"],
                "component": self.store.get(system["component_ref"]),
            },
        )
        frozen = self.request(
            "plan",
            "freeze",
            {
                "report_ref": report["report_ref"],
                "plan_ref": report["plan_ref"],
                "budget": {"wall_ms": 30000, "expansions": 40},
            },
        )
        job = self.request("run", None, {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        status = self.request("inspect", "status", job)
        self.assertEqual(status["completed_steps"], ["root/plant"], status)
        artifact = next(iter(system["scope"]["inputs"].values()))
        material = self.store.get(artifact)
        draft = dict(
            self.store.get(plant["component_ref"]),
            id="ncap://local.plan/material/impostor",
            status="draft",
            interface={"inputs": [], "outputs": [material["port"]]},
            vocabulary_refs=material["vocabulary_refs"],
        )
        draft.pop("categories", None)
        implementation = dict(
            draft["realizations"][0],
            source_revision=artifact,
            blob_ref=material["blob_ref"],
        )
        implementation.pop("checked_by")
        draft["realizations"] = [implementation]
        draft["contract"] = {
            "pre": [],
            "post": [{"check_ref": "urn:noema:check:output.present"}],
        }
        result = self.request("submit", None, dict(job, step_id="calibration", component=draft))
        self.assertEqual(result["verdict"], "fail", result)
        delivery = self.store.get(result["judgment_ref"])
        self.assertNotIn("producer_execution_ref", delivery)

        producer = self.request("plan", "validate", {"component": draft})["component"]
        producer_ref = self.request("register", "component", {"component": producer})[
            "component_ref"
        ]
        self.package = {
            **self.package,
            "pins": [
                *self.package["pins"],
                {
                    "id": producer["id"],
                    "version": producer["version"],
                    "digest": producer_ref,
                },
            ],
        }
        checker = self.store.blob(
            b"def check(outputs, parameters):\n    return outputs['calibration'] == parameters['reference']\n"
        )
        calibration = {
            **plant,
            "id": "generate_calibration",
            "component_ref": producer_ref,
            "goal": {
                "target": "Generate calibration",
                "outputs": [material["port"]],
                "acceptance": [
                    dict(producer["contract"]["post"][0], min_grade=2, evidence_kind="test")
                ],
            },
            "checker_ref": "urn:noema:check:" + checker,
            "oracle_ref": artifact,
        }
        qualification_result = self.request(
            "register", "qualify", {"package_ref": self.suite([calibration])}
        )
        self.assertEqual(qualification_result["status"], "passed", qualification_result)
        result = self.request("submit", None, dict(job, step_id="calibration", component=producer))
        self.assertEqual(result["verdict"], "pass", self.store.get(result["judgment_ref"]))
        delivery = self.store.get(result["judgment_ref"])
        self.assertEqual(delivery["artifact_ref"], artifact)
        producer_job = {"execution_ref": delivery["producer_execution_ref"]}
        self.assertEqual(self.request("inspect", "status", producer_job)["purpose"], "normal")

        checker = self.store.blob(b"def check(outputs, parameters):\n    return False\n")
        challenged = [
            dict(case, checker_ref="urn:noema:check:" + checker) for case in (plant, calibration)
        ]
        failures = self.request("register", "qualify", {"package_ref": self.suite(challenged)})[
            "cases"
        ]
        for failure, checked in zip(failures, challenged, strict=True):
            self.assertEqual(failure["status"], "failed", failure)
            self.request("resume", None, job, key=digest(["after-challenge", failure["id"]]))
            waiting = self.request("inspect", "status", job)
            self.assertIn("challenged", waiting["stop_reason"])
            self.assertIn(self.store.get(checked["component_ref"])["id"], waiting["stop_reason"])
            self.assertEqual(waiting["completed_steps"], ["root/plant"])
            judgment = self.store.get(failure["judgment_ref"])
            self.request(
                "register",
                "qualification",
                {
                    "judgment_ref": failure["judgment_ref"],
                    "reason": "Incorrect reference",
                    "scope": judgment["scope"],
                },
            )
        self.request("resume", None, job, key=digest("after-disposition"))
        self.assertEqual(self.request("inspect", "status", job)["status"], "succeeded")

    def test_scope_requires_checker_attestation_and_cannot_be_enlarged(self):
        exact = self.case["scope"]
        self.assertTrue(exact["inputs"])
        checked_source = self.store.read(self.case["checker_ref"].removeprefix("urn:noema:check:"))

        def explicit_scope(expression):
            source = (
                checked_source
                + (
                    "\ncompare = check\n"
                    "def check(outputs, parameters):\n"
                    f"    return {{'passed': compare(outputs, parameters), 'scope': {expression}}}\n"
                ).encode()
            )
            return "urn:noema:check:" + self.store.blob(source)

        cases = [
            dict(self.case, id="sample", scope={}),
            dict(
                self.case,
                id="attested",
                checker_ref=explicit_scope("parameters['scope']"),
            ),
            dict(self.case, id="exceeds-declaration", checker_ref=explicit_scope("{}")),
        ]
        bounded = {"ranges": {"request": {"/spec/rhs/decimal": {"min": "16", "max": "18"}}}}
        cases.append(
            dict(
                self.case,
                id="narrowed",
                scope=bounded,
                checker_ref=explicit_scope(repr(exact)),
            )
        )
        run = self.request("register", "qualify", {"package_ref": self.suite(cases)})
        sample, attested, exceeds, narrowed = run["cases"]
        self.assertEqual(
            [c["status"] for c in run["cases"]],
            ["passed", "passed", "blocked", "passed"],
        )
        self.assertEqual(self.store.get(sample["judgment_ref"])["scope"], exact)
        self.assertEqual(self.store.get(attested["judgment_ref"])["scope"], exact)
        self.assertEqual(self.store.get(exceeds["judgment_ref"])["verdict"], "unknown")
        self.assertEqual(self.store.get(narrowed["judgment_ref"])["scope"], exact)

    def test_point_checker_cannot_qualify_an_untested_range(self):
        source = self.store.read(self.case["checker_ref"].removeprefix("urn:noema:check:"))
        source += (b"\ncompare = check\ndef check(outputs, parameters):\n"
                   b"    return {'passed':compare(outputs, parameters), 'scope':parameters['scope']}\n")
        case = dict(self.case, scope={"ranges":{"request":{"/spec/rhs/decimal":{"min":"16","max":"18"}}}},
                    checker_ref="urn:noema:check:" + self.store.blob(source))
        run = self.request("register", "qualify", {"package_ref":self.suite([case])})
        self.assertEqual(run["status"], "blocked")
        self.assertIn("unsampled domain", run["cases"][0]["reason"])

    def test_enumeration_requires_an_actual_pass_for_each_input(self):
        from kernal import semantics
        import json
        c = self.case
        descriptor = self.store.get(c["material_refs"][0])
        oracle = self.store.get(c["oracle_ref"])
        with semantics.use(self.store,self.store.snapshot(),descriptor["vocabulary_refs"]):
            def material(source, value):
                return self.store.material(self.store.put(value),source["port"],source["media_type"],source["vocabulary_refs"])
            request = self.store.get(descriptor["blob_ref"])
            request["spec"]["rhs"]["decimal"] = "18"
            new_request = material(descriptor,request)
            expected = json.loads(self.store.read(oracle["blob_ref"]))
            expected["expected"]["report"]["values"] = ["18"]
            new_oracle=material(oracle,expected)
        source = self.store.read(c["checker_ref"].removeprefix("urn:noema:check:"))
        source += (b"\ncompare = check\ndef check(outputs, parameters):\n"
                   b"    return {'passed':compare(outputs, parameters), 'scope':parameters['scope']}\n")
        scope={"finite_inputs":[c["scope"]["inputs"],{"request":new_request}]}
        all_points=dict(c,id="enumerated",material_refs=[new_request],oracle_ref=new_oracle,
                        scope=scope,checker_ref="urn:noema:check:"+self.store.blob(source))
        missing=self.request("register","qualify",{"package_ref":self.suite([all_points])})
        self.assertEqual(missing["status"],"blocked")
        full=self.request("register","qualify",{"package_ref":self.suite([c,all_points])})
        self.assertEqual(full["status"],"passed",full)
        cert=full["cases"][1]["coverage_certificate"]
        self.assertEqual(cert["witness_refs"],[full["cases"][0]["judgment_ref"]])

    def test_package_only_pass_does_not_qualify_another_implementation_or_claim(self):
        target = self.store.get(self.case["component_ref"])
        source_impl = target["realizations"][0]
        draft = dict(
            target,
            status="draft",
            id="ncap://local.test/math/fixture",
            realizations=[source_impl, dict(source_impl, id="second")],
        )
        reviewed = self.request("plan", "validate", {"component": draft})["component"]
        comp_ref = self.request("register", "component", {"component": reviewed})["component_ref"]
        self.package = dict(
            self.package,
            pins=[
                {
                    "id": reviewed["id"],
                    "version": reviewed["version"],
                    "digest": comp_ref,
                }
            ],
        )
        case = dict(self.case, component_ref=comp_ref, realization_id="second", target="package")
        run = self.request("register", "qualify", {"package_ref": self.suite([case])})
        self.assertEqual(run["status"], "passed", run)
        self.assertEqual(
            self.request("inspect", "qualification", {"component_ref": comp_ref})["status"],
            "unqualified",
        )
        approved = self.request(
            "register",
            "qualify",
            {"package_ref": self.suite([dict(case, target="realization")])},
        )
        self.assertEqual(approved["status"], "passed", approved)
        realizations = self.request("inspect", "qualification", {"component_ref": comp_ref})[
            "realizations"
        ]
        self.assertEqual(
            {r["id"]: r["status"] for r in realizations},
            {source_impl["id"]: "unqualified", "second": "qualified"},
        )
        unknown = [{"check_ref": "urn:checks:uncovered"}]
        self.assertEqual(
            eligibility.eligibility(self.store, comp_ref, "second", unknown, {})["status"],
            "unqualified",
        )

    def test_unknown_or_duplicate_pins_and_empty_suites(self):
        self.request(
            "register",
            "package",
            {"package": dict(self.package, cases=[self.case, self.case])},
            error="invalid_request",
        )
        self.request(
            "register",
            "package",
            {"package": dict(self.package, cases=[dict(self.case, realization_id="absent")])},
            error="invalid_request",
        )
        empty = dict(self.package)
        empty.pop("cases")
        ref = self.request("register", "package", {"package": empty})["package_ref"]
        self.request("register", "qualify", {"package_ref": ref}, error="invalid_request")

    def test_root_must_keep_all_postconditions_when_goal_only_names_one(self):
        target = self.store.get(self.case["component_ref"])
        other = {"check_ref": "urn:noema:check:output.present"}
        draft = dict(
            target,
            id="ncap://local.test/math/two-claims",
            status="draft",
            contract=dict(target["contract"], post=[*target["contract"]["post"], other]),
        )
        reviewed = self.request("plan", "validate", {"component": draft})["component"]
        ref = self.request("register", "component", {"component": reviewed})["component_ref"]
        self.package = dict(
            self.package,
            pins=[
                {
                    "id": reviewed["id"],
                    "version": reviewed["version"],
                    "digest": ref,
                }
            ],
        )
        criterion = dict(other, min_grade=2, evidence_kind="test")
        extra = dict(
            self.case,
            id="check_presence",
            component_ref=ref,
            goal=dict(self.case["goal"], acceptance=[criterion]),
        )
        case = dict(self.case, component_ref=ref)
        pkg = self.suite([case, extra])
        self.assertEqual(self.request("register", "qualify", {"package_ref": pkg})["status"], "passed")

        def plan(goal):
            return self.request(
                "plan",
                "component",
                {"goal": goal, "component": reviewed, "material_refs": case["material_refs"]},
            )

        too_strict = [dict(c, min_grade=4) for c in case["goal"]["acceptance"]]
        self.assertEqual(plan(dict(case["goal"], acceptance=too_strict))["status"], "blocked")
        report = plan(case["goal"])
        self.assertEqual(report["status"], "planned", report)
        payload = {
            "report_ref": report["report_ref"],
            "plan_ref": report["plan_ref"],
            "budget": {"wall_ms": 30000, "expansions": 10},
        }
        frozen = self.request("plan", "freeze", payload)
        checker = self.store.blob(b"def check(outputs, parameters):\n    return False\n")
        bad = self.suite([dict(extra, checker_ref="urn:noema:check:" + checker)])
        self.assertEqual(self.request("register", "qualify", {"package_ref": bad})["status"], "failed")
        self.request(
            "plan", "freeze", payload, key=digest("fresh-freeze"), error="guarantee_shortfall"
        )
        job = self.request("run", None, {"frozen_plan_ref": frozen["frozen_plan_ref"]})
        state = self.request("inspect", "status", job)
        self.assertIn("challenged", state["stop_reason"])
        self.assertEqual(state["completed_steps"], [])

    def test_same_source_is_regression_and_auxiliary_case_is_not_required(self):
        target = self.store.get(self.case["component_ref"])
        impl = target["realizations"][0]
        same = "urn:noema:check:" + impl["executor_digest"]
        diagnostic = dict(self.case, id="self-check", checker_ref=same)
        package = self.suite([self.case, dict(diagnostic, required=False)])
        result = self.request("register", "qualify", {"package_ref": package})
        self.assertEqual([c["status"] for c in result["cases"]], ["passed", "regression"])
        self.assertEqual(result["status"], "passed", result)
        only = self.suite([diagnostic])
        result = self.request("register", "qualify", {"package_ref": only})
        self.assertEqual(result["status"], "blocked", result)

    def test_expected_rejection_must_match_stage_and_diagnostic(self):
        bad = dict(
            self.case,
            expect="reject",
            rejection={"stage": "oracle", "code": "oracle_mismatch"},
        )
        oracle = self.store.blob(b"def check(outputs, parameters):\n    return False\n")
        bad["checker_ref"] = "urn:noema:check:" + oracle
        suite = self.suite([self.case, dict(bad, id="does-not-match")])
        result = self.request("register", "qualify", {"package_ref": suite})
        self.assertEqual([c["status"] for c in result["cases"]], ["passed", "passed"])
        judgment = self.store.get(result["cases"][1]["judgment_ref"])
        self.assertFalse(judgment["positive"])
        bad["rejection"]["stage"] = "run"
        self.request(
            "register",
            "qualify",
            {"package_ref": self.suite([bad])},
            error="invalid_request",
        )
        result = self.request(
            "register",
            "qualify",
            {"package_ref": self.suite([self.case, dict(bad, id="wrong-stage")])},
        )
        self.assertEqual(result["cases"][1]["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
