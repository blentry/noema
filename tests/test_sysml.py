"""Offline import of the flat element and reference records in KerML §10.4."""

import json
import unittest
from uuid import UUID

from pyoxigraph import Dataset, Literal, NamedNode, Quad, Store

from kernal import rdf
from kernal.sysml import SYSML, import_model


MODEL = "urn:test:sysml:model"
GRAPH = NamedNode(MODEL)


def identifier(i):
    return str(UUID(int=i))


def element(i):
    return NamedNode(UUID(int=i).urn)


def ref(i):
    return {"@id": identifier(i)}


def record(i, kind, **fields):
    return {"@id": identifier(i), "@type": kind, **fields}


def term(name):
    return NamedNode(SYSML + name)


class SysmlInterchangeTests(unittest.TestCase):
    def test_model_definition_and_usage_are_queryable_without_physical_instances(self):
        document = [
            record(
                2,
                "PartUsage",
                declaredName="drive",
                partDefinition=[ref(1)],
                ownedTyping=[ref(3)],
                isIndividual=True,
            ),
            record(3, "FeatureTyping", typedFeature=ref(2), type=ref(1)),
            record(1, "PartDefinition", declaredName="Drive", isIndividual=True),
        ]
        dataset, report = import_model(document, MODEL)
        self.assertIsInstance(dataset, Dataset)
        self.assertEqual(
            report,
            {
                "model_iri": MODEL,
                "element_count": 3,
                "unmapped_elements": [],
                "unmapped_properties": [],
                "unresolved_references": [],
            },
        )
        self.assertEqual({q.graph_name for q in dataset}, {GRAPH})
        self.assertIn(Quad(element(1), rdf.RDF_TYPE, term("Definition"), GRAPH), dataset)
        self.assertIn(Quad(element(2), rdf.RDF_TYPE, term("Usage"), GRAPH), dataset)
        self.assertIn(Quad(element(2), term("partDefinition"), element(1), GRAPH), dataset)
        self.assertIn(Quad(element(1), rdf.RDFS_LABEL, Literal("Drive"), GRAPH), dataset)
        self.assertIn(Quad(element(2), term("isIndividual"), Literal(True), GRAPH), dataset)
        self.assertNotIn(Quad(element(2), rdf.RDF_TYPE, element(1), GRAPH), dataset)
        self.assertFalse(any(q.object.value.startswith(rdf.BFO) for q in dataset))
        store = Store()
        store.extend(dataset)
        self.assertTrue(
            store.query(f"""
            PREFIX s: <{SYSML}>
            ASK {{ GRAPH <{MODEL}> {{
                ?use a s:PartUsage ; s:ownedTyping ?relation .
                ?relation a s:FeatureTyping ; s:typedFeature ?use ; s:type ?definition .
                ?definition a s:PartDefinition .
            }} }}
        """)
        )

    def test_complete_kerml_package_record_includes_inherited_and_null_fields(self):
        package = record(
            1,
            "Package",
            elementId=identifier(1),
            aliasIds=[],
            declaredName="Plant",
            declaredShortName=None,
            documentation=[],
            isImpliedIncluded=False,
            isLibraryElement=False,
            name="Plant",
            ownedAnnotation=[],
            ownedElement=[],
            ownedRelationship=[],
            owner=None,
            owningMembership=None,
            owningNamespace=None,
            owningRelationship=None,
            qualifiedName="Plant",
            shortName=None,
            textualRepresentation=[],
            importedMembership=[],
            member=[],
            membership=[],
            ownedImport=[],
            ownedMember=[],
            ownedMembership=[],
            filterCondition=[],
        )
        dataset, report = import_model([package], MODEL)
        self.assertIn(Quad(element(1), rdf.RDF_TYPE, term("Namespace"), GRAPH), dataset)
        self.assertIn(Quad(element(1), term("isLibraryElement"), Literal(False), GRAPH), dataset)
        self.assertIn(Quad(element(1), term("elementId"), Literal(identifier(1)), GRAPH), dataset)
        self.assertEqual(report["unmapped_properties"], [])
        self.assertFalse(any(q.predicate == term("owner") for q in dataset))

    def test_membership_order_and_duplicates_survive_rdf_set_semantics(self):
        document = [
            record(1, "Package", ownedMembership=[ref(3), ref(2), ref(3)]),
            record(2, "OwningMembership", ownedMemberElement=ref(4)),
            record(3, "OwningMembership", ownedMemberElement=ref(5)),
            record(4, "Class"),
            record(5, "Class"),
        ]
        dataset, report = import_model(document, MODEL)
        reordered, other_report = import_model(list(reversed(document)), MODEL)
        self.assertEqual(set(dataset), set(reordered))
        self.assertEqual(report, other_report)
        ordered_property = NamedNode(rdf.NOEMA + "orderedProperty")
        (sequence,) = [q.subject for q in dataset if q.predicate == ordered_property]
        self.assertIn(
            Quad(element(1), NamedNode(rdf.NOEMA + "propertySequence"), sequence, GRAPH), dataset
        )
        self.assertIn(Quad(sequence, ordered_property, term("ownedMembership"), GRAPH), dataset)
        for i, target in enumerate([3, 2, 3], 1):
            self.assertIn(
                Quad(element(1), term("ownedMembership"), element(target), GRAPH), dataset
            )
            self.assertIn(
                Quad(sequence, NamedNode(f"{rdf.RDF}_{i}"), element(target), GRAPH), dataset
            )

    def test_unknown_types_properties_and_external_references_are_explicit(self):
        extra = {"vendor": ["a", None, 7]}
        document = [
            record(1, "VendorDefinition", declaredName="Extension", data=extra),
            record(2, "Feature", type=[ref(1), ref(7), ref(7)], partDefinition=[]),
        ]
        dataset, report = import_model(document, MODEL)
        self.assertEqual(report, json.loads(json.dumps(report)))
        self.assertEqual(
            report["unmapped_elements"], [{"id": identifier(1), "type": "VendorDefinition"}]
        )
        self.assertEqual(
            report["unmapped_properties"],
            [
                {
                    "id": identifier(1),
                    "type": "VendorDefinition",
                    "property": "data",
                    "value": extra,
                },
                {"id": identifier(2), "type": "Feature", "property": "partDefinition", "value": []},
            ],
        )
        self.assertEqual(
            report["unresolved_references"],
            [
                {"id": identifier(2), "property": "type", "target": identifier(7)},
            ],
        )
        self.assertIn(Quad(element(2), term("type"), element(7), GRAPH), dataset)
        self.assertIn(Quad(element(1), rdf.RDFS_LABEL, Literal("Extension"), GRAPH), dataset)
        self.assertNotIn(Quad(element(1), rdf.RDF_TYPE, term("Definition"), GRAPH), dataset)
        self.assertFalse(any(q.subject == element(7) for q in dataset))
        other, _ = import_model([record(7, "Class")], "urn:test:other-model")
        self.assertIn(
            Quad(element(7), rdf.RDF_TYPE, term("Class"), NamedNode("urn:test:other-model")), other
        )

    def test_metaclass_controls_cardinality_and_literal_or_reference_value(self):
        document = [
            record(1, "LiteralString", value=identifier(4)),
            record(2, "LiteralInteger", value=0),
            record(3, "LiteralBoolean", value=False),
            record(4, "LiteralRational", value=0.25),
            record(5, "FeatureValue", value=ref(2)),
            record(6, "PortUsage", direction="inout"),
            record(7, "DecisionNode"),
        ]
        dataset, report = import_model(document, MODEL)
        self.assertEqual(report["unmapped_properties"], [])
        for i, obj in enumerate(
            [Literal(identifier(4)), Literal(0), Literal(False), Literal(0.25), element(2)], 1
        ):
            self.assertIn(Quad(element(i), term("value"), obj, GRAPH), dataset)
        self.assertIn(Quad(element(6), term("direction"), term("inout"), GRAPH), dataset)
        self.assertIn(Quad(element(7), rdf.RDF_TYPE, term("Usage"), GRAPH), dataset)

    def test_rejects_malformed_documents_and_ambiguous_identities(self):
        for document, message in [
            ({"elements": []}, "array"),
            ([None], "object"),
            ([{"@type": "Package"}], "@id"),
            ([ref(1)], "@type"),
            ([{"@type": [], **ref(1)}], "@type"),
            ([{"@type": "PartUsage", "@id": "not-a-uuid"}], "UUID"),
            ([record(1, "Package", elementId=identifier(2))], "elementId"),
            ([record(1, "Feature"), record(1, "Class")], "duplicate"),
        ]:
            with self.subTest(document=document), self.assertRaisesRegex(ValueError, message):
                import_model(document, MODEL)
        with self.assertRaises(ValueError):
            import_model([], "relative")

    def test_rejects_malformed_mapped_values_with_field_location(self):
        for kind, key, value in [
            ("PartUsage", "definition", ref(1)),
            ("FeatureTyping", "type", [ref(1)]),
            ("FeatureTyping", "type", None),
            ("FeatureTyping", "type", identifier(1)),
            ("Feature", "type", [{**ref(1), "@type": "Class"}]),
            ("Feature", "type", [{"@id": "wrong"}]),
            ("Dependency", "client", []),
            ("MultiplicityRange", "bound", [ref(1), ref(2), ref(3)]),
            ("FlowUsage", "flowEnd", [ref(1), ref(2), ref(3)]),
            ("Feature", "direction", "sideways"),
            ("LiteralInteger", "value", True),
            ("LiteralRational", "value", float("inf")),
            ("Package", "isLibraryElement", "false"),
        ]:
            with (
                self.subTest(kind=kind, key=key, value=value),
                self.assertRaisesRegex(ValueError, key),
            ):
                import_model([record(1, kind, **{key: value})], MODEL)


if __name__ == "__main__":
    unittest.main()
