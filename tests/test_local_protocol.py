"""Publication, inspection and local files through the same envelope as CLI clients."""

import base64
import json
import subprocess
import sys

from kernal.graph_workspace import REGISTRY
from kernal.ontology import modules
from tests.vocabulary_fixtures import BASE, ProtocolCase, component, document


class LocalProtocolTests(ProtocolCase):
    def test_discovery_can_feed_a_checked_call_without_a_component_publication(self):
        existing = self.publish(self.constant_component("probe", 17))
        goal = self.goal()
        registry_before = set(self.graph(REGISTRY.value))
        (card,) = self.result("discover", output=BASE + "Report")["candidates"]
        call = {key: card[key] for key in ("component", "graph")}
        self.assertEqual(call["graph"], existing["graph"])
        plan = self.result("check-plan", goal=goal, candidate=[call])
        self.assertEqual(plan["status"], "ready")
        execution = self.result("run", plan=plan["plan_graph"], execution=BASE + "reuse-run")
        self.assertEqual(execution["status"], "completed")
        self.assertEqual(execution["data"][BASE + "Report"], 17)
        self.assertEqual(
            {quad for quad in self.graph(REGISTRY.value) if quad.object.value == "knowledge"},
            {quad for quad in registry_before if quad.object.value == "knowledge"},
        )

    def test_new_workspace_has_only_pinned_ontologies_until_explicit_publication(self):
        pinned = sorted(module["graph"] for module in modules())
        self.assertEqual(self.result("inspect")["graphs"], pinned)
        self.assertEqual(self.result("discover")["candidates"], [])
        self.assertFalse((self.workspace / "objects").exists())
        published = self.publish(component("probe"))
        (card,) = self.result("discover")["candidates"]
        self.assertEqual(card["graph"], published["graph"])
        self.assertEqual(
            self.result("inspect")["graphs"], sorted([*pinned, REGISTRY.value, published["graph"]])
        )

    def test_preview_republish_and_collision_are_atomic(self):
        first = component("probe")
        preview = self.publish(first, preview=True)
        self.assertTrue(preview["preview"])
        self.assertNotIn(preview["graph"], self.result("inspect")["graphs"])
        published = self.publish(first)
        self.assertEqual(published["review"], preview["review"])
        exported = self.result("inspect", graph=published["graph"])["document"]
        replay = self.publish(exported)
        self.assertEqual(replay["digest"], published["digest"])
        changed = component("probe", provides=":Another")
        self.assertIn("error", self.request("publish", kind="knowledge", document=changed))
        self.assertTrue(self.ask(published["graph"], ":probe n:provides :Report ."))
        self.assertFalse(self.ask(published["graph"], ":probe n:provides :Another ."))

    def test_rejected_shapes_are_absent_from_inspect_and_discovery(self):
        cases = [
            ("knowledge", ":bad a n:Component ; n:entry :run ; n:provides :Never ."),
            ("goal", ':bad a n:Goal ; n:requires "a label" .'),
            ("ontology", ":bad a owl:Class ."),
        ]
        graph = BASE + "bad"
        for kind, triples in cases:
            with self.subTest(kind=kind):
                reply = self.request("publish", kind=kind, document=document(graph, triples))
                self.assertEqual(reply["error"]["code"], "invalid_request", reply)
                self.assertNotIn(graph, self.result("inspect")["graphs"])
        self.assertEqual(self.result("discover", output=BASE + "Never")["candidates"], [])

    def test_publication_compares_complete_interfaces_before_publication(self):
        original = self.publish(
            component(
                "original",
                provides=":Report, :Audit",
                properties="""
                    :original n:requires :Capture ; n:inputPort :original-in ;
                        n:outputPort :original-out .
                    :original-in a n:Port ; n:portName "capture" ; n:concept :Capture ;
                        n:encoding "application/json" .
                    :original-out a n:Port ; n:portName "reading" ; n:concept :Report ;
                        n:unitCode "K" ; n:role "point" ; n:subjectInstance :probe ;
                        n:field [ n:pointer "/value" ; n:valueType "number" ; n:min 0 ; n:max 100 ] .
                """,
            )
        )
        proposal = component(
            "replacement",
            provides=":Report, :Audit",
            properties="""
                :replacement n:requires :Capture ; n:inputPort :replacement-in ;
                    n:outputPort :replacement-out .
                :replacement-in a n:Port ; n:portName "capture" ; n:concept :Capture ;
                    n:encoding "application/json" .
                :replacement-out a n:Port ; n:portName "reading" ; n:concept :Report ;
                    n:unitCode "K" ; n:role "point" ; n:subjectInstance :probe ;
                    n:field [ n:pointer "/value" ; n:valueType "number" ; n:min 0 ; n:max 100 ] .
            """,
        )
        preview = self.publish(proposal, preview=True)
        (card,) = preview["reuse_candidates"]
        self.assertEqual(card["claim"], [BASE + "original-claim"])
        (comparison,) = card["interface_comparisons"]
        self.assertEqual(comparison["proposal"], BASE + "replacement")
        self.assertEqual(comparison["status"], "coverage")
        self.assertTrue(comparison["inputs"])
        self.assertTrue(comparison["outputs"])
        self.assertEqual(len(comparison["scope"]), 1)
        for direction in ("inputs", "outputs", "scope"):
            self.assertTrue(all(item["status"] == "coverage" for item in comparison[direction]))
        output = next(item for item in comparison["outputs"] if "facets" in item)
        self.assertEqual(output["candidate"]["graph"], original["graph"])
        self.assertEqual(output["proposal"]["graph"], preview["graph"])
        self.assertEqual(
            {w["requested"] for w in card["witnesses"]}, {BASE + "Report", BASE + "Audit"}
        )
        self.assertNotIn(preview["graph"], self.result("inspect")["graphs"])

    def test_publication_marks_facet_conflicts_as_interface_differences(self):
        self.publish(
            component(
                "point-meter",
                properties="""
                    :point-meter n:outputPort [ a n:Port ; n:portName "reading" ;
                        n:concept :Report ; n:unitCode "K" ; n:role "point" ] .
                """,
            )
        )
        proposal = component(
            "difference-meter",
            properties="""
                :difference-meter n:outputPort [ a n:Port ; n:portName "reading" ;
                    n:concept :Report ; n:unitCode "K" ; n:role "difference" ] .
            """,
        )
        (card,) = self.publish(proposal, preview=True)["reuse_candidates"]
        (comparison,) = card["interface_comparisons"]
        self.assertEqual(comparison["status"], "difference")
        (output,) = [item for item in comparison["outputs"] if "facets" in item]
        self.assertEqual(output["concept"]["status"], "coverage")
        self.assertEqual(output["facets"]["status"], "difference")
        self.assertIn("role", output["facets"]["reason"])

    def test_publication_compares_inputs_contravariantly_with_ontology_witness(self):
        ontology_graph = BASE + "input-hierarchy"
        self.publish(
            document(
                ontology_graph,
                """
                    :terms a owl:Ontology .
                    :Child a owl:Class ; rdfs:subClassOf :Parent .
                    :Grandchild a owl:Class ; rdfs:subClassOf :Child .
                """,
            ),
            "ontology",
        )
        self.publish(
            component(
                "parent-input",
                properties="""
                    :parent-input n:requires :Parent, :Grandchild ;
                        n:inputPort [ a n:Port ; n:portName "capture" ; n:concept :Parent ] .
                """,
            )
        )
        proposal = component(
            "child-input",
            properties="""
                :child-input n:requires :Child ;
                    n:inputPort [ a n:Port ; n:portName "capture" ; n:concept :Child ] .
            """,
        )
        (card,) = self.publish(proposal, preview=True)["reuse_candidates"]
        (comparison,) = card["interface_comparisons"]
        chosen = comparison["inputs"][0]
        self.assertEqual(chosen["candidate"], BASE + "Parent")
        self.assertEqual(chosen["status"], "coverage")
        self.assertEqual(chosen["witness"]["path"][0][-1], ontology_graph)
        port = next(item for item in comparison["inputs"] if "facets" in item)
        self.assertEqual(port["status"], "coverage")
        self.assertEqual(port["concept"]["witness"]["path"][0][-1], ontology_graph)

    def test_publication_keeps_unrelated_scope_as_unknown(self):
        self.publish(component("bench-meter"))
        proposal = component(
            "remote-meter",
            properties=":remote-meter n:scope :remote-lab .",
        )
        (card,) = self.publish(proposal, preview=True)["reuse_candidates"]
        (comparison,) = card["interface_comparisons"]
        self.assertEqual(comparison["status"], "unknown")
        scopes = {item["proposal"]: item["status"] for item in comparison["scope"]}
        self.assertEqual(scopes[BASE + "bench"], "coverage")
        self.assertEqual(scopes[BASE + "remote-lab"], "unknown")

    def test_cli_file_paths_resolve_against_the_request_directory(self):
        directory = self.base / "experiment"
        directory.mkdir()
        original = b"\x00\xffold capture\n"
        path = directory / "sample.bin"
        path.write_bytes(original)
        request = directory / "upload.json"
        request.write_text(json.dumps({"file": path.name}), encoding="utf-8")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "kernal",
                "--workspace",
                str(self.workspace),
                "blob",
                "--input",
                str(request),
            ],
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        ref = json.loads(proc.stdout)["result"]["ref"]
        path.write_bytes(b"second capture")
        second = self.result("blob", file="experiment/sample.bin")["ref"]
        self.assertNotEqual(ref, second)
        self.assertEqual(base64.b64decode(self.result("blob", ref=ref)["data_base64"]), original)
