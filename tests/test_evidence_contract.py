"""Regression contracts for evidence identity, independence and scientific scope."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.evidence import accepted, holdout_identities
from kernal.project_runtime import check_deliveries, pack
from kernal.store import Store


class EvidenceContractTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.addCleanup(self.store.close)
        self.source = self.store.blob(b"def check(values, parameters):\n    return True\n")
        self.raw = self.store.put({"observed": 3})
        self.reference = self.store.put({"expected": 3})
        self.output = pack(self.store, 3, "result")
        self.inputs = {
            "training": {
                "type": "data",
                "encoding": "json",
                "blob_ref": self.raw,
                "acquisition_id": "run-a",
                "partition": "development",
            },
            "unused": {
                "type": "data",
                "encoding": "json",
                "blob_ref": self.reference,
                "acquisition_id": "run-b",
            },
        }
        self.check = {
            "id": "agreement",
            "output": "result",
            "source_ref": self.source,
            "holdout_refs": [self.reference],
            "holdout_origins": {self.reference: {"acquisition_id": "run-b"}},
        }

    def assess(self):
        manifest = {"outputs": ["result"], "checks": [self.check], "materials": self.inputs}
        route = {
            "route_ref": self.store.put("route"),
            "parameters": {},
            "bindings": {"$goal/0": ["calc", "value"], "calc/data": ["material", "training"]},
        }
        return check_deliveries(
            self.store, manifest, route, {"result": self.output}, set(), set(), phase="final"
        )[0]

    def test_independence_traces_inputs_and_declared_ancestors(self):
        self.assertEqual(self.assess()["verdict"], "supported")
        self.inputs["training"]["derived_from"] = ["unused"]
        judgment = self.assess()
        self.assertEqual(judgment["verdict"], "unknown")
        self.assertFalse(judgment["held_out"])
        self.assertEqual(set(judgment["material_refs"]), {"training", "unused"})
        self.inputs["training"].pop("derived_from")
        self.inputs["training"]["blob_ref"] = self.store.blob(b'{ "expected" : 3.000 }')
        self.assertEqual(self.assess()["verdict"], "unknown")

    def test_unknown_lineage_and_prespecified_partitions_expose_premises(self):
        self.inputs["training"].pop("acquisition_id")
        self.assertEqual(self.assess()["verdict"], "conditional")
        self.inputs["training"]["acquisition_id"] = "run-b"
        self.assertEqual(self.assess()["verdict"], "unknown")
        self.check["independence"] = "declared_partition"
        self.check["holdout_origins"][self.reference]["partition"] = "evaluation"
        judgment = self.assess()
        self.assertEqual(judgment["verdict"], "conditional")
        self.assertFalse(accepted(judgment, {"agreement": self.check}))
        self.check["accept_conditional"] = True
        self.assertTrue(accepted(judgment, {"agreement": self.check}))

    def test_newline_and_acquisition_both_identify_consumed_observations(self):
        formatted = self.store.blob(b'{ "expected": 3.0 }\n')
        self.check["holdout_origins"][formatted] = {"acquisition_id": "misnamed"}
        keys = holdout_identities(self.store, self.check, self.reference)
        self.assertEqual(keys[0], holdout_identities(self.store, self.check, formatted)[0])
        changed = self.store.put({"expected": 3, "operator": "new header"})
        self.check["holdout_origins"][changed] = {"acquisition_id": "run-b"}
        self.assertEqual(keys[1], holdout_identities(self.store, self.check, changed)[1])
