"""Exercise value-scoped reuse, external tool identity and execution counterexamples."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kernal import semantics
from kernal.api import dispatch
from kernal.store import Store, digest


class ScientificReuseTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.request("discover", "describe", {})
        self.store = Store(self.directory)
        self.addCleanup(self.store.close)
        self.packages = [
            self.store.get(ref) for (ref,) in self.store.db.execute("SELECT ref FROM packages")
        ]

    def request(self, action, mode, payload):
        msg = {"action": action, "payload": payload}
        if mode:
            msg["projection" if action == "inspect" else "mode"] = mode
        if mode in {"freeze","change"} or action in {"register","run","resume"}:
            msg["request_key"] = digest(msg)
        result = dispatch(self.directory, msg)
        self.assertNotIn("error", result)
        return result["result"]

    def setup_case(self, name):
        package, case = next(
            (p, c) for p in self.packages for c in p.get("cases", []) if c["id"] == name
        )
        self.case = case
        self.package_ref = self.request(
            "register", "package", {"package": dict(package, id="urn:test:" + name, cases=[case])}
        )["package_ref"]
        return self.request("register", "qualify", {"package_ref": self.package_ref})

    def plan(self, refs, exploratory=False):
        return self.request(
            "plan",
            "component",
            {
                "goal": self.case["goal"],
                "material_refs": refs,
                "component": self.store.get(self.case["component_ref"]),
                "exploratory": exploratory,
            },
        )

    def run_plan(self, plan):
        frozen = self.freeze(plan)
        return self.request("run", None, {"frozen_plan_ref": frozen})

    def freeze(self, plan):
        return self.request(
            "plan",
            "freeze",
            {
                "plan_ref": plan["plan_ref"],
                "report_ref": plan["report_ref"],
                "budget": {"wall_ms": 30000, "expansions": 100},
            },
        )["frozen_plan_ref"]

    def variant(self, raw):
        descriptor = self.store.get(self.case["material_refs"][0])
        with semantics.use(self.store, self.store.snapshot(), descriptor["vocabulary_refs"]):
            return self.store.material(
                self.store.blob(raw),
                descriptor["port"],
                descriptor["media_type"],
                descriptor["vocabulary_refs"],
            )

    def coverage_case(self, source, check, params, input_value, certificate, scope, axis):
        from kernal.coverage import INTERVAL

        prototype = next(
            c for p in self.packages for c in p.get("cases", []) if c["id"] == "solve_integer"
        )
        old = self.store.get(prototype["component_ref"])
        inp, out = old["interface"]["inputs"][0], old["interface"]["outputs"][0]
        if check == INTERVAL:
            inp = dict(inp, fields={"/x": {"value": "integer"}})
        pred = {"check_ref": check, "parameters": params}
        src = self.store.blob(source.encode())
        impl = {
            "id": "python",
            "kind": "bound",
            "binding": {"type": "python"},
            "executor_digest": src,
        }
        draft = dict(
            old,
            id="ncap://test.local/rule/" + axis,
            status="draft",
            interface={"inputs": [inp], "outputs": [out]},
            contract={"pre": [], "post": [pred]},
            provenance={"ref": src},
            realizations=[impl],
        )
        component = self.request("plan", "validate", {"component": draft})["component"]
        ref = self.request("register", "component", {"component": component})["component_ref"]
        input_port = dict(inp, direction="out")
        with semantics.use(self.store, self.store.snapshot(), component["vocabulary_refs"]):
            material = self.store.material(
                self.store.put(input_value),
                input_port,
                "application/json",
                component["vocabulary_refs"],
            )
        case_scope = scope or {"inputs": {"request": material}}
        checker = (
            "def check(outputs, parameters):\n    return {'passed': True, 'scope': parameters['scope'], 'certificate': "
            + repr(certificate)
            + "}\n"
        )
        case = dict(
            prototype,
            component_ref=ref,
            id="coverage",
            material_refs=[material],
            axis=axis,
            scope=case_scope,
            checker_ref="urn:noema:check:" + self.store.blob(checker.encode()),
            goal={
                "outputs": [out],
                "target": "coverage",
                "acceptance": [dict(pred, evidence_kind="test", min_grade=2, axis=axis)],
            },
        )
        package = {
            "schema": "noema.package/3",
            "id": "urn:test:" + digest([src, params])[7:],
            "version": "1.0.0",
            "pins": [{"id": component["id"], "version": component["version"], "digest": ref}],
            "cases": [case],
        }
        self.case = case
        pkg = self.request("register", "package", {"package": package})["package_ref"]
        return self.request("register", "qualify", {"package_ref": pkg})

    def test_every_evidence_axis_is_required_regardless_of_order(self):
        self.assertEqual(self.setup_case("celsius_point_to_kelvin")["status"], "passed")
        criterion = self.case["goal"]["acceptance"][0]
        integration = dict(criterion, axis="integration")
        verification = dict(criterion, axis="verification")
        for order in ([verification, integration], [integration, verification]):
            self.case["goal"]["acceptance"] = order
            self.assertNotEqual(self.plan(self.case["material_refs"])["status"], "planned")
        trial = self.plan(self.case["material_refs"], exploratory=True)
        self.assertIn(trial["status"], {"planned", "partial"})
        job = self.run_plan(trial)
        self.assertEqual(self.request("inspect", "status", job)["status"], "failed")
        self.assertIn("unknown", {j["verdict"] for j in self.request("inspect", "verdict", job)["claims"]})

    def test_source_checked_affine_range(self):
        from kernal.coverage import INTERVAL

        cert = {"method": "integer_affine", "input": "request", "field": "x"}
        scope = {"ranges": {"request": {"/x": {"min": "0", "max": "10"}}}}
        result = self.coverage_case(
            "def run(inputs, parameters):\n    return {'report': 2*inputs['request']['x']+3}\n",
            INTERVAL,
            {"port": "report", "min": "3", "max": "23"},
            {"x": 4},
            cert,
            scope,
            "verification",
        )
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["cases"][0]["coverage_certificate"]["output_bounds"], ["3", "23"])
        self.assertEqual(self.plan([self.variant(b'{"x":9}')])["status"], "planned")
        self.assertNotEqual(self.plan([self.variant(b'{"x":11}')])["status"], "planned")

    def test_statistical_coverage_is_about_the_measured_population(self):
        from kernal.coverage import SAMPLE, sample_result

        population = [str(i) for i in range(10)]
        ids = ["3", "1", "9", "0", "4"]
        p = {
            "input": "request",
            "port": "report",
            "alpha": "1/20",
            "minimum_fraction": "3/5",
            "sample_ids": ids,
            "population_ref": digest(population),
        }
        raw = {"population": population, "observations": [{"id": i, "success": True} for i in ids]}
        result = self.coverage_case(
            "def run(inputs, parameters):\n    return {'report':inputs['request']}\n",
            SAMPLE,
            p,
            raw,
            {"method": "finite_population_hypergeometric"},
            None,
            "uncertainty",
        )
        self.assertEqual(result["status"], "passed", result)
        cert = result["cases"][0]["coverage_certificate"]
        self.assertEqual(cert["p_value"], "1/252")
        self.assertEqual(cert["inference"], "conditional_on_sampling_design")
        self.assertNotEqual(self.plan(self.case["material_refs"])["status"], "planned")
        self.case["goal"]["acceptance"][0]["accept_conditional"] = True
        willing = self.plan(self.case["material_refs"])
        self.assertEqual(willing["status"], "planned", willing)
        job = self.run_plan(willing)
        verdict = self.request("inspect", "verdict", job)
        self.assertEqual(verdict["open_obligations"], [])
        judged = [c for c in verdict["claims"] if c["axis"] == "uncertainty"]
        self.assertTrue(judged)
        self.assertTrue(all(c["conditions"] and c["verdict"] == "conditional" for c in judged))

        # Project delivery references the qualified use under the same actual material.
        from kernal.project_runtime import library_judgment
        criteria = {"id": "population", "output": "report", "axis": "uncertainty",
                    "predicate": {k: v for k, v in self.case["goal"]["acceptance"][0].items()
                                  if k not in {"axis", "accept_conditional"}}}
        step = {"component_ref": self.case["component_ref"], "realization": "python"}
        manifest = {"outputs": ["report"], "steps": {"population": step}}
        route = {"bindings": {"$goal/0": ["use", "report"]}, "calls": {"use": "population"},
                 "step_executions": {"use": [job["execution_ref"]]}}
        use = library_judgment(self.store, manifest, route, criteria, {"verdict": "unknown"})
        self.assertEqual(use["verdict"], "conditional")
        self.assertEqual(set(use["conditions"]), set(cert["premises"]))
        self.assertTrue(use["evidence_refs"])
        raw["observations"][0]["success"] = False
        self.assertFalse(sample_result(raw, p)["supported"])
        self.assertNotEqual(
            self.plan([self.variant(json.dumps(raw).encode())])["status"], "planned"
        )

    def test_reformatting_temperature_preserves_project_input_bytes(self):
        self.assertEqual(self.setup_case("celsius_point_to_kelvin")["status"], "passed")
        original = self.store.get(self.store.get(self.case["material_refs"][0])["blob_ref"])
        ref = self.variant(json.dumps(original, indent=4).encode())
        plan = self.plan([ref])
        self.assertEqual(plan["status"], "planned")
        job = self.run_plan(plan)
        trace = self.request("inspect", "trace", job)["trace"]
        self.assertEqual(trace["inputs"]["value"], ref)
        changed = self.variant(json.dumps(dict(original, value=original["value"] + 1)).encode())
        self.assertNotEqual(self.plan([changed])["status"], "planned")

    def test_definite_exploratory_counterexample_reaches_qualification(self):
        self.setup_case("solve_integer")
        request = self.store.get(self.store.get(self.case["material_refs"][0])["blob_ref"])
        request["spec"]["lhs"] = {"op": "int", "decimal": "0"}
        ref = self.variant(json.dumps(request).encode())
        job = self.run_plan(self.plan([ref], True))
        self.assertEqual(self.request("inspect", "status", job)["status"], "failed")
        card = self.request(
            "inspect", "qualification", {"component_ref": self.case["component_ref"]}
        )
        failures = card["realizations"][0]["counterexamples"]
        self.assertTrue(failures)
        self.assertEqual(
            {self.store.get(f)["execution_ref"] for f in failures}, {job["execution_ref"]}
        )
        self.assertNotEqual(self.plan([ref])["status"], "planned")

    def test_database_change_waits_before_start_and_reverse_lookup_finds_frozen_use(self):
        self.case = next(
            c for p in self.packages for c in p.get("cases", []) if c["id"] == "chemistry"
        )
        database = self.directory / "database.dat"
        database.write_bytes(b"original database")
        with patch.dict(os.environ, {"PHREEQC_DATABASE": str(database)}):
            ref = self.freeze(self.plan(self.case["material_refs"], True))
            manifest = self.store.get(self.store.get(ref)["dependencies"]["root"])
            db_ref = manifest["implementation"]["dependencies"]["environment_file:PHREEQC_DATABASE"]
            database.write_bytes(b"changed database")
            job = self.request("run", None, {"frozen_plan_ref": ref})
            self.assertEqual(self.request("inspect", "status", job)["status"], "waiting")
            impact = self.request("inspect", "impact", {"dependency_ref": db_ref})
            self.assertIn(ref, [p["frozen_plan_ref"] for p in impact["plans"]])
            self.assertIn(job["execution_ref"], [j["execution_ref"] for j in impact["executions"]])
