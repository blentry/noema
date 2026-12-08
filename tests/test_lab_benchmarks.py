"""Pinned public references and exact/counterexample benchmark checks."""

from __future__ import annotations

import unittest
from hashlib import sha256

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

    def test_bundled_reference_data_matches_source_hashes(self):
        for entry in environment.sources():
            if "repository_file" in entry:
                raw = (environment.WORKBENCH_ROOT.parent / entry["repository_file"]).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), entry["sha256"])
