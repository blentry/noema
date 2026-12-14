"""Fixed case scopes bind versions, exact ranges and the independent attestation."""

import unittest
from pyoxigraph import Literal, NamedNode

from noema import graph_workspace as ws
from tests.evidence.test_verification_methods import FoundationCase
from tests.support.assessment import CaseFixture, ex


class QualificationScopeTests(CaseFixture, unittest.TestCase):
    def test_inclusive_bounds_and_precise_decimal_outside_bound(self):
        self.turtle(':in n:min "3" ; n:max "3" .')
        self.assertTrue(self.result()["positive"])
        self.replace("in", "min", Literal("0"))
        self.replace("in", "max", Literal("2.999999999999999999999999"))
        result = self.result()
        self.assertEqual((result["status"], result["code"]), ("failed", "interface_mismatch"))

    def test_field_coordinates_and_binding(self):
        self.turtle(
            ':in n:field :required ; n:subjectVariable "sample" . '
            ":offered n:subjectInstance :sample ; n:field :actual . "
            ':actual n:pointer "/reading" ; n:unitCode "cm" . '
            ':required n:pointer "/reading" ; n:unitCode "m" .'
        )
        self.assertEqual(self.result()["code"], "interface_mismatch")

    def test_oracle_cannot_widen_fixed_scope(self):
        self.source(
            "checker", b'def compare(values, p):\n    return {"passed": True, "scope": "all"}'
        )
        self.assertEqual(self.result()["status"], "blocked")
        self.replace("goal", "scope", ex("unbound"))
        with self.assertRaisesRegex(ValueError, "scopes"):
            self.result()

    def test_version_and_realization_must_match(self):
        self.replace("case", "realization", Literal("alternate"))
        with self.assertRaisesRegex(ValueError, "realization"):
            self.result()
        self.replace("case", "version", Literal("99"))
        with self.assertRaisesRegex(ValueError, "versions"):
            self.result()

    def test_minimum_requested_grade_is_not_an_observed_grade(self):
        self.replace("claim", "minGrade", Literal(4))
        result = self.result()
        self.assertEqual(
            (result["grade"], result["positive"], result["code"]), (2, False, "insufficient_grade")
        )


