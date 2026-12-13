"""Dataset publication, named-graph identity and content-addressed files."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pyoxigraph import Dataset, NamedNode, Quad, Literal, Store

from noema import ontology
from noema.graph_workspace import (
    DIGEST,
    REGISTRY,
    canonical_bytes,
    export_graph,
    fingerprint,
    jsonld,
    publish,
    published,
    read_blob,
    write_blob,
)


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        ontology.load(self.store)
        self.document = {
            "@context": {"@vocab": "https://w3id.org/noema/"},
            "@id": "urn:test:goals:1",
            "@graph": [
                {
                    "@id": "urn:test:design",
                    "@type": "Goal",
                    "requires": {"@id": "urn:test:report"},
                    "scope": {"@id": "urn:test:rig"},
                }
            ],
        }

    def test_rdfc_hashes_the_graph_name_and_not_blank_labels_or_triple_order(self):
        ctx = {"rel": {"@id": "urn:test:rel", "@type": "@id"}}

        def graph(blank, name):
            return jsonld(
                {
                    "@context": ctx,
                    "@id": name,
                    "@graph": [
                        {"@id": "urn:test:s", "rel": blank},
                        {"@id": blank, "rel": "urn:test:o"},
                    ],
                }
            )

        a = graph("_:example", "urn:test:g")
        b = graph("_:renamed", "urn:test:g")
        expected = (
            b"<urn:test:s> <urn:test:rel> _:c14n0 <urn:test:g> .\n"
            b"_:c14n0 <urn:test:rel> <urn:test:o> <urn:test:g> .\n"
        )
        self.assertEqual(canonical_bytes(a), expected)
        self.assertEqual(fingerprint(b), "sha256:" + sha256(expected).hexdigest())
        self.assertNotEqual(fingerprint(b), fingerprint(graph("_:example", "urn:test:other")))

    def test_publication_and_registry_survive_restart_and_replay(self):
        with TemporaryDirectory() as folder:

            def write():
                store = Store(folder)
                ontology.load(store)
                return publish(store, jsonld(self.document), "goal")

            first = write()
            self.assertEqual(first, write())
            store = Store(folder)
            self.assertEqual(published(store, "goal"), [first["graph"]])
            rdf = jsonld(export_graph(store, first["graph"]))
            self.assertEqual(fingerprint(rdf), first["digest"])
            self.assertIn(
                Quad(NamedNode(first["graph"]), DIGEST, Literal(first["digest"]), REGISTRY), store
            )
            self.document["@graph"][0]["requires"] = {"@id": "urn:other:result"}
            with self.assertRaisesRegex(ValueError, "already used"):
                publish(store, jsonld(self.document), "goal")

    def test_shacl_precedes_registry_writes(self):
        self.document["@graph"][0].pop("requires")
        with self.assertRaisesRegex(ValueError, "SHACL"):
            publish(self.store, jsonld(self.document), "goal")
        self.assertEqual(published(self.store, "goal"), [])
        with self.assertRaises(ValueError):
            publish(self.store, Dataset(), "knowledge")

    def test_internal_binding_requires_both_coverage_mappings_and_port_iris(self):
        def ref(name):
            return {"@id": "urn:test:" + name}

        members = [{**ref(name), "component": ref(name + "-part"),
                    "componentGraph": ref(name + "-revision"), "claim": ref(name + "-claim")}
                   for name in ("first", "second")]
        edge = {"fromCoverage": ref("first"), "toCoverage": ref("second"),
                "sourcePort": ref("reading"), "targetPort": ref("sample")}
        impl = {**ref("solver"), "coverage": members, "internalBinding": edge}
        self.document["@graph"] = [impl]
        publish(self.store, jsonld(self.document), "knowledge")
        for field in edge:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "SHACL"):
                self.document["@id"] = "urn:test:malformed:" + field
                impl["internalBinding"] = {k: v for k, v in edge.items() if k != field}
                publish(self.store, jsonld(self.document), "knowledge")

    def test_digest_identifies_the_exported_numeric_literal(self):
        graph = "urn:fixture:literal"
        quads = jsonld(
            {
                "@id": graph,
                "@graph": [
                    {
                        "@id": "urn:fixture:item",
                        "urn:fixture:value": {
                            "@type": "http://www.w3.org/2001/XMLSchema#integer",
                            "@value": "001",
                        },
                    }
                ],
            }
        )
        first = publish(self.store, quads, "knowledge")
        exported = jsonld(export_graph(self.store, graph))
        self.assertEqual(fingerprint(exported), first["digest"])
        self.assertEqual(publish(self.store, exported, "knowledge"), first)

    def test_blob_round_trip_detects_corruption(self):
        with TemporaryDirectory() as workspace:
            ref = write_blob(workspace, b"\x00\xff")
            self.assertEqual(read_blob(workspace, ref), b"\x00\xff")
            (Path(workspace) / "objects" / ref[7:]).write_bytes(b"x")
            with self.assertRaisesRegex(ValueError, "checksum"):
                read_blob(workspace, ref)

    def test_contradictory_goal_is_blocked_before_route_search(self):
        from noema.api import _handle
        from noema.rdf import BFO

        thing = {"@id": "urn:test:thing", "@type": [BFO + "0000015", BFO + "0000019"]}
        self.document["@graph"].append(thing)
        proposal = publish(self.store, jsonld(self.document), "goal")
        response = _handle(self.store, None, None, "propose", {"goal": proposal["graph"]})
        self.assertEqual(response["status"], "inconsistent")
        self.assertIn(proposal["graph"], response["semantic_check"]["source_graphs"])
        self.assertNotIn("plan_graph", response)

    def test_pinned_domain_shapes_participate_in_publication(self):
        from pyoxigraph import RdfFormat, parse

        schemas = "urn:lab:shapes:v1"
        doc = jsonld(
            {
                "@id": schemas,
                "@graph": [{"@id": schemas, "@type": "http://www.w3.org/2002/07/owl#Ontology"}],
            }
        )
        shapes = parse(
            input="@prefix sh: <http://www.w3.org/ns/shacl#> . <urn:lab:shape> a sh:NodeShape ; sh:targetClass <urn:lab:Reading> ; sh:property [sh:path <urn:lab:unit> ; sh:minCount 1] .",
            format=RdfFormat.TURTLE,
        )
        for q in shapes:
            doc.add(Quad(q.subject, q.predicate, q.object, NamedNode(schemas)))
        publish(self.store, doc, "ontology")
        report = {
            "@id": "urn:lab:report:v1",
            "@graph": [
                {
                    "@id": "urn:lab:report:v1",
                    "https://w3id.org/noema/shapesGraph": {"@id": schemas},
                },
                {"@id": "urn:lab:reading:1", "@type": "urn:lab:Reading"},
            ],
        }
        with self.assertRaisesRegex(ValueError, "urn:lab:unit"):
            publish(self.store, jsonld(report), "knowledge")
        report["@graph"][1]["urn:lab:unit"] = {"@id": "http://qudt.org/vocab/unit/K"}
        self.assertEqual(publish(self.store, jsonld(report), "knowledge")["graph"], report["@id"])
