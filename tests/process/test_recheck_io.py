"""Measure real recheck I/O at SQLite, file and checksum boundaries."""

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema import api, evidence, model
from noema.ledger import Ledger


class _RollbackMeasurement(Exception):
    pass


@contextmanager
def measure_reads(ledger):
    """Keep repeated measurements identical by rolling back their audit append."""
    metrics = {"queries": [], "rows": 0, "row_bytes": 0,
               "objects": Counter(), "files": Counter(), "file_bytes": Counter(),
               "hash_calls": 0, "hash_bytes": 0}
    read_bytes, get, sha256 = Path.read_bytes, ledger.get, model.sha256

    def read(path):
        value = read_bytes(path)
        metrics["files"][str(path)] += 1
        metrics["file_bytes"][str(path)] += len(value)
        return value

    def object_bytes(reference):
        metrics["objects"][reference] += 1
        return get(reference)

    def checksum(value):
        metrics["hash_calls"] += 1
        metrics["hash_bytes"] += len(value)
        return sha256(value)

    try:
        with ledger.atomic() as db:
            original_factory = db.row_factory

            def row(cursor, values):
                metrics["rows"] += 1
                metrics["row_bytes"] += len(model.canonical(list(values)))
                return original_factory(cursor, values)

            def trace(statement):
                if statement.lstrip().upper().startswith("SELECT"):
                    metrics["queries"].append(statement)

            db.row_factory = row
            db.set_trace_callback(trace)
            try:
                with (patch.object(Path, "read_bytes", read),
                      patch.object(ledger, "get", object_bytes),
                      patch.object(model, "sha256", checksum)):
                    yield metrics
            finally:
                db.row_factory = original_factory
                db.set_trace_callback(None)
            raise _RollbackMeasurement
    except _RollbackMeasurement:
        pass


class RecheckIOTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        self.ledger = Ledger(self.root)
        (self.root / "checks.py").write_text(
            "def check(inputs, parameters):\n    return len(inputs['raw']) == 3\n")
        self.raw = self.ledger.put(b"raw")

    def definition(self, count=3):
        inputs = {"raw": {"concept": "urn:test:Material"},
                  "sample": {"concept": "urn:test:Sample", "schema": {"type": "integer"}}}
        child = {"format": model.FORMAT, "id": "urn:test:io-checks", "version": "1",
                 "title": "Two fixed checks", "scope": "Shared material",
                 "inputs": inputs,
                 "outputs": {"ok": {"concept": "urn:test:Check", "schema": {"type": "boolean"},
                                    "binding": {"step": "first"}}},
                 "process": [{"id": name, "op": "run", "effect": "pure",
                              "inputs": {key: {"input": key} for key in inputs},
                              "driver": {"kind": "python", "source": "checks.py",
                                         "function": "check", "parameters": {"name": name}}}
                             for name in ("first", "second")],
                 "claims": [{"id": name, "checks": [name], "relation": "urn:test:" + name,
                             "arguments": {key: {"input": key} for key in inputs}}
                            for name in ("first", "second")]}
        return {"format": model.FORMAT, "id": "urn:test:io-root", "version": "1",
                "title": "Repeated nested checks", "scope": "Recheck read accounting",
                "inputs": {"raw": deepcopy(inputs["raw"])},
                "components": {child["id"]: child},
                "process": [{"id": "samples", "op": "repeat", "max_iterations": count,
                             "items": {"literal": list(range(count))},
                             "body": [{"id": "checks", "op": "call",
                                       "component": "#" + child["id"],
                                       "inputs": {"raw": {"input": "raw"},
                                                  "sample": {"item": True}}}],
                             "result": {"step": "checks", "pointer": "/ok"}}]}

    def start(self, request="checks", count=3):
        result = api.advance(str(self.root), request=request, detail=True,
                             definition=self.definition(count), inputs={"raw": {"artifact": self.raw}},
                             sources={"raw": {"source": "urn:test:shared-observation",
                                              "conditions": ["Bench assumption"]}})
        self.assertEqual(result["status"], "completed", result)
        return result["run"]

    def test_nested_repeated_checks_read_each_fixed_file_once(self):
        run = self.start()
        before = self.ledger.findings(run)
        with measure_reads(self.ledger) as metrics:
            current = evidence.recheck(self.ledger, run)

        fixed = {path: count for path, count in metrics["files"].items()
                 if Path(path).parent != self.ledger.objects}
        self.assertTrue(current["integrity"]["ok"], current)
        self.assertEqual(current["then"], before)
        self.assertEqual(current["now"], before)
        self.assertEqual(current["integrity"]["verified_steps"], 6)
        self.assertEqual(current["changes"], [])
        self.assertTrue(fixed, metrics)
        self.assertEqual(set(fixed.values()), {1}, fixed)
        self.assertEqual(set(metrics["objects"].values()), {1})

    def test_unrelated_history_does_not_add_database_records_or_file_work(self):
        run = self.start()
        with measure_reads(self.ledger) as before:
            expected = evidence.recheck(self.ledger, run)

        for index in range(40):
            unrelated = self.ledger.start({"id": "urn:test:unrelated", "revision": "revision"},
                                          {"sample": index})["id"]
            self.ledger.event(unrelated, "unrelated", {"material": self.raw})
            self.ledger.save_frame(unrelated, "unrelated", {"sample": index})
            self.ledger.finding(unrelated, {"id": "unrelated", "verdict": "unknown"})
            self.ledger.update_run(unrelated, "completed")

        with measure_reads(self.ledger) as after:
            actual = evidence.recheck(self.ledger, run)

        self.assertEqual(actual, expected)
        self.assertEqual(after, before)
        self.assertGreater(after["rows"], 0)
        self.assertGreater(after["row_bytes"], 0)
        self.assertGreater(after["hash_bytes"], 0)

    def test_duplicate_citations_share_reads_and_preserve_results(self):
        run = self.start("first")
        other = self.start("second")
        finding = self.ledger.findings(other)[0]
        citation = {"run": other, "support": evidence.support_identity(finding)}
        with measure_reads(self.ledger) as once:
            expected = evidence.recheck(self.ledger, run, additional=[citation])
        with measure_reads(self.ledger) as many:
            actual = evidence.recheck(self.ledger, run, additional=[citation] * 8)

        self.assertTrue(expected["integrity"]["ok"], expected)
        self.assertEqual(actual, expected)
        for field in ("queries", "rows", "row_bytes", "objects", "files", "file_bytes"):
            self.assertEqual(many[field], once[field], field)
        self.assertEqual(set(many["objects"].values()), {1})

    def test_output_materials_share_verification_with_their_consumers(self):
        (self.root / "checks.py").write_text(
            "def produce(inputs, parameters):\n    return b'raw'\n"
            "def check(inputs, parameters):\n    return inputs['raw'] == b'raw'\n")
        definition = {"format": model.FORMAT, "id": "urn:test:output-material", "version": "1",
                      "title": "Checked output bytes", "scope": "Recorded output material",
                      "process": [{"id": "produce", "op": "run", "effect": "pure",
                                   "driver": {"kind": "python", "source": "checks.py",
                                              "function": "produce"}},
                                  {"id": "check", "op": "run", "effect": "pure",
                                   "inputs": {"raw": {"step": "produce"}},
                                   "driver": {"kind": "python", "source": "checks.py",
                                              "function": "check"}}],
                      "claims": [{"id": "bytes", "checks": ["check"],
                                  "arguments": {"material": {"step": "produce"}}}]}
        result = api.advance(str(self.root), request="output", definition=definition, detail=True)
        self.assertTrue(result["acceptance"]["accepted"], result)
        with measure_reads(self.ledger) as metrics:
            current = evidence.recheck(self.ledger, result["run"])
        self.assertTrue(current["integrity"]["ok"], current)
        self.assertEqual(metrics["objects"][self.raw], 1)
        self.assertEqual(current["now"], current["then"])

    def test_each_use_compares_its_own_expected_digest_for_the_same_tool_path(self):
        tool = self.root / "tool"
        tool.write_bytes(b"tool version one")
        tool.chmod(0o755)
        definition = self.definition(count=1)
        for step in definition["components"]["urn:test:io-checks"]["process"]:
            step["driver"]["tools"] = {"TEST_TOOL": str(tool)}
        first = api.advance(str(self.root), request="tool-one", definition=definition,
                            inputs={"raw": {"artifact": self.raw}}, detail=True)["run"]
        tool.write_bytes(b"tool version two")
        second = api.advance(str(self.root), request="tool-two", definition=definition,
                             inputs={"raw": {"artifact": self.raw}}, detail=True)["run"]
        support = evidence.support_identity(self.ledger.findings(first)[0])
        with measure_reads(self.ledger) as metrics:
            current = evidence.recheck(self.ledger, second,
                                       additional=[{"run": first, "support": support}])
        self.assertEqual(metrics["files"][str(tool)], 1)
        self.assertFalse(current["integrity"]["ok"], current)
        self.assertTrue(all(issue["run"] == first and issue["reason"] == "tool_material_mismatch"
                            for issue in current["integrity"]["issues"]), current)
        self.assertEqual(current["now"], current["then"])
        self.assertEqual(current["changes"], [])

    def test_a_new_assessment_rereads_missing_corrupt_and_restored_objects(self):
        run = self.start()
        expected = self.ledger.findings(run)
        path = self.ledger.objects / self.raw.removeprefix("sha256:")
        for state in ("original", "missing", "corrupt", "restored"):
            with self.subTest(state=state):
                if state == "missing":
                    path.unlink()
                elif state in {"corrupt", "restored"}:
                    path.write_bytes(b"changed" if state == "corrupt" else b"raw")
                with measure_reads(self.ledger) as metrics:
                    current = evidence.recheck(self.ledger, run)
                self.assertGreater(metrics["objects"][self.raw], 0)
                self.assertEqual(current["then"], expected)
                self.assertEqual(self.ledger.findings(run), expected)
                self.assertFalse(current["reexecuted"])
                if state in {"original", "restored"}:
                    self.assertEqual(current["now"], expected)
                    self.assertTrue(current["integrity"]["ok"], current)
                else:
                    self.assertFalse(current["integrity"]["ok"], current)
                    self.assertEqual({item["verdict"] for item in current["now"]}, {"unknown"})

    def test_repeated_withdrawal_and_restoration_do_not_reuse_an_earlier_verdict(self):
        run = self.start()
        expected = evidence.recheck(self.ledger, run)
        for identity in (self.raw, "urn:test:shared-observation"):
            with self.subTest(identity=identity):
                withdrawn = evidence.recheck(self.ledger, run, withdrawn=[identity])
                self.assertFalse(withdrawn["integrity"]["ok"], withdrawn)
                self.assertEqual({item["verdict"] for item in withdrawn["now"]}, {"unknown"})
                restored = evidence.recheck(self.ledger, run)
                self.assertEqual(restored, expected)

    def test_new_assessments_detect_package_runtime_and_tool_changes(self):
        runtime, tool = self.root / "python", self.root / "tool"
        shutil.copyfile(sys.executable, runtime)
        runtime.chmod(0o755)
        tool.write_bytes(b"fixed tool identity")
        tool.chmod(0o755)
        definition = self.definition()
        for step in definition["components"]["urn:test:io-checks"]["process"]:
            step["driver"].update(runtime=str(runtime), tools={"TEST_TOOL": str(tool)})
        run = api.advance(str(self.root), request="local-runtime", definition=definition,
                          inputs={"raw": {"artifact": self.raw}}, detail=True)["run"]
        expected = self.ledger.findings(run)
        self.assertTrue(evidence.recheck(self.ledger, run)["integrity"]["ok"])
        snapshot = self.ledger.frames(run)["$program"]
        child = next(item for item in snapshot["components"].values()
                     if item["id"] == "urn:test:io-checks")
        package = Path(child["directory"]) / "checks.py"
        for path, reason in ((package, "component_material_mismatch"),
                             (runtime, "runtime_material_mismatch"),
                             (tool, "tool_material_mismatch")):
            original = path.read_bytes()
            with self.subTest(path=path):
                path.write_bytes(original + b"changed")
                current = evidence.recheck(self.ledger, run)
                self.assertFalse(current["integrity"]["ok"], current)
                self.assertEqual({item["verdict"] for item in current["now"]}, {"unknown"})
                self.assertTrue(all(reason == issue["reason"]
                                    for issue in current["integrity"]["issues"]), current)
                self.assertEqual(self.ledger.findings(run), expected)
                path.write_bytes(original)
                restored = evidence.recheck(self.ledger, run)
                self.assertTrue(restored["integrity"]["ok"], restored)
                self.assertEqual(restored["now"], expected)


if __name__ == "__main__":
    unittest.main()