class CoverageCertificateTests(FoundationCase, unittest.TestCase):
    """The fixtures only invoke a one-line integer expression or a sample identity."""

    def setUp(self):
        super().setUp()
        self.turtle(":case n:certificate :proof .")
        self.source(
            "checker",
            b'def compare(v, p): return {"passed": True, "scope": p["scope"], '
            b'"certificate": p["certificate"]}',
        )

    def input(self, value):
        import json

        raw = json.dumps(value, separators=(",", ":")).encode()
        self.source("input", raw)
        self.replace("input", "byteLength", Literal(len(raw)))

    def params(self, params):
        import json
        from pyoxigraph import Quad
        from noema.workflow import JSON, n

        for key, value in params.items():
            self.db.add(Quad(ex("claim"), n("hasParameter"), ex(key), self.graph))
            self.replace(key, "key", Literal(key))
            term = (
                Literal(json.dumps(value), datatype=JSON)
                if isinstance(value, list)
                else Literal(value)
            )
            self.replace(key, "value", term)

    def affine(self):
        from noema.workflow import TYPE, n

        self.select_verifier("integer-affine")
        self.replace("claim", "predicate", NamedNode("urn:noema:check:output.interval"))
        self.source("target", b'def run(v, p): return {"y": -2*v["x"]["reading"] + 23}')
        self.input({"reading": 4})
        for q in list(self.db.quads_for_pattern(ex("scope"), None, None, self.graph)):
            if q.predicate in {TYPE, n("material")}:
                self.db.remove(q)
        self.turtle(
            ":case n:material :input . :proof a n:IntegerAffineCertificate . "
            ':scope a n:IntegerIntervalScope ; n:port :in ; n:pointer "/reading" ; '
            "n:min 0 ; n:max 10 . :in n:field :field . :offered n:field :field . "
            ':field n:pointer "/reading" ; n:valueType "integer" .'
        )
        self.params({"port": "y", "min": "3", "max": "23"})

    def population(self):
        from noema.scope_evidence import json_digest

        self.source("target", b'def run(v, p): return {"y": v["x"]}')
        self.select_verifier("finite-population")
        self.replace("claim", "predicate", NamedNode("urn:noema:check:population.success_fraction"))
        self.replace("case", "axis", Literal("uncertainty"))
        self.turtle(":proof a n:FinitePopulationCertificate .")
        population = list(map(str, range(10)))
        ids = ["3", "1", "9", "0", "4"]
        self.params(
            {
                "port": "y",
                "input": "x",
                "alpha": "1/20",
                "minimum_fraction": "3/5",
                "population_ref": json_digest(population),
                "sample_ids": ids,
            }
        )
        raw = {"population": population, "observations": [{"id": i, "success": True} for i in ids]}
        self.input(raw)
        return raw

    def requirement(self, scope, *, axis="verification", extra="", opt_in=False):
        from pyoxigraph import RdfFormat

        self.qgraph = ex("requirements")
        self.db.remove_graph(self.qgraph)
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> . "
                ":need n:component :component ; n:componentGraph :revision ; n:claim :claim ; "
                f'n:scope :{scope} ; n:axis "{axis}" ; n:evidenceKind "test" ; n:minGrade 2 ; '
                'n:target "realization" ; n:realization "python" . '
                + extra
                + (":need n:acceptConditional true ." if opt_in else "")
            ),
            format=RdfFormat.TURTLE,
            to_graph=self.qgraph,
        )

    def assessment_pins(self, result):
        from pyoxigraph import NamedNode
        from noema.workflow import n

        graph = NamedNode(result["assessment_graph"])
        return [q.object for q in self.db.quads_for_pattern(graph, n("usesGraph"), None, graph)]

    def entails(self, result):
        from noema.scope_evidence import entails

        return entails(
            self.db,
            ex("need"),
            [self.qgraph, result["assessment_graph"], *self.assessment_pins(result)],
            load_blob=self.blobs.__getitem__,
        )

    def test_public_assess_proves_interval_for_narrower_ranges_and_points(self):
        import tempfile
        from pathlib import Path
        from noema.api import _handle
        from noema.graph_workspace import write_blob
        from noema.ontology import load
        from noema.scope_evidence import Facts, iri

        self.affine()
        self.turtle(":component n:scope :scope ; n:claim :claim .")
        release = list(self.db.quads_for_pattern(None, None, None, self.graph))
        self.db.remove_graph(self.graph)
        load(self.db)
        ws.publish(self.db, release, "knowledge")
        with tempfile.TemporaryDirectory() as path:
            for raw in self.blobs.values():
                write_blob(path, raw)
            result = _handle(
                self.db,
                None,
                Path(path),
                "assess",
                {"case": ex("case").value, "graphs": [g.value for g in self.revisions]},
            )
        self.assertEqual(
            (result["status"], result["scope"], result["positive"]),
            ("passed", ex("scope").value, True),
            result,
        )
        facts = Facts(self.db, [iri(result["assessment_graph"])])
        cert = iri(result["certificate"])
        self.assertEqual(
            [
                facts.one(cert, p).value
                for p in ("coefficient", "intercept", "outputMin", "outputMax")
            ],
            ["-2", "23", "3", "23"],
        )
        for left, right, status in [
            (0, 10, "pass"),
            (2, 5, "pass"),
            (3, 3, "pass"),
            (-1, 3, "unknown"),
            (3, 11, "unknown"),
        ]:
            self.requirement(
                "narrow",
                extra=':narrow a n:IntegerIntervalScope ; n:version "1" ; '
                f'n:port :in ; n:pointer "/reading" ; n:min {left} ; n:max {right} .',
            )
            self.assertEqual(self.entails(result)["status"], status)
        self.requirement(
            "point", extra=':point a n:FixedMaterialScope ; n:version "1" ; n:material :input .'
        )
        self.assertEqual(self.entails(result)["status"], "pass")
        outside = self.save(b'{"reading":11}')
        self.requirement(
            "point",
            extra=':point a n:FixedMaterialScope ; n:version "1" ; n:material :other . '
            ':other n:port :offered ; n:mediaType "application/json" ; '
            f"n:source <urn:noema:blob:{outside}> .",
        )
        self.assertEqual(self.entails(result)["status"], "unknown")

    def test_insufficient_interval_source_or_oracle_never_widens_a_fixed_case(self):
        self.affine()
        self.replace("max", "value", Literal("22"))
        result = self.result()
        self.assertEqual((result["status"], result["certificate"]), ("blocked", None))
        self.assertNotEqual(result["scope"], ex("scope").value)
        self.replace("max", "value", Literal("23"))
        self.source("target", b'def run(v, p): return {"y": v["x"]["reading"]**2}')
        self.assertEqual(self.result()["code"], "unverified_certificate")
        self.source("target", b'def run(v, p): return {"y": -2*v["x"]["reading"] + 23}')
        self.source("checker", b"def compare(v, p): return True")
        self.assertFalse(self.result()["positive"])
        self.replace("case", "scope", ex("point"))
        self.replace("goal", "scope", ex("point"))
        self.turtle(':point a n:FixedMaterialScope ; n:version "1" ; n:material :input .')
        self.source(
            "checker",
            b'def compare(v, p): return {"passed":True, "scope":p["scope"], "certificate":p["certificate"]}',
        )
        self.assertEqual(self.result()["code"], "unverified_certificate")

    def test_exact_population_tail_requires_same_sample_and_explicit_premises(self):
        from noema.scope_evidence import Facts, iri

        self.population()
        result = self.result()
        self.assertEqual(
            (result["status"], result["verdict"], result["positive"]),
            ("passed", "conditional", False),
            result,
        )
        self.assertEqual(len(result["limits"]), 2)
        facts = Facts(self.db, [iri(result["assessment_graph"])])
        self.assertEqual(facts.one(iri(result["certificate"]), "pValue").value, "1/252")
        self.requirement("scope", axis="uncertainty")
        self.assertEqual(self.entails(result)["status"], "unknown")
        self.requirement("scope", axis="uncertainty", opt_in=True)
        self.assertEqual(self.entails(result)["status"], "pass")
        self.assertEqual(self.entails(result)["limits"], result["limits"])
        self.requirement("scope", axis="validation", opt_in=True)
        self.assertEqual(self.entails(result)["status"], "unknown")
        self.requirement(
            "different",
            axis="uncertainty",
            opt_in=True,
            extra=':different a n:FixedMaterialScope ; n:version "1" ; n:material :other . '
            ':other n:port :offered ; n:mediaType "application/json" ; '
            f"n:source <urn:noema:blob:{self.reference_ref}> .",
        )
        self.assertEqual(self.entails(result)["status"], "unknown")

    def test_population_requires_complete_preselected_inputs_and_raw_outcomes(self):
        raw = self.population()
        raw["observations"][0]["success"] = False
        self.input(raw)
        self.assertEqual(self.result()["code"], "unverified_certificate")
        raw["observations"][0]["success"] = True
        raw["observations"].reverse()
        self.input(raw)
        self.assertEqual(self.result()["code"], "unverified_certificate")
        raw["observations"].reverse()
        self.input(raw)
        self.source("target", b'def run(v,p): return {"y": {}}')
        self.assertEqual(self.result()["code"], "unverified_certificate")

    def test_prerequisite_checks_grade_identity_revision_and_assessment_provenance(self):
        from noema.scope_evidence import entails
        from noema.workflow import n
        from pyoxigraph import Quad, NamedNode

        self.affine()
        result = self.result()
        self.requirement("scope")
        graphs = [*self.revisions, self.qgraph, NamedNode(result["assessment_graph"])]
        self.assertEqual(entails(self.db, ex("need"), graphs)["status"], "pass")
        self.assertEqual(entails(self.db, ex("need"), graphs[:-1])["status"], "unknown")
        for prop, original, wrong in (
            ("minGrade", Literal(2), Literal(3)),
            ("axis", Literal("verification"), Literal("validation")),
            ("target", Literal("realization"), Literal("package")),
            ("claim", ex("claim"), ex("unrelated")),
            ("componentGraph", self.graph, self.qgraph),
            ("realization", Literal("python"), Literal("other")),
            ("evidenceKind", Literal("test"), Literal("measurement")),
        ):
            with self.subTest(property=prop):
                a, b = [Quad(ex("need"), n(prop), obj, self.qgraph) for obj in (original, wrong)]
                self.db.remove(a)
                self.db.add(b)
                self.assertEqual(entails(self.db, ex("need"), graphs)["status"], "unknown")
                self.db.remove(b)
                self.db.add(a)
        self.turtle(':component n:title "mutated after assessment" .')
        status = entails(self.db, ex("need"), graphs)
        self.assertIn("changed", " ".join(status["limits"]))
        self.assertEqual(status["status"], "unknown")

    def test_an_accepted_run_cannot_replace_a_missing_claim_proof(self):
        from pyoxigraph import NamedNode
        from noema.workflow import n

        self.affine()
        result = self.result()
        self.requirement("scope")
        self.assertEqual(self.entails(result)["status"], "pass")
        (item,) = result["claim_results"]
        (proof,) = item["proofs"]
        (event,) = self.db.quads_for_pattern(
            NamedNode(proof), n("evidence"), None, NamedNode(result["execution"])
        )
        self.db.remove(event)
        self.assertEqual(self.entails(result)["status"], "unknown")

    def test_conflicting_qualifications_retain_both_witnesses(self):
        from noema.assessment import assess
        from noema.scope_evidence import entails
        from noema.workflow import n

        self.db.remove(
            next(self.db.quads_for_pattern(ex("case"), n("certificate"), None, self.graph))
        )
        self.source("checker", b"def compare(d, p): return True")
        self.turtle("""
            :counterexample a n:QualificationCase ; n:component :component ; n:usesGraph :revision ;
                n:version "1" ; n:target "realization" ; n:realization "python" ;
                n:scope :scope ; n:goal :goal ; n:checker :contrary ; n:oracle :reference ;
                n:axis "verification" ; n:expectedOutcome "pass" .
            :contrary n:function "compare" .
        """)
        self.source("contrary", b"def compare(d, p): return False")
        first = self.result()
        second = assess(
            self.db,
            ex("counterexample"),
            [self.graph],
            load_blob=self.blobs.__getitem__,
            save_blob=self.save,
        )
        self.assertEqual((first["verdict"], second["verdict"]), ("pass", "fail"))
        self.requirement("scope")
        decision = entails(
            self.db,
            ex("need"),
            [self.qgraph, self.graph, first["assessment_graph"], second["assessment_graph"]],
        )
        self.assertEqual(decision["status"], "conflict")
        self.assertEqual(set(decision["judgments"]), {first["judgment"], second["judgment"]})

    def test_fixed_point_does_not_entail_a_range_or_another_acquisition(self):
        from noema.workflow import n

        for q in list(self.db.quads_for_pattern(ex("case"), n("certificate"), None, self.graph)):
            self.db.remove(q)
        self.source("checker", b"def compare(values, p): return True")
        result = self.result()
        self.assertTrue(result["positive"])
        self.requirement("scope")
        self.assertEqual(self.entails(result)["status"], "pass")
        self.requirement(
            "range",
            extra=':range a n:IntegerIntervalScope ; n:version "1" ; '
            'n:port :in ; n:pointer "/reading" ; n:min 0 ; n:max 10 .',
        )
        self.assertEqual(self.entails(result)["status"], "unknown")

    def test_population_without_protocol_or_with_substituted_population_is_unknown(self):
        from noema.workflow import n

        raw = self.population()
        raw["population"].append("new unit")
        self.input(raw)
        self.assertEqual(self.result()["code"], "unverified_certificate")
        for q in list(self.db.quads_for_pattern(ex("case"), n("certificate"), None, self.graph)):
            self.db.remove(q)
        self.source("checker", b"def compare(values, p): return True")
        self.assertEqual(self.result()["code"], "missing_certificate")

    def test_fixed_value_scope_requires_equal_json_types_and_matching_origins(self):
        from noema.workflow import TYPE, n
        from pyoxigraph import Quad

        for q in list(self.db.quads_for_pattern(ex("case"), n("certificate"), None, self.graph)):
            self.db.remove(q)
        self.db.remove(Quad(ex("scope"), TYPE, n("FixedMaterialScope"), self.graph))
        self.db.add(Quad(ex("scope"), TYPE, n("FixedValueScope"), self.graph))
        self.turtle(':input n:acquisitionId "record-A" .')
        self.source("checker", b"def compare(v,p): return True")
        result = self.result()
        for raw, acquisition, status in [
            (b"3.00", "record-A", "pass"),
            (b'"3"', "record-A", "unknown"),
            (b"3", "record-B", "unknown"),
        ]:
            ref = self.save(raw)
            self.requirement(
                "point",
                extra=':point a n:FixedMaterialScope ; n:version "1" ; n:material :other . '
                ':other n:port :offered ; n:mediaType "application/json" ; '
                f'n:acquisitionId "{acquisition}" ; n:source <urn:noema:blob:{ref}> .',
            )
            self.assertEqual(self.entails(result)["status"], status)

    def test_exact_hypergeometric_tails_match_exhaustive_small_population(self):
        from fractions import Fraction
        from itertools import combinations
        from noema.scope_evidence import json_digest
        from noema.verifiers.sampling import sample_result

        population = list("abcde")
        ids = population[:3]
        draws = list(combinations(population, len(ids)))
        for k in range(4):
            raw = {
                "population": population,
                "observations": [{"id": v, "success": i < k} for i, v in enumerate(ids)],
            }
            params = {
                "input": "x",
                "port": "y",
                "alpha": "1/20",
                "minimum_fraction": "3/5",
                "population_ref": json_digest(population),
                "sample_ids": ids,
            }
            result = sample_result(raw, params)
            tail = sum(len(set(draw) & {"a", "b"}) >= k for draw in draws)
            self.assertEqual(Fraction(result["p_value"]), Fraction(tail, len(draws)))

    def test_planner_records_only_entailed_certificate_prerequisites(self):
        from noema.route import check_plan
        from noema.workflow import TYPE, n
        from pyoxigraph import Quad, NamedNode

        self.affine()
        result = self.result()
        graph = NamedNode(result["assessment_graph"])
        for limit, status in [(10, "ready"), (11, "ready")]:
            self.requirement(
                "narrow",
                extra=":g a n:Goal ; n:requires :token ; n:available :token ; "
                "n:requiresEvidence :need . :narrow a n:IntegerIntervalScope ; "
                f'n:version "1" ; n:port :in ; n:pointer "/reading" ; n:min 0 ; n:max {limit} .',
            )
            quads, report = check_plan(
                self.db, self.qgraph, [*self.revisions, graph],
                candidate=[], load_blob=self.blobs.__getitem__,
            )
            self.assertEqual(report["status"], status, report["near_matches"])
            (decision,) = report["evidence_decisions"]
            self.assertEqual(decision["status"], "pass" if limit == 10 else "unknown")
            (recorded,) = (
                q.subject
                for q in quads
                if q.predicate == TYPE and q.object == n("EvidenceDecision")
            )
            if limit == 10:
                self.assertIn(
                    Quad(
                        recorded,
                        n("judgment"),
                        NamedNode(result["judgment"]),
                        NamedNode(report["plan_graph"]),
                    ),
                    quads,
                )
            else:
                self.assertTrue(
                    any(q.subject == recorded and q.predicate == n("limit") for q in quads)
                )
