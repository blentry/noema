"""OWL classification reads and writes only native RDF."""

from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from kernal import ontology
from kernal.graph_workspace import KIND, REGISTRY
from kernal.rdf import NOEMA
from kernal.reasoning import classify


class ReasoningTests(unittest.TestCase):
    def test_scope_selects_base_closure_and_only_explicit_domain_modules(self):
        store = Store()
        ontology.load(store)
        modules = {module["id"]: module for module in ontology.modules()}
        extension = NamedNode("urn:test:scope-extension")
        store.load(
            input=f"""
                @prefix owl: <http://www.w3.org/2002/07/owl#> .
                <urn:test:domain> a owl:Ontology ; owl:imports <{modules['iof-core']['version_iri']}> .
            """,
            format=RdfFormat.TURTLE,
            to_graph=extension,
        )

        base = set(ontology.scope(store, []))
        self.assertEqual(
            base,
            {modules[name]["graph"] for name in ("bfo", "iao", "prov-o", "noema-core")},
        )
        selected = set(ontology.scope(store, [extension]))
        self.assertTrue(
            {
                extension.value,
                modules["iof-core"]["graph"],
                modules["iof-annotation-vocabulary"]["graph"],
                modules["bfo"]["graph"],
            }
            <= selected
        )
        self.assertNotIn(modules["noema-shapes"]["graph"], selected)
        self.assertNotIn(modules["qudt-selected"]["graph"], selected)
        self.assertNotIn(modules["ucum"]["graph"], selected)

    def test_import_index_uses_source_graphs_and_reports_ambiguous_owners(self):
        store = Store()
        first = NamedNode("urn:test:ontology-first")
        second = NamedNode("urn:test:ontology-second")
        derived = NamedNode("urn:noema:graph:premises:copied")
        header = NamedNode("urn:test:ontology")
        store.load(
            input=f"<urn:test:ontology> a <{ontology.OWL_ONTOLOGY.value}> .",
            format=RdfFormat.TURTLE,
            to_graph=first,
        )
        store.load(
            input=f"<urn:test:ontology> a <{ontology.OWL_ONTOLOGY.value}> .",
            format=RdfFormat.TURTLE,
            to_graph=second,
        )
        store.add(
            Quad(header, NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
                 ontology.OWL_ONTOLOGY, derived)
        )
        for graph in (first, second):
            store.add(Quad(graph, KIND, Literal("ontology"), REGISTRY))

        index = ontology.ImportIndex(store)
        self.assertEqual(index.resolve(header), (first.value, second.value))
        self.assertEqual(index.resolve(derived), ())
        self.assertEqual(
            set(ontology.scope(store, [first])),
            {
                first.value,
                second.value,
                "urn:noema:ontology:bfo:2020",
                "urn:noema:ontology:iao:2022-11-07",
                "urn:noema:ontology:prov-o:2013-04-30",
                "urn:noema:ontology:noema-core:2.0.0",
            },
        )

    def test_scope_keeps_missing_import_visible_to_classification(self):
        store = Store()
        ontology.load(store)
        extension = NamedNode("urn:test:missing-import")
        target = NamedNode("urn:test:not-installed")
        store.add(Quad(extension, NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
                       ontology.OWL_ONTOLOGY, extension))
        store.add(Quad(extension, ontology.OWL_IMPORTS, target, extension))
        selected = ontology.scope(store, [extension])
        result = classify(store, selected)
        self.assertEqual((result["status"], result["reason"]), ("unknown", "unresolved_import"))
        self.assertIn(target.value, result["detail"])

    def test_empty_scope_is_independent_of_loaded_graphs(self):
        store = Store()
        baseline = classify(store, [])
        self.assertEqual(
            (baseline["status"], baseline["source_graphs"], baseline["inferred_count"]),
            ("consistent", [], 0),
        )
        ontology.load(store)
        self.assertEqual(classify(store, []), baseline)

    def test_rdf_json_is_supported_as_annotation_but_unknown_as_a_data_property(self):
        for kind, expected in [
            ("AnnotationProperty", "consistent"),
            ("DatatypeProperty", "unknown"),
        ]:
            with self.subTest(kind=kind):
                store = Store()
                graph = NamedNode("urn:test:json")
                store.load(
                    input=f"""
                    @prefix owl: <http://www.w3.org/2002/07/owl#> .
                    @prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
                    <urn:test:payload> a owl:{kind} .
                    <urn:test:item> a owl:NamedIndividual ; <urn:test:payload> '{{"x":1}}'^^rdf:JSON .
                """,
                    format=RdfFormat.TURTLE,
                    to_graph=graph,
                )
                result = classify(store, [graph])
                self.assertEqual(result["status"], expected)
                if expected == "unknown":
                    self.assertIn("UnsupportedDatatype", result["detail"])

    def test_bfo_disjointness_requires_explicit_module_and_persists_evidence(self):
        with TemporaryDirectory() as directory:
            store = Store(directory)
            ontology.load(store)
            bfo = NamedNode("urn:noema:ontology:bfo:2020")
            data = NamedNode("urn:test:observations")
            entity = NamedNode("urn:test:one-thing")
            rdf_type = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
            process = NamedNode("http://purl.obolibrary.org/obo/BFO_0000015")
            continuant = NamedNode("http://purl.obolibrary.org/obo/BFO_0000002")
            store.extend(Quad(entity, rdf_type, cls, data) for cls in [process, continuant])

            self.assertEqual(classify(store, [data])["status"], "consistent")
            result = classify(store, [data, bfo])
            self.assertEqual(result["status"], "inconsistent")
            root = NamedNode(result["result_ref"])
            self.assertIn(Quad(root, NamedNode(NOEMA + "usesGraph"), bfo, root), store)
            self.assertIn(
                Quad(
                    root,
                    NamedNode(NOEMA + "reasoningStatus"),
                    NamedNode(NOEMA + "inconsistent"),
                    root,
                ),
                store,
            )
            evidence = NamedNode(result["evidence_graph"])
            self.assertIn(Quad(entity, rdf_type, process, evidence), store)
            self.assertGreater(len(list(store.quads_for_pattern(None, None, None, evidence))), 2)
            del store
            store = Store(directory)
            with patch("kernal.reasoning._run_hermit", side_effect=AssertionError("cache miss")):
                self.assertEqual(classify(store, [bfo.value, data.value, data.value]), result)

    def test_inference_and_cache_follow_content(self):
        store = Store()
        graph = NamedNode("urn:test:input")
        store.load(
            input="""
            @prefix t: <urn:test:> .
            @prefix owl: <http://www.w3.org/2002/07/owl#> .
            @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
            t:Part a owl:Class . t:Machine a owl:Class .
            t:partOf a owl:ObjectProperty ; rdfs:domain t:Part .
            t:p a owl:NamedIndividual ; t:partOf t:m . t:m a t:Machine .
        """,
            format=RdfFormat.TURTLE,
            to_graph=graph,
        )
        first = classify(store, [graph])
        self.assertEqual(first["status"], "consistent")
        self.assertIn(
            Quad(
                NamedNode("urn:test:p"),
                NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
                NamedNode("urn:test:Part"),
                NamedNode(first["reasoning_graph"]),
            ),
            store,
        )
        store.add(Quad(graph, NamedNode("urn:test:revision"), Literal(2), graph))
        second = classify(store, [graph])
        self.assertNotEqual(first["result_ref"], second["result_ref"])
        self.assertNotEqual(first["evidence_graph"], second["evidence_graph"])

    def test_unknown_is_recorded_and_can_be_retried(self):
        store = Store()
        unknown = classify(store, timeout_seconds=0.001)
        self.assertEqual(unknown["status"], "unknown")
        root = NamedNode(unknown["result_ref"])
        self.assertIn(Quad(root, NamedNode(NOEMA + "reason"), Literal("timeout"), root), store)
        self.assertEqual(classify(store)["status"], "consistent")

    def test_workspace_call_includes_installed_modules(self):
        store = Store()
        ontology.load(store)
        graph = NamedNode("urn:test:bad")
        store.load(
            input="""
            <urn:test:item> a <http://purl.obolibrary.org/obo/BFO_0000015>,
                              <http://purl.obolibrary.org/obo/BFO_0000002> .
        """,
            format=RdfFormat.TURTLE,
            to_graph=graph,
        )
        result = classify(SimpleNamespace(dataset=store), [graph])
        self.assertEqual(result["status"], "inconsistent", result)

    def test_ucum_base_unit_and_same_spelled_prefix_have_distinct_identifiers(self):
        store = Store()
        ontology.load(store)
        graph = NamedNode("urn:noema:ontology:ucum:2.2")
        label = NamedNode("http://www.w3.org/2000/01/rdf-schema#label")
        meter = NamedNode("http://unitsofmeasure.org/ucum#m")
        prefix = NamedNode(NOEMA + "ucum/prefix/m")
        self.assertIn(Quad(meter, label, Literal("meter"), graph), store)
        self.assertIn(Quad(prefix, label, Literal("milli"), graph), store)
        self.assertNotIn(Quad(meter, label, Literal("milli"), graph), store)

    def test_pinned_release_versions_and_full_offline_classification(self):
        store = Store()
        ontology.load(store)
        modules = {m["id"]: m for m in ontology.modules()}
        iao = modules["iao"]
        self.assertEqual(iao["version"], "2022-11-07")
        self.assertIn(
            Quad(
                NamedNode(iao["ontology_iri"]),
                ontology.OWL_VERSION_IRI,
                NamedNode(iao["version_iri"]),
                NamedNode(iao["graph"]),
            ),
            store,
        )
        iof = modules["iof-core"]
        bfo = modules["bfo"]
        av = modules["iof-annotation-vocabulary"]
        self.assertEqual(
            set(ontology.import_closure(iof["graph"])), {m["graph"] for m in (iof, bfo, av)}
        )
        with patch("kernal.reasoning._run_hermit", side_effect=AssertionError("unresolved input")):
            missing = classify(store, [iof["graph"], bfo["graph"]])
        self.assertEqual(missing["reason"], "unresolved_import")
        self.assertIn(av["version_iri"], missing["detail"])
        graphs = [m["graph"] for m in modules.values() if m["id"] != "noema-shapes"]
        result = classify(store, graphs, timeout_seconds=120)
        self.assertEqual(result["status"], "consistent", result)
        self.assertGreater(result["inferred_count"], 0)
        for dependency in (bfo, av):
            self.assertIn(
                Quad(
                    NamedNode(iof["ontology_iri"]),
                    ontology.OWL_IMPORTS,
                    NamedNode(dependency["version_iri"]),
                    NamedNode(result["evidence_graph"]),
                ),
                store,
            )

    def test_nested_import_and_version_must_resolve_before_cache_or_java(self):
        store = Store()
        root = NamedNode("urn:test:root")
        imported = NamedNode("urn:test:imported")
        store.load(
            input="""
            @prefix owl: <http://www.w3.org/2002/07/owl#> .
            <urn:doc:root> a owl:Ontology ; owl:imports <urn:ver:one> .
        """,
            format=RdfFormat.TURTLE,
            to_graph=root,
        )
        store.load(
            input="""
            @prefix owl: <http://www.w3.org/2002/07/owl#> .
            <urn:doc:one> a owl:Ontology ; owl:versionIRI <urn:ver:one> ;
                owl:imports <urn:doc:root> .
        """,
            format=RdfFormat.TURTLE,
            to_graph=imported,
        )
        self.assertEqual(classify(store, [root, imported])["status"], "consistent")
        target = NamedNode("https://example.invalid/not-installed.owl")
        store.add(Quad(NamedNode("urn:doc:one"), ontology.OWL_IMPORTS, target, imported))
        with patch("kernal.reasoning._run_hermit", side_effect=AssertionError("unexpected Java")):
            result = classify(store, [root, imported])
        self.assertEqual(result["reason"], "unresolved_import")
        self.assertIn(target.value, result["detail"])
        self.assertIn(
            Quad(
                NamedNode("urn:doc:one"),
                ontology.OWL_IMPORTS,
                target,
                NamedNode(result["evidence_graph"]),
            ),
            store,
        )

    def test_partial_workspace_module_cannot_claim_pinned_identity(self):
        store = Store()
        ontology.load(store)
        bfo = NamedNode("urn:noema:ontology:bfo:2020")
        store.remove(next(store.quads_for_pattern(None, None, None, bfo)))
        with self.assertRaisesRegex(RuntimeError, "differs from pinned ontology"):
            classify(store, [bfo])
        with self.assertRaisesRegex(RuntimeError, "differs from pinned ontology"):
            ontology.load(store)

    def test_missing_input_graph_is_an_error(self):
        missing = classify(Store(), ["urn:test:absent"])
        self.assertEqual(
            (missing["status"], missing["reason"], missing["detail"]),
            ("unknown", "missing_graph", "urn:test:absent"),
        )


if __name__ == "__main__":
    unittest.main()
