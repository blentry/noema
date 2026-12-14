"""Candidate lookup uses RDF declarations, including separate revisions and port-only offers."""

import unittest

from pyoxigraph import Store

from noema import authoring, catalog, graph_workspace as ws
from noema.library_graph import discover
from tests.support.vocabulary import BASE, component, document


class CatalogTests(unittest.TestCase):
    def test_same_component_and_claim_do_not_mix_descriptions_between_versions(self):
        db = Store()
        for version, noun in (("1", "copper"), ("2", "iron")):
            doc = component("alloy", version=version, properties=f':alloy n:description "{noun}" .')
            ws.publish(db, ws.jsonld(doc), "knowledge")
        (match,) = discover(db, query="copper")["candidates"]
        self.assertEqual(match["version"], ["1"])
        self.assertEqual(match["description"], ["copper"])

    def test_exact_ports_types_standalone_implementation_and_scope(self):
        db = Store()
        writer, adapter, bridge = (BASE + name for name in ("writer", "adapter", "bridge"))
        ws.publish(db, ws.jsonld(document(writer, """
            :source a n:Component ; n:version "1" ; n:scope :bench ; n:claim :claim ;
                n:inputPort [n:portName "sample" ; n:concept :Sample] ;
                n:outputPort [n:portName "reading" ; n:concept :Reading] .
            :claim n:scope :bench ; n:statement "Reading" ; n:verificationMethod "Compare" .
        """)), "knowledge")
        ws.publish(db, ws.jsonld(document(adapter, """
            :impl n:implements :source ; n:componentGraph :writer ; n:version "1" ; n:entry :end .
        """)), "knowledge")
        ws.publish(db, ws.jsonld(document(bridge, """
            :Reading rdfs:subClassOf :Value . :Value owl:equivalentClass :Number .
            :item a :Sample .
        """)), "knowledge")
        index = catalog.Index(db)
        self.assertEqual(index.producers(BASE + "Reading", exact=True), {writer})
        self.assertEqual(index.producers(BASE + "Number", exact=True), set())
        self.assertEqual(index.producers(BASE + "Number"), {writer})
        self.assertEqual(index.consumers(BASE + "item"), {writer})
        self.assertEqual(index.type_graphs([BASE + "Number"]), {bridge})
        self.assertEqual(index.components(BASE + "source"), {writer})
        self.assertEqual(index.implementations(BASE + "source", writer), {adapter})
        self.assertEqual(index.implementations(BASE + "source", bridge), set())
        self.assertEqual(index.dependents(writer), {adapter})
        self.assertEqual(catalog.Index(db, graphs=[]).producers(BASE + "Reading"), set())
        self.assertEqual(catalog.Index(db, inactive={bridge}).producers(BASE + "Number"), set())

    def test_relation_filter_precedes_limit_and_text_uses_domain_terms(self):
        db = Store()
        ws.publish(db, ws.jsonld(component("aaa")), "knowledge")
        assertion = {"relation": BASE + "finite", "scope": BASE + "lab",
                     "arguments": {"x": "point"}, "output": "decision"}
        for name in ("second", "first"):
            spec = {
                "component": BASE + name, "version": "2", "scope": "Microfluidic chamber",
                "promise": "Check the point", "verification": "Recalculate",
                "inputs": [{"name": "point", "concept": BASE + "Sample"}],
                "outputs": [{"name": "decision", "concept": BASE + "Report"}],
                "assertions": [assertion],
            }
            ws.publish(db, ws.jsonld(authoring.draft(db, spec=spec)["document"]), "knowledge")
        ws.publish(db, ws.jsonld(document(BASE + "schema", """
            :vocabulary a owl:Ontology . :Sample skos:altLabel "micro-drop" .
        """)), "ontology")
        relation = BASE + "finite"
        expected = {BASE + name + ":2" for name in ("first", "second")}
        self.assertEqual(catalog.Index(db).relations(relation), expected)
        self.assertEqual(catalog.Index(db).text("fluidic"), expected)
        for query in ("fluidic", "-drop", "Recalculate", "finite", "point"):
            result = discover(db, query=query, relation=relation, limit=1)
            self.assertTrue(result["truncated"])
            (card,) = result["candidates"]
            self.assertEqual(card["component"], BASE + "first")
            self.assertEqual(card["assertions"], [assertion])
            self.assertIn("Microfluidic chamber", card["description"])
        self.assertEqual(discover(db, query="-drop", ontology_graphs=[])["candidates"], [])
        self.assertEqual(discover(db, relation=BASE + "absent")["candidates"], [])
        self.assertEqual(len(discover(db, query="first:2")["candidates"]), 1)
        with self.assertRaises(ValueError):
            discover(db, limit=0)
