from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from kernal.mmt_runtime import load_runtime
from kernal.mmt_worker import MMTWorkerClient, WorkerTransportError


class MMTWorkerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.runtime = load_runtime()
        except Exception as exc:
            raise unittest.SkipTest(
                f"run `kernal setup` for MMT integration tests: {exc}"
            )

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        archives = self.workspace / "archives"
        shutil.copytree(self.runtime["lf_archive"], archives / "MMT" / "urtheories")
        shutil.copytree(self.runtime["core_archive"], archives / "Noema" / "core")

    def test_pinned_lf_and_core_archive_load_parse_and_check(self) -> None:
        with MMTWorkerClient(self.workspace, timeout_seconds=30) as worker:
            loaded = worker.request(
                "workspace.load",
                {
                    "archives": [
                        {"id": "MMT/urtheories", "path": "archives/MMT/urtheories"},
                        {"id": "Noema/core", "path": "archives/Noema/core"},
                    ]
                },
            )
            self.assertEqual(
                loaded["operation_status"], "completed", loaded["diagnostics"]
            )
            self.assertEqual(
                set(loaded["loaded_archives"]), {"MMT/urtheories", "Noema/core"}
            )
            self.assertTrue(loaded["input_refs"])

            parsed = worker.request(
                "document.parse",
                {
                    "document_uri": "http://noema.local/arith?Ints_Core",
                },
            )
            self.assertEqual(
                parsed["operation_status"], "completed", parsed["diagnostics"]
            )

            checked = worker.request(
                "document.check",
                {
                    "document_uri": "http://noema.local/arith?Ints_Core",
                },
            )
            self.assertEqual(
                checked["operation_status"], "completed", checked["diagnostics"]
            )
            self.assertEqual(checked["structure_check"], "well_formed")

    def test_worker_protocol_error_is_not_a_scientific_result(self) -> None:
        with MMTWorkerClient(self.workspace, timeout_seconds=30) as worker:
            with self.assertRaisesRegex(WorkerTransportError, "protocol error -32601"):
                worker.request("unknown.operation", {})


if __name__ == "__main__":
    unittest.main()


class SemanticWorkerTests(MMTWorkerIntegrationTests):
    def setUp(self):
        super().setUp()
        self.worker = MMTWorkerClient(self.workspace, timeout_seconds=10)
        self.addCleanup(self.worker.close)
        result = self.worker.request(
            "workspace.load",
            {
                "archives": [
                    {"id": "MMT/urtheories", "path": "archives/MMT/urtheories"},
                    {"id": "Noema/core", "path": "archives/Noema/core"},
                ]
            },
        )
        self.assertEqual(result["operation_status"], "completed", result)

    def call(self, method, **params):
        return self.worker.request(
            method, {"theory": "http://noema.local/arith?Ints_Core", **params}
        )

    def test_signed_large_literals_and_alpha_equivalence(self):
        value = "-1234567890123456789012345678901234567890"
        translated = self.call("fragment.translate", term=value)
        self.assertEqual(translated["expression"], "(- " + value[1:] + ")")
        self.assertEqual(
            self.call("judgment.check", kind="has_type", term=value, type="Int")[
                "judgment"
            ],
            "yes",
        )
        result = self.call(
            "document.parse",
            term="[x : Int] int_add x 2",
            compare_term="[y : Int] int_add y 2",
        )
        self.assertTrue(result["alpha_equivalent"])
        result = self.call(
            "document.parse", term="[x : Int] x", compare_term="[y : Int] 2"
        )
        self.assertFalse(result["alpha_equivalent"])

    def test_judgment_does_not_turn_search_failure_into_no(self):
        result = self.call("judgment.check", kind="has_type", term="true", type="Int")
        self.assertEqual(result["judgment"], "unknown")
        self.assertIn("remaining_unknowns", result)
        same = self.call(
            "judgment.check",
            kind="equality",
            term="[x : Int] x",
            other="[z : Int] z",
            type="Int ⟶ Int",
        )
        self.assertEqual(same["judgment"], "yes")
        unknown = self.call("judgment.check", kind="has_type", term="_", type="Int")
        self.assertNotEqual(unknown.get("judgment"), "yes")

    def test_fragment_support_is_bounded_and_typed(self):
        linear = self.call(
            "fragment.translate",
            term="[x : Int] ite (int_le x 2) (int_mul 3 x) (int_sub x 1)",
        )
        self.assertEqual(linear["operation_status"], "completed", linear)
        nonlinear = self.call("fragment.translate", term="[x : Int] int_mul x x")
        self.assertEqual(nonlinear["operation_status"], "unsupported")
        unknown = self.call("fragment.translate", term="div 4 2")
        self.assertEqual(unknown["operation_status"], "unsupported")
        bad = self.call("fragment.translate", term="int_add true 1")
        self.assertEqual(bad["operation_status"], "unsupported")

    def test_qmt_whitelist_has_explicit_limit_and_no_judgment(self):
        result = self.worker.request(
            "qmt.query",
            {
                "operation": "declarations",
                "scope": "http://noema.local/arith?Ints_Core",
                "limits": {"max_results": 2},
            },
        )
        self.assertEqual(len(result["candidates"]), 2)
        self.assertTrue(result["truncated"])
        self.assertNotIn("judgment", result)
        invalid = self.worker.request(
            "qmt.query",
            {"operation": "execute", "scope": "http://noema.local/arith?Ints_Core"},
        )
        self.assertEqual(invalid["operation_status"], "unsupported")

    def test_missing_dependency_is_diagnostic_not_implicit_load(self):
        result = self.worker.request(
            "document.parse", {"document_uri": "http://external.invalid/a?Missing"}
        )
        self.assertEqual(result["operation_status"], "failed")
        self.assertIn("explicit source closure", result["diagnostics"][0]["message"])

    def test_same_printed_name_different_theory_does_not_translate(self):
        # The parser cannot silently resolve an unknown full URI to the core's same-name symbol.
        result = self.call(
            "fragment.translate", term="☞http://noema.local/other?Ints_Core?true"
        )
        self.assertEqual(result["operation_status"], "unsupported")

    def test_duplicate_load_and_outside_paths_fail(self):
        result = self.worker.request("workspace.load", {"archives": []})
        self.assertEqual(result["operation_status"], "failed")
        with MMTWorkerClient(self.workspace) as other:
            result = other.request(
                "workspace.load", {"archives": [{"id": "outside", "path": "../"}]}
            )
            self.assertEqual(result["operation_status"], "failed")

    def test_terminated_process_does_not_return_a_domain_result(self):
        self.worker.process.kill()
        self.worker.process.wait()
        with self.assertRaises(WorkerTransportError):
            self.call("document.parse", term="1")


class MalformedWorkspaceTests(MMTWorkerIntegrationTests):
    def test_bad_native_syntax_is_not_a_successful_structure_check(self):
        p = self.workspace / "archives/Noema/core/source/ints_core.mmt"
        p.write_text(p.read_text() + "\ntheory Broken : missing = ❚")
        with MMTWorkerClient(self.workspace) as worker:
            r = worker.request(
                "workspace.load",
                {
                    "archives": [
                        {"id": "MMT/urtheories", "path": "archives/MMT/urtheories"},
                        {"id": "Noema/core", "path": "archives/Noema/core"},
                    ]
                },
            )
            self.assertEqual(r["operation_status"], "failed")
            self.assertTrue(r["diagnostics"])
