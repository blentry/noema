"""Published qualification and runtime evidence tests."""

from pathlib import Path
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat

from noema.assessment import assess
from noema.workflow import BLOB, TYPE, USED, n
from tests.support.assessment import CaseFixture, ex


class AssessmentTests(CaseFixture, unittest.TestCase):
    def _register(self, graph, kind):
        from noema.graph_workspace import DIGEST, KIND, REGISTRY, fingerprint

        self.db.add(Quad(graph, DIGEST, Literal(fingerprint(self.db.quads_for_pattern(
            None, None, None, graph
        ))), REGISTRY))
        self.db.add(Quad(graph, KIND, Literal(kind), REGISTRY))

    def _domain_ontology(self, *, contradictory=False):
        from noema.ontology import load

        load(self.db)
        graph = ex("domain-ontology")
        extra = (
            f":thing a <{NamedNode('http://purl.obolibrary.org/obo/BFO_0000040').value}>, "
            f"<{NamedNode('http://purl.obolibrary.org/obo/BFO_0000015').value}> ."
            if contradictory
            else ""
        )
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix d: <urn:test:assessment:domain/> . "
                "@prefix n: <https://w3id.org/noema/> . "
                "@prefix owl: <http://www.w3.org/2002/07/owl#> . "
                "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . "
                "d:domain a owl:Ontology ; owl:versionIRI <urn:test:assessment:domain/version/1> . "
                ":DomainComponent rdfs:subClassOf n:Component . "
                ":reading rdfs:subClassOf :number . " + extra
            ),
            format=RdfFormat.TURTLE,
            to_graph=graph,
        )
        self._register(graph, "ontology")
        return graph

    def test_public_assess_follows_published_uses_graph_and_reasoned_membership(self):
        from tempfile import TemporaryDirectory

        from noema.api import _handle
        from noema.graph_workspace import write_blob

        domain = self._domain_ontology()
        self.db.remove(Quad(ex("component"), TYPE, n("Component"), self.graph))
        self.turtle(
            ":component a :DomainComponent ; n:usesGraph :domain-ontology . "
            ":goal n:usesGraph :domain-ontology ."
        )
        self._register(self.graph, "knowledge")
        with TemporaryDirectory() as directory:
            for raw in self.blobs.values():
                write_blob(directory, raw)
            result = _handle(
                self.db,
                None,
                Path(directory),
                "assess",
                {"case": ex("case").value, "graphs": [self.graph.value]},
            )
        self.assertEqual((result["status"], result["positive"]), ("passed", True), result)
        assessment = NamedNode(result["assessment_graph"])
        self.assertIn(Quad(assessment, n("usesGraph"), domain, assessment), self.db)
        judgment = NamedNode(result["judgment"])
        self.assertTrue(list(self.db.quads_for_pattern(judgment, n("semanticBasis"), None, assessment)))
        self.assertTrue(list(self.db.quads_for_pattern(judgment, n("reasoningGraph"), None, assessment)))

    def test_public_assess_resolves_published_owl_import_without_repeating_ontology_graph(self):
        from tempfile import TemporaryDirectory

        from noema.api import _handle
        from noema.graph_workspace import write_blob

        domain = self._domain_ontology()
        self.db.remove(Quad(ex("component"), TYPE, n("Component"), self.graph))
        self.turtle(
            ":component a :DomainComponent . "
            ":case <http://www.w3.org/2002/07/owl#imports> "
            "<urn:test:assessment:domain/domain> ."
        )
        self._register(self.graph, "knowledge")
        with TemporaryDirectory() as directory:
            for raw in self.blobs.values():
                write_blob(directory, raw)
            result = _handle(
                self.db,
                None,
                Path(directory),
                "assess",
                {"case": ex("case").value, "graphs": [self.graph.value]},
            )
        self.assertEqual((result["status"], result["positive"]), ("passed", True), result)
        assessment = NamedNode(result["assessment_graph"])
        self.assertIn(Quad(assessment, n("usesGraph"), domain, assessment), self.db)

    def test_public_assess_blocks_a_contradictory_published_semantic_scope(self):
        from tempfile import TemporaryDirectory

        from noema.api import _handle
        from noema.graph_workspace import write_blob

        self._domain_ontology(contradictory=True)
        self.turtle(":case n:usesGraph :domain-ontology .")
        self._register(self.graph, "knowledge")
        with TemporaryDirectory() as directory:
            for raw in self.blobs.values():
                write_blob(directory, raw)
            result = _handle(
                self.db,
                None,
                Path(directory),
                "assess",
                {"case": ex("case").value, "graphs": [self.graph.value]},
            )
        self.assertEqual(
            (result["status"], result["code"], result["positive"]),
            ("blocked", "semantic_inconsistent", False),
            result,
        )
        self.assertIsNone(result["execution"])

    def test_domain_subclass_and_port_types_share_selected_ontology_scope(self):
        self.db.remove(Quad(ex("component"), TYPE, n("Component"), self.graph))
        self.turtle(':component a :Estimator . :goal n:outputPort :out .')
        self.replace("offered", "concept", ex("reading"))
        self.replace("out", "concept", ex("reading"))
        self.replace("goal", "outputPort", ex("required"))
        self.turtle(':required n:portName "y" ; n:concept :number .')
        domain = ex("domain")
        subclass = NamedNode("http://www.w3.org/2000/01/rdf-schema#subClassOf")
        self.db.extend([Quad(ex("Estimator"), subclass, n("Component"), domain),
                        Quad(ex("reading"), subclass, ex("number"), domain)])
        with self.assertRaisesRegex(ValueError, "component revision"):
            self.result()
        result = assess(self.db, ex("case"), [self.graph], ontology_graphs=[domain],
                        load_blob=self.blobs.__getitem__, save_blob=self.save)
        self.assertTrue(result["positive"], result)
        graph = NamedNode(result["assessment_graph"])
        self.assertIn(Quad(graph, n("usesGraph"), domain, graph), self.db)

    def test_detached_revision_binding_evidence_and_scope(self):
        from noema.scope_evidence import entails

        self.db.remove(Quad(ex("component"), n("entry"), ex("target"), self.graph))
        releases = [ex("solver-v1"), ex("solver-v2")]
        for v, release in enumerate(releases, 1):
            raw = f'def run(v,p): return {{"y": v["x"] * {v + 1}}}'.encode()
            self.db.load(input=(
                '@prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> . '
                f':solver a n:Implementation ; n:implements :component ; n:componentGraph :revision ; '
                f'n:version "solver-{v}" ; n:scope :bench ; n:entry :step{v} . '
                f':step{v} a n:Bound ; n:realization "python" ; n:source <{BLOB+self.save(raw)}> ; '
                f'n:next :done{v} . :done{v} a n:Final .'
            ), format=RdfFormat.TURTLE, to_graph=release)
        self.turtle(':case n:componentGraph :revision ; n:implementation :solver ; '
                    'n:implementationGraph :solver-v1 ; n:scopeVersion "bench-4" . '
                    ':scope a :bench .')
        self.replace("scope", "version", Literal("bench-4"))
        graphs = [self.graph, *releases]
        def evaluate():
            return assess(self.db, ex("case"), graphs, load_blob=self.blobs.__getitem__, save_blob=self.save)

        result = evaluate()
        self.assertTrue(result["positive"], result)
        assessment = NamedNode(result["assessment_graph"])
        judgment = NamedNode(result["judgment"])
        for prop, obj in [("componentGraph", self.graph), ("implementation", ex("solver")),
                          ("implementationGraph", releases[0]), ("implementationVersion", Literal("solver-1")),
                          ("version", Literal("1")), ("scopeVersion", Literal("bench-4"))]:
            self.assertIn(Quad(judgment, n(prop), obj, assessment), self.db)
        self.assertNotIn(Quad(assessment, n("usesGraph"), releases[1], assessment), self.db)
        req_graph = ex("requirements")
        self.db.load(input=(
            '@prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> . '
            ':need n:component :component ; n:componentGraph :revision ; n:claim :claim ; '
            'n:target "realization" ; n:realization "python" ; n:scope :scope ; '
            'n:axis "verification" ; n:evidenceKind "test" ; n:minGrade 2 .'
        ), format=RdfFormat.TURTLE, to_graph=req_graph)
        def evidence():
            return entails(self.db, ex("need"), [*graphs, req_graph, assessment])["status"]

        self.assertEqual(evidence(), "unknown")
        self.db.add(Quad(ex("need"), n("implementation"), ex("solver"), req_graph))
        for release, status in zip(releases, ("pass", "unknown")):
            pin = Quad(ex("need"), n("implementationGraph"), release, req_graph)
            self.db.add(pin)
            self.assertEqual(evidence(), status)
            self.db.remove(pin)
        self.replace("case", "implementationGraph", releases[1])
        self.assertEqual(evaluate()["status"], "failed")
        self.db.remove(Quad(ex("scope"), TYPE, ex("bench"), self.graph))
        self.assertEqual(evaluate()["code"], "scope_mismatch")

    def test_scoped_oracle_through_normal_workflow_and_idempotence(self):
        result = self.result()
        self.assertEqual(
            (result["status"], result["positive"], result["grade"]), ("passed", True, 2)
        )
        graph = NamedNode(result["assessment_graph"])
        judgment = NamedNode(result["judgment"])
        self.assertFalse(list(self.db.quads_for_pattern(judgment, n("semanticBasis"), None, graph)))
        for prop, value in (
            ("scope", ex("scope")),
            ("componentGraph", self.graph),
            ("version", Literal("1")),
            ("claim", ex("claim")),
            ("target", Literal("realization")),
            ("axis", Literal("verification")),
        ):
            self.assertIn(Quad(judgment, n(prop), value, graph), self.db)
        run = NamedNode(result["execution"])
        self.assertIn(Quad(graph, USED, run, graph), self.db)
        events = list(self.db.quads_for_pattern(None, TYPE, n("CheckEvidence"), run))
        self.assertEqual(len(events), 2)
        for event in events:
            self.assertIn(Quad(judgment, n("evidence"), event.subject, graph), self.db)
        size = len(self.db)
        self.assertEqual(result, self.result())
        self.assertEqual(len(self.db), size)

    def test_projected_output_is_derived_before_claim_and_oracle_evaluation(self):
        self.source("target", b'def run(v,p): return {"report": {"value": 2 * v["x"]}}')
        self.source("criterion", b'def check(v,p): return v["y"] == 6')
        self.turtle("""
            :component n:outputPort :report .
            :report n:portName "report" ; n:concept :Report .
            :out n:projectFrom :report ; n:pointer "/value" .
            :claim n:portName "y" .
        """)
        result = self.result()
        self.assertTrue(result["positive"], result)
        (item,) = result["claim_results"]
        self.assertEqual((item["claim"], item["verdict"]), (ex("claim").value, "pass"))
        self.assertEqual(item["bindings"][0]["data_key"], "output/y")
        self.turtle(':out n:valueType "integer" ; n:max 5 .')
        rejected = self.result()
        self.assertEqual((rejected["status"], rejected["code"]), ("failed", "interface_mismatch"))

    def test_circular_claims_have_no_qualification_even_if_both_checks_pass(self):
        self.turtle("""
            :goal n:acceptance :other . :claim n:premise :other .
            :other n:scope :scope ; n:checker :criterion ; n:minGrade 2 ;
                n:evidenceKind "test" ; n:premise :claim .
        """)
        result = self.result()
        self.assertEqual((result["status"], result["positive"]), ("blocked", False))
        self.assertEqual(len(result["claim_results"]), 2)
        self.assertEqual({c["verdict"] for c in result["claim_results"]}, {"unknown"})

    def test_missing_selected_revision_and_unrelated_graph_do_not_supply_a_case(self):
        with self.assertRaises(ValueError):
            assess(self.db, ex("case"), [], load_blob=self.blobs.get, save_blob=self.save)
        self.turtle(":case n:usesGraph :absent .")
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.result()

    def test_execution_reads_pinned_material(self):
        self.blobs[self.input_ref] = b"4"
        with self.assertRaisesRegex(ValueError, "match"):
            self.result()

    def test_case_checker_receives_its_pinned_relative_resources(self):
        checker = (
            b"from pathlib import Path\n"
            b"def compare(values, parameters):\n"
            b"    content = (Path(__file__).resolve().parent / 'resources/oracle.txt').read_text(encoding='utf-8')\n"
            b"    return values['y'] == parameters['reference']['expected'] and content == 'independent reference\\n'\n"
        )
        self.source("checker", checker)
        resource_ref = self.save(b"independent reference\n")
        self.turtle(
            f':checker n:resource [ n:name "resources/oracle.txt" ; '
            f'n:source <{BLOB + resource_ref}> ] .'
        )

        result = self.result()

        self.assertTrue(result["positive"], result)

    def test_changed_reference_has_distinct_assessment_and_does_not_replace_first(self):
        first = self.result()
        self.source("reference", b'{"expected":7}')
        second = self.result()
        self.assertEqual((second["status"], second["code"]), ("failed", "oracle_mismatch"))
        self.assertNotEqual(first["assessment_graph"], second["assessment_graph"])
        self.assertTrue(self.db.contains_named_graph(NamedNode(first["assessment_graph"])))
