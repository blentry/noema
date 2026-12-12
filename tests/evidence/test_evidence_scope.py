"""Qualification uses pinned, independent implementations and observations."""

import unittest
from pyoxigraph import NamedNode, Literal

from noema.workflow import BLOB
from tests.support.assessment import CaseFixture


class EvidenceScopeTests(CaseFixture, unittest.TestCase):
    def test_same_source_or_shared_oracle_helper_cannot_qualify(self):
        self.replace("checker", "source", NamedNode(BLOB + self.target_ref))
        self.assertEqual(self.result()["code"], "same_source")
        self.source("checker", b"def compare(values, p):\n    return True")
        self.turtle(
            f':checker n:module :helper . :helper n:name "helper" ; '
            f"n:source <{BLOB + self.target_ref}> ."
        )
        self.assertEqual(self.result()["code"], "same_source")

    def test_checker_code_in_nested_target_parameters_is_shared_source(self):
        from noema.workflow import n
        from tests.support.assessment import ex

        source = next(self.db.quads_for_pattern(ex("checker"), n("source"), None, self.graph))
        self.turtle(
            "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> . "
            f""":target n:parameters '{{"entry":{{"@id":"{source.object.value}"}}}}'^^rdf:JSON ."""
        )
        self.assertEqual(self.result()["code"], "same_source")

    def test_formatted_copy_or_shared_acquisition_is_not_independent(self):
        self.source("reference", b"3.000\n")
        self.assertEqual(self.result()["code"], "shared_reference")
        self.source("reference", b'{"expected":6}')
        self.turtle(':input n:acquisitionId "one" . :reference n:acquisitionId "one" .')
        self.assertEqual(self.result()["code"], "shared_reference")

    def test_lineage_of_fixed_inputs_and_references_is_checked(self):
        self.turtle(":input <http://www.w3.org/ns/prov#wasDerivedFrom> :reference .")
        result = self.result()
        self.assertFalse(result["positive"])
        self.assertEqual(result["code"], "shared_reference")

    def test_independence_uses_actual_target_execution_sources_only(self):
        self.turtle(f":irrelevant a n:Bound ; n:source <{BLOB + self.target_ref}> .")
        self.replace("claim", "evidenceKind", Literal("simulation"))
        self.replace("criterion", "evidenceKind", Literal("simulation"))
        result = self.result()
        self.assertEqual((result["positive"], result["evidence_kind"]), (True, ["simulation"]))

    def test_unresolved_acquisition_and_declared_partition_remain_conditional(self):
        self.turtle(':reference n:acquisitionId "one" .')
        self.assertEqual(self.result()["verdict"], "conditional")
        self.turtle(
            ':input n:acquisitionId "one" ; n:partition "training" . '
            ':reference n:partition "holdout" . :case n:independence "declared_partition" .'
        )
        result = self.result()
        self.assertEqual((result["verdict"], result["positive"]), ("conditional", False))
        self.replace("input", "partition", Literal("holdout"))
        self.assertEqual(self.result()["verdict"], "unknown")

    def test_each_claim_is_endorsed_with_its_own_evidence_kind(self):
        from noema.workflow import n
        from tests.support.assessment import ex

        self.turtle(
            ":goal n:acceptance :second . :second n:checker :separate ; "
            'n:minGrade 2 ; n:evidenceKind "simulation" . '
            ':separate n:function "check" ; n:evidenceKind "simulation" .'
        )
        self.source("separate", b'def check(values, p):\n    return values["y"] == 6')
        result = self.result()
        self.assertTrue(result["positive"])
        graph = NamedNode(result["assessment_graph"])
        actual = {}
        for j in result["claim_judgments"]:
            node = NamedNode(j)
            (claim,) = self.db.quads_for_pattern(node, n("claim"), None, graph)
            (kind,) = self.db.quads_for_pattern(node, n("evidenceKind"), None, graph)
            actual[claim.object] = kind.object.value
        self.assertEqual(actual, {ex("claim"): "test", ex("second"): "simulation"})
