"""Public source pins and the numerical controls on the shipped scientific code."""

from base64 import b64decode
from hashlib import sha256
from importlib.resources import files
import json
import unittest

from pyoxigraph import NamedNode

from tests.vocabulary_fixtures import ProtocolCase
from kernal.rdf import NOEMA


class SciencePublicationTests(ProtocolCase):
    def test_scientific_component_source_can_be_recovered_from_its_published_graph(self):
        concept = "urn:noema:type:nonlinear_fit_report"
        candidates = self.result("discover", output=concept)["candidates"]
        (solver,) = (c for c in candidates if c["component"].endswith("/misra1a_fit"))
        published = self.graph(solver["graph"])
        graph = NamedNode(solver["graph"])
        (entry,) = published.quads_for_pattern(
            NamedNode(solver["component"]), NamedNode(NOEMA + "entry"), None, graph
        )
        (source,) = published.quads_for_pattern(
            entry.object, NamedNode(NOEMA + "source"), None, graph
        )
        ref = source.object.value.removeprefix("urn:noema:blob:")
        raw = b64decode(self.result("blob", ref=ref)["data_base64"])
        self.assertEqual("sha256:" + sha256(raw).hexdigest(), ref)
        self.assertEqual(raw, files("kernal_library.misra").joinpath("fit.py").read_bytes())


class ScientificNumericalControls(unittest.TestCase):
    def test_closed_loop_models_and_reversed_sensor(self):
        from kernal_library.sampled_feedback import calibration, checks, model

        for subject in ("cartpole", "line_follower"):
            plant = json.loads(
                files("kernal_library.sampled_feedback").joinpath(subject + ".json").read_bytes()
            )
            for sign in (1, -1):
                with self.subTest(subject=subject, sign=sign):
                    sensor = calibration.run({"calibration": {"sign": sign}}, {})
                    trajectory = model.simulate({"model": plant, **sensor}, {})
                    self.assertTrue(checks.trajectory(trajectory, {}))
                    report = model.measure(trajectory, {"subject": subject})
                    self.assertEqual(getattr(checks, subject)(report, {}), sign == 1)
                    other = "cartpole" if subject == "line_follower" else "line_follower"
                    with self.assertRaisesRegex(ValueError, "subject"):
                        model.measure(trajectory, {"subject": other})

    def test_misra_reference_and_measurement_direction(self):
        from kernal_library.misra import checks, fit

        samples = files("kernal_library.misra").joinpath("Misra1a.dat").read_bytes()
        outputs = fit.run({"observations": samples}, {})
        self.assertTrue(checks.reference(outputs, {}))
        report = outputs["report"]
        report["input_property"], report["output_property"] = (
            report["output_property"],
            report["input_property"],
        )
        self.assertFalse(checks.reference(outputs, {}))
        with self.assertRaisesRegex(ValueError, "NIST observations"):
            fit.run({"observations": b"different experiment"}, {})
