"""Native vocabulary publication, term identity and graph-scoped discovery evidence."""

from tests.vocabulary_fixtures import BASE, ProtocolCase, component, document


class VocabularyTests(ProtocolCase):
    def test_same_label_does_not_merge_concepts_and_subclass_proof_names_ontology(self):
        ontology = BASE + "terms"
        self.publish(
            document(
                ontology,
                """
            :terms a owl:Ontology . :Narrow a owl:Class ; skos:altLabel '读数'@zh ;
                skos:prefLabel 'Reading'@en ; rdfs:subClassOf :Report .
            :Other a owl:Class ; skos:prefLabel 'Reading'@en ; skos:related :Report .
        """,
            ),
            "ontology",
        )
        self.publish(component("sensor", provides=":Narrow"))
        self.publish(component("other", provides=":Other"))
        cards = self.result("discover", query="reading", ontology_graphs=[ontology])["candidates"]
        ids = {c["component"] for c in cards}
        self.assertLessEqual({BASE + "sensor", BASE + "other"}, ids)
        alias = self.result(
            "discover", output=BASE + "Report", query="读数", ontology_graphs=[ontology]
        )["candidates"]
        (card,) = alias
        self.assertEqual(card["component"], BASE + "sensor")
        (proof,) = card["witnesses"]
        self.assertEqual(
            (proof["provided"], proof["requested"]), (BASE + "Narrow", BASE + "Report")
        )
        self.assertEqual(
            proof["path"],
            [
                [
                    BASE + "Narrow",
                    "http://www.w3.org/2000/01/rdf-schema#subClassOf",
                    BASE + "Report",
                    ontology,
                ]
            ],
        )
        self.assertTrue(
            self.ask(ontology, ":Narrow skos:altLabel '读数'@zh ; skos:prefLabel 'Reading'@en .")
        )
        (candidate,) = self.result("propose", goal=self.goal(), ontology_graphs=[ontology])[
            "candidates"
        ]
        self.assertIn(ontology, candidate["graphs"])
        self.assertEqual(candidate["steps"][0]["component"], card["component"])

    def test_classification_uses_only_requested_graphs_and_retains_native_evidence(self):
        graph = BASE + "inconsistent"
        self.publish(
            document(
                graph,
                """:ontology a owl:Ontology . :A a owl:Class ;
            owl:disjointWith :B . :B a owl:Class . :thing a :A, :B .""",
            ),
            "ontology",
        )
        self.assertEqual(self.result("classify", graphs=[])["status"], "consistent")
        result = self.result("classify", graphs=[graph])
        self.assertEqual(result["status"], "inconsistent")
        self.assertTrue(
            self.ask(
                result["result_ref"],
                f"?r n:reasoningStatus n:inconsistent ; n:usesGraph <{graph}> .",
            )
        )
        self.assertTrue(self.ask(result["evidence_graph"], ":thing a :A, :B ."))
        self.assertEqual(
            self.result("classify", graphs=[graph])["result_ref"], result["result_ref"]
        )

    def test_pinned_unit_codes_offsets_and_alignment_basis_are_exported(self):
        units = "urn:noema:ontology:ucum:2.2"
        self.assertTrue(
            self.ask(
                units,
                """
            <http://unitsofmeasure.org/ucum#Cel> n:ucumCode 'Cel' .
            <http://unitsofmeasure.org/ucum#K> n:ucumCode 'K' .
            FILTER NOT EXISTS { <http://unitsofmeasure.org/ucum#Cel> n:ucumCode 'cel' }
        """,
            )
        )
        self.assertTrue(
            self.ask(
                "urn:noema:ontology:qudt:3.5.4",
                """
            <http://qudt.org/vocab/unit/DEG_C> <http://qudt.org/schema/qudt/conversionOffset> 273.15 .
            <http://qudt.org/vocab/quantitykind/Torque> <http://qudt.org/schema/qudt/hasDimensionVector> ?dim .
            <http://qudt.org/vocab/quantitykind/Energy> <http://qudt.org/schema/qudt/hasDimensionVector> ?dim .
        """,
            )
        )
        graph = BASE + "alignment"
        self.publish(
            document(
                graph,
                """
                :terms a owl:Ontology .
                :Report a owl:Class ; rdfs:subClassOf <http://purl.obolibrary.org/obo/IAO_0000030> ;
                    n:alignment :mapping .
                :mapping a n:OntologyAlignment ;
                    n:alignmentTarget <http://purl.obolibrary.org/obo/IAO_0000030> ;
                    n:alignmentRelation 'subclass_of' ;
                    n:alignmentBasis 'A report is information about the recorded result.' .
                """,
            ),
            "ontology",
        )
        self.assertTrue(
            self.ask(
                graph,
                """
                :Report rdfs:subClassOf ?type ; n:alignment [
                    n:alignmentTarget ?type ; n:alignmentRelation 'subclass_of' ;
                    n:alignmentBasis ?basis ] .
                FILTER (?type = <http://purl.obolibrary.org/obo/IAO_0000030> && STRLEN(?basis) > 0)
                """,
            )
        )

    def test_discovered_owl_equivalent_output_is_reusable_in_a_plan(self):
        ontology = BASE + "equivalence"
        self.publish(
            document(
                ontology,
                """
            :schema a owl:Ontology . :Measurement a owl:Class ; owl:equivalentClass :Reading .
            :Reading a owl:Class .
        """,
            ),
            "ontology",
        )
        self.publish(component("meter", provides=":Measurement"))
        (card,) = self.result("discover", output=BASE + "Reading", ontology_graphs=[ontology])[
            "candidates"
        ]
        self.assertEqual(card["witnesses"][0]["path"][0][-1], ontology)
        result = self.checked(goal=self.goal("n:requires :Reading"), ontology_graphs=[ontology])
        self.assertEqual(result["status"], "ready", result["near_matches"])
        (route,) = result["candidates"]
        self.assertEqual(route["steps"][0]["component"], card["component"])
