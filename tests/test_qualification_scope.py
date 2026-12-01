"""Exact range arithmetic and conservative intersections for qualification judgments."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal import eligibility, qualification, qualification_scope as scope, semantics
from kernal.contracts import validate
from kernal.store import Problem, Store
from kernal.registration import register_package


def bounded(lo, hi, pointer="/values/0"):
    return {"ranges": {"reading": {pointer: {"min": lo, "max": hi}}}}


class QualificationScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.addCleanup(self.store.close)
        vocab = register_package(self.store, {
            "schema": "noema.package/3", "id": "urn:test:scope", "version": "1.0.0",
            "vocabulary": {"terms": [{
                "id": "urn:test:json", "kind": "artifact_type", "label": "Reading",
                "definition": "A numeric reading", "encoding": "json",
            }]},
        })
        self.subject = {"subjects": {"reading": "urn:test:sensor-alpha"}}
        port = {"name": "reading", "direction": "out", "type": "urn:test:json",
                "subject": {"instance": "urn:test:sensor-alpha"}}
        with semantics.use(self.store, self.store.snapshot()):
            ref = self.store.material(
                self.store.blob(b'{"values":[0.1000000000000000000001], "a/b~c":"1/3"}'),
                port, "application/json", [vocab],
            )
        self.exact = {"inputs": {"reading": ref}}

    def test_exact_material_implies_concrete_subject_and_only_matching_ranges(self):
        asserted = {**bounded("1/10", "1"), **self.subject}
        self.assertTrue(scope.contains(self.store, asserted, self.exact))
        self.assertFalse(scope.contains(self.store, self.exact, asserted))
        self.assertFalse(scope.contains(self.store, bounded("0", "1/10"), self.exact))
        self.assertTrue(scope.contains(self.store, bounded("1/3", "1/3", "/a~1b~0c"), self.exact))
        other_subject = {"subjects": {"reading": "urn:test:other"}}
        self.assertIsNone(scope.intersection(self.store, self.exact, other_subject))
        self.assertIsNone(scope.intersection(self.store, self.exact, bounded("1", "2")))
        self.assertIsNone(scope.intersection(self.store, self.exact, bounded("0", "1", "/missing")))
        self.assertFalse(scope.contains(self.store, asserted, {"inputs": {}}))

    def test_value_scope_accepts_json_spacing_and_preserves_meaning(self):
        ref = self.exact["inputs"]["reading"]
        descriptor = self.store.get(ref)

        def variant(raw):
            return {"inputs": {"reading": self.store.put(dict(descriptor, blob_ref=self.store.blob(raw)))}}
        same = variant(b'{ "a/b~c" : "1/3", "values" : [0.10000000000000000000010] }')
        different = variant(b'{ "a/b~c":"1/3", "values":[0.1] }')
        asserted = {"values": {"reading": ref}}
        self.assertTrue(scope.contains(self.store, asserted, same))
        self.assertFalse(scope.contains(self.store, self.exact, same))
        self.assertFalse(scope.contains(self.store, asserted, different))

    def test_touching_closed_intervals_overlap_and_independent_fields_may_overlap(self):
        self.assertTrue(scope.contains(self.store, bounded("0", "0.5"), bounded("1/10", "1/2")))
        self.assertFalse(scope.contains(self.store, bounded("0", "0.5"), bounded("0", "1")))
        self.assertEqual(scope.intersection(self.store, bounded("0", "1/2"), bounded("0.5", "1")),
                         bounded("1/2", "1/2"))
        self.assertIsNone(scope.intersection(self.store, bounded("0", "1/3"), bounded("0.5", "1")))
        unrelated = bounded("9", "10", "/temperature")
        self.assertIsNotNone(scope.intersection(self.store, bounded("0", "1"), unrelated))
        self.assertFalse(scope.contains(self.store, unrelated, bounded("0", "1")))

    def test_contract_and_implementation_reject_invalid_author_scopes(self):
        for invalid in [bounded("2", "1"), bounded("NaN", "2"), bounded("0", "8", "/x~2"),
                        {"subjects": {"unknown": "urn:test:a"}},
                        {**self.exact, **bounded("3", "4")}]:
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                scope.validate_scope(self.store, invalid, ["reading"])
        with self.assertRaises(Problem):
            validate("protocol", {
                "action": "register", "mode": "qualification", "request_key": "dispose",
                "payload": {"judgment_ref": self.exact["inputs"]["reading"], "reason": "correction",
                            "scope": bounded("a", "4")},
            }, "request")

    def test_browse_requires_joint_claim_coverage_at_an_actual_use(self):
        store = self.store
        first, second = ({"check_ref": "urn:test:" + x} for x in ["first", "second"])
        component = store.put({"contract": {"post": [first, second]}})
        other = store.put(dict(store.get(self.exact["inputs"]["reading"]),
                               blob_ref=store.blob(b'{"values":[4]}')))
        package = store.put({"cases": []})
        exact_ref = self.exact["inputs"]["reading"]

        def record(claim, material, verdict):
            ref = store.put({"axis": "verification", "claims": [claim], "component_ref": component,
                             "realization_id": "first", "epoch_ref": eligibility.epoch(store),
                             "material_refs": [material], "qualification_ref": package,
                             "package_ref": package, "case_id": "sample",
                             "scope": {"inputs": {"reading": material}},
                             "verdict": verdict, "positive": verdict == "pass"})
            seq = qualification._event(store, "qualification", ref)
            store.db.execute("INSERT INTO qualification_observations VALUES(?,?,?,?,?,?)",
                             (ref, seq, package, component, "first", "realization"))
            return ref

        record(first, exact_ref, "pass")
        record(second, other, "pass")
        browse = eligibility.eligibility(store, component, "first", None, None)
        self.assertEqual(browse["status"], "unqualified")
        self.assertEqual(len(browse["uncovered_claims"]), 1)
        record(second, exact_ref, "pass")
        failure = record(first, other, "fail")
        browse = eligibility.eligibility(store, component, "first", None, None)
        self.assertEqual(browse["status"], "qualified")
        self.assertEqual(browse["counterexamples"], [failure])
        specific = eligibility.eligibility(store, component, "first", None, {"reading": other})
        self.assertEqual(specific["status"], "challenged")
