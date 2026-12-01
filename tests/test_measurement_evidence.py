"""A validation judgment requires observed coordinates, applicable calibration and error bounds."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.project_runtime import check_deliveries, pack
from kernal.store import Store


class MeasurementEvidenceTests(unittest.TestCase):
    def test_project_validation_guard_bands_and_source(self):
        with TemporaryDirectory() as name:
            store = Store(Path(name))
            self.addCleanup(store.close)
            source = store.blob(b"def check(outputs, parameters):\n    return True\n")
            data = store.put({"temperature": 10})
            calibration = store.put(
                {
                    "kind": "calibration",
                    "unit": "Cel",
                    "instrument": "logger",
                    "basis_ref": store.blob(b"temperature reference record"),
                }
            )
            measurement = store.put(
                {
                    "kind": "measurement",
                    "unit": "Cel",
                    "instrument": "logger",
                    "acquisition_id": "observation-1",
                    "method": "contact probe",
                    "subject": "urn:sample",
                    "material_ref": data,
                    "pointer": "/temperature",
                }
            )
            uncertainty = store.put(
                {
                    "kind": "absolute_error_bound",
                    "measurement_ref": measurement,
                    "bound": "0.2",
                    "unit": "Cel",
                    "calibration_ref": calibration,
                }
            )
            oracle = {
                "measurement_ref": measurement,
                "uncertainty_ref": uncertainty,
                "output_port": "temperature",
                "output_pointer": "",
                "absolute_tolerance": "0.5",
            }
            check = {
                "id": "sample-agreement",
                "output": "temperature",
                "source_ref": source,
                "axis": "validation",
                "reference_ref": store.put(oracle),
            }
            target = {"type": "temperature", "subject": {"instance": "urn:sample"}, "unit": "Cel"}
            project = {"materials": {}, "checks": [check], "outputs": [target]}
            route = {"parameters": {}, "bindings": {}, "route_ref": store.put("route")}

            def assess(value):
                return check_deliveries(
                    store, project, route, {"temperature": pack(store, value, target)}, set(), set()
                )[0]["verdict"]

            self.assertEqual(assess(10.3), "supported")
            self.assertEqual(assess(10.4), "unknown")
            self.assertEqual(assess(11), "refuted")
            check["source_ref"] = store.blob(b"def check(outputs, parameters):\n    return False\n")
            self.assertEqual(assess(11), "refuted")
            check["source_ref"] = source
            observation = store.get(measurement)
            measured_difference = store.put(dict(observation, role="difference"))
            difference_error = store.put(dict(store.get(uncertainty), measurement_ref=measured_difference))
            check["reference_ref"] = store.put(dict(oracle, measurement_ref=measured_difference,
                                                   uncertainty_ref=difference_error))
            target["role"] = "point"
            self.assertEqual(assess(10), "unknown")
            target["role"] = "difference"
            self.assertEqual(assess(10), "supported")
            check["reference_ref"] = store.put(
                dict(oracle, measurement_ref=store.put("not a measurement"))
            )
            self.assertEqual(assess(10), "unknown")
