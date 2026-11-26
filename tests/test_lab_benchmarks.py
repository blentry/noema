"""Pinned public references and exact/counterexample benchmark checks."""

from __future__ import annotations

import unittest
from importlib.util import find_spec

from workbench import environment
from workbench.benchmarks import suite


class PinnedBenchmarkTests(unittest.TestCase):
    def test_manifest_records_sources_and_selected_oracles(self):
        records = suite._manifest()
        self.assertEqual(
            records["json-schema-suite"]["commit"],
            "d96700f882d5c63a790609fa312f889b6b8f596a",
        )
        self.assertEqual(
            records["usgs-phreeqc-3.8.6-17100"]["members"]["database"]["sha256"],
            "59373961d648dfbf68a40744060c1d64f57ecbec98f4f5fb89f3a1b4213ccd10",
        )
        for name in ("nist-stard-norris", "nist-stard-misra1a"):
            entry = records[name]
            self.assertIn("nist.gov", entry["source_url"])
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertIn("observations", entry["oracle"])

    def test_nist_certificates_match_the_fitted_results(self):
        manifest = suite._manifest()
        checks = suite._fit_cases(manifest)
        self.assertEqual(
            [item["case"] for item in checks],
            ["nist-stard-norris", "nist-stard-misra1a"],
        )
        self.assertTrue(all(item["status"] == "pass" for item in checks))

    def test_cvc5_produces_a_real_integer_counterexample(self):
        result = suite._formal_counterexample()
        self.assertEqual(result["incorrect_result"], "sat")
        self.assertEqual(result["correct_result"], "unsat")

    def test_json_schema_suite_cases_if_previously_fetched(self):
        cache = environment.CACHE / "data"
        names = (
            "json-schema-minimum.json",
            "json-schema-items.json",
            "json-schema-test-suite-LICENSE",
        )
        if any(not (cache / name).is_file() for name in names):
            self.skipTest(
                "Run workbench.environment.fetch to cache pinned external conformance cases"
            )
        checks = suite._schemas(suite._manifest(), cache)
        self.assertEqual(len(checks), 6)
        self.assertTrue(all(item["status"] == "pass" for item in checks))

    def test_iapws_and_phreeqc_public_references_if_fetched_and_installed(self):
        cache = environment.CACHE / "data"
        needs = ("IAPWS-IF97-Rev.pdf", "phreeqc-3.8.6-17100.tar.gz")
        if any(not (cache / name).is_file() for name in needs):
            self.skipTest(
                "Run workbench.environment.fetch to cache pinned thermodynamic references"
            )
        environment.activate()
        if not find_spec("CoolProp") or not (environment.PREFIX / "bin/phreeqc").is_file():
            self.skipTest(
                "Run workbench.environment.install to build the pinned equilibrium solver"
            )
        records = suite._manifest()
        self.assertEqual(suite._iapws(records, cache)["status"], "pass")
        self.assertEqual(suite._phreeqc(records, cache)["status"], "pass")

    def test_full_doctor_requires_prefetched_professional_materials(self):
        cache = environment.CACHE / "data"
        if not find_spec("CoolProp") or not (environment.PREFIX / "bin/phreeqc").is_file() or not (cache / "IAPWS-IF97-Rev.pdf").is_file():
            self.skipTest("Full doctor starts after the explicit benchmark fetch step")
        result = suite.doctor()
        self.assertEqual(result["status"], "pass")
        self.assertGreaterEqual(len(result["checks"]), 10)


if __name__ == "__main__":
    unittest.main()
