"""Physical validation requires observed coordinates, calibration and uncertainty."""

import unittest
from pyoxigraph import Literal

from noema.workflow import BLOB
from tests.evidence.test_verification_methods import FoundationCase


class MeasurementEvidenceTests(FoundationCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.select_verifier("measurement")
        self.replace("case", "axis", Literal("validation"))
        self.replace("claim", "evidenceKind", Literal("measurement"))
        self.replace("criterion", "evidenceKind", Literal("measurement"))
        self.source("checker", b"def compare(values, p):\n    return True")
        measured = self.save(b'{"reading":5.7}')
        basis = self.save(b"calibration series")
        self.turtle(f"""
            :reference n:measurement :observation ; n:uncertainty :error ; n:absoluteTolerance "0.5" .
            :observation a n:Measurement ; n:material :measured ; n:hasUnit :volt ;
                n:instrument :meter ; n:subjectInstance :sample ; n:acquisitionId "obs-1" ;
                n:method "probe" ; n:portName "y" ; n:pointer "" ; n:observationPointer "/reading" .
            :error a n:AbsoluteErrorBound ; n:measurement :observation ;
                n:calibration :cal ; n:bound "0.2" ; n:hasUnit :volt .
            :cal a n:Calibration ; n:hasUnit :volt ; n:instrument :meter ; n:basis <{BLOB + basis}> .
            :measured a n:Material ; n:mediaType "application/json" ; n:source <{BLOB + measured}> .
            :out n:hasUnit :volt ; n:subjectInstance :sample .
            :input n:acquisitionId "fit-1" .
        """)

    def test_error_guard_bands(self):
        self.assertTrue(self.result()["positive"])
        self.source("measured", b'{"reading":5.6}')
        self.assertEqual(self.result()["code"], "uncertainty_overlap")
        self.source("measured", b'{"reading":5.2}')
        self.assertEqual(self.result()["status"], "failed")

    def test_simulation_or_unverified_reference_cannot_establish_physical_validation(self):
        self.replace("claim", "evidenceKind", Literal("simulation"))
        result = self.result()
        self.assertEqual(
            (result["axis"], result["status"], result["positive"]), ("validation", "blocked", False)
        )
        self.replace("claim", "evidenceKind", Literal("measurement"))
        self.replace("criterion", "evidenceKind", Literal("measurement"))
        self.replace("observation", "acquisitionId", Literal("fit-1"))
        self.assertEqual(self.result()["code"], "invalid_measurement")

    def test_calibration_and_role_are_scoped(self):
        self.turtle(':out n:role "point" . :observation n:role "difference" .')
        self.assertEqual(self.result()["status"], "blocked")
        self.replace("observation", "role", Literal("point"))
        self.assertTrue(self.result()["positive"])
        self.turtle(":cal n:hasUnit :secondUnit .")
        self.assertEqual(self.result()["status"], "blocked")

    def test_simulation_lineage_excludes_a_relabelled_observation(self):
        self.turtle(
            ":measured <http://www.w3.org/ns/prov#wasGeneratedBy> :virtualRun . "
            ":virtualRun a n:Simulation ."
        )
        result = self.result()
        self.assertEqual((result["positive"], result["verdict"]), (False, "unknown"))

    def test_an_unmarked_execution_is_not_a_measurement_record(self):
        self.turtle(
            ":measured <http://www.w3.org/ns/prov#wasGeneratedBy> :run . "
            ":run a n:WorkflowRun ."
        )
        self.assertEqual(self.result()["code"], "invalid_measurement")
        self.turtle(":run n:simulation true .")
        self.assertEqual(self.result()["code"], "invalid_measurement")
