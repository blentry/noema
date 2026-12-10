"""Native RDF case fixture with one fixed input, one output and an independent oracle."""

from hashlib import sha256
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from kernal.assessment import assess
from kernal.workflow import BLOB, TYPE, USED, n, run


def ex(name):
    return NamedNode("urn:test:assessment:" + name)


class CaseFixture:
    def setUp(self):
        self.db = Store()
        self.blobs = {}
        self.graph = ex("revision")
        self.input_ref = self.save(b"3")
        self.reference_ref = self.save(b'{"expected":6}')
        self.target_ref = self.save(b'def run(values, p):\n    return {"y": 2 * values["x"]}\n')
        claim_ref = self.save(b'def check(values, p):\n    return set(values) == {"y"}\n')
        checker_ref = self.save(
            b"def compare(values, p):\n"
            b'    return {"passed": values["y"] == p["reference"]["expected"]'
            b' and p["inputs"]["x"] == 3, "scope": p["scope"]}\n'
        )
        self.turtle(f"""
            :component a n:Component ; n:version "1" ; n:entry :target ;
                n:inputPort :in ; n:outputPort :out .
            :in n:portName "x" ; n:concept :number .
            :out n:portName "y" ; n:concept :number .
            :target a n:Bound ; n:source <{BLOB + self.target_ref}> ; n:function "run" ;
                n:realization "python" ; n:next :end .
            :end a n:Final .
            :case a n:QualificationCase ; n:component :component ; n:usesGraph :revision ;
                n:version "1" ; n:target "realization" ; n:realization "python" ;
                n:scope :scope ; n:goal :goal ; n:checker :checker ; n:oracle :reference ;
                n:axis "verification" ; n:expectedOutcome "pass" .
            :scope a n:FixedMaterialScope ; n:version "1" ; n:material :input .
            :input a n:Material ; n:port :offered ; n:source <{BLOB + self.input_ref}> ;
                n:mediaType "application/json" ; n:byteLength 1 .
            :offered n:portName "x" ; n:concept :number .
            :reference a n:Material ; n:source <{BLOB + self.reference_ref}> ;
                n:mediaType "application/json" .
            :goal n:scope :scope ; n:outputPort :out ; n:acceptance :claim .
            :claim n:statement "Double the input" ; n:verificationMethod "Compare with the independent reference" ; n:scope :scope ; n:checker :criterion ; n:minGrade 2 ; n:evidenceKind "test" .
            :criterion n:source <{BLOB + claim_ref}> ; n:function "check" .
            :checker n:source <{BLOB + checker_ref}> ; n:function "compare" .
        """)

    def turtle(self, triples):
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix d: <urn:test:assessment:domain/> . "
                "@prefix n: <https://w3id.org/noema/> . " + triples
            ),
            format=RdfFormat.TURTLE,
            to_graph=self.graph,
        )

    def save(self, raw):
        ref = "sha256:" + sha256(raw).hexdigest()
        self.blobs[ref] = raw
        return ref

    def replace(self, subject, prop, value):
        for q in list(self.db.quads_for_pattern(ex(subject), n(prop), None, self.graph)):
            self.db.remove(q)
        self.db.add(Quad(ex(subject), n(prop), value, self.graph))

    def source(self, subject, raw):
        ref = self.save(raw)
        self.replace(subject, "source", NamedNode(BLOB + ref))

    def select_verifier(self, name):
        from kernal.verifiers import descriptor

        pin = descriptor("urn:noema:verifier:" + name)
        self.replace("case", "verifier", NamedNode(pin["verifier"]))
        self.replace("case", "verifierVersion", Literal(pin["version"]))
        self.replace("case", "verifierDigest", Literal(pin["digest"]))

    def result(self):
        return assess(
            self.db, ex("case"), [self.graph], load_blob=self.blobs.__getitem__, save_blob=self.save
        )


class AssessmentTests(CaseFixture, unittest.TestCase):
    def _register(self, graph, kind):
        from kernal.graph_workspace import DIGEST, KIND, REGISTRY, fingerprint

        self.db.add(Quad(graph, DIGEST, Literal(fingerprint(self.db.quads_for_pattern(
            None, None, None, graph
        ))), REGISTRY))
        self.db.add(Quad(graph, KIND, Literal(kind), REGISTRY))

    def _domain_ontology(self, *, contradictory=False):
        from kernal.ontology import load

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

        from kernal.api import _handle
        from kernal.graph_workspace import write_blob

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
                directory,
                directory,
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

        from kernal.api import _handle
        from kernal.graph_workspace import write_blob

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
                directory,
                directory,
                "assess",
                {"case": ex("case").value, "graphs": [self.graph.value]},
            )
        self.assertEqual((result["status"], result["positive"]), ("passed", True), result)
        assessment = NamedNode(result["assessment_graph"])
        self.assertIn(Quad(assessment, n("usesGraph"), domain, assessment), self.db)

    def test_public_assess_blocks_a_contradictory_published_semantic_scope(self):
        from tempfile import TemporaryDirectory

        from kernal.api import _handle
        from kernal.graph_workspace import write_blob

        self._domain_ontology(contradictory=True)
        self.turtle(":case n:usesGraph :domain-ontology .")
        self._register(self.graph, "knowledge")
        with TemporaryDirectory() as directory:
            for raw in self.blobs.values():
                write_blob(directory, raw)
            result = _handle(
                self.db,
                directory,
                directory,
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
        from kernal.scope_evidence import entails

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

    def test_changed_reference_has_distinct_assessment_and_does_not_replace_first(self):
        first = self.result()
        self.source("reference", b'{"expected":7}')
        second = self.result()
        self.assertEqual((second["status"], second["code"]), ("failed", "oracle_mismatch"))
        self.assertNotEqual(first["assessment_graph"], second["assessment_graph"])
        self.assertTrue(self.db.contains_named_graph(NamedNode(first["assessment_graph"])))


class RuntimeValueTests(CaseFixture, unittest.TestCase):
    def load_goal(self, triples):
        graph = ex("goal-graph")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix n: <https://w3id.org/noema/> . " + triples
            ),
            format=RdfFormat.TURTLE,
            to_graph=graph,
        )
        return graph

    def ready(self, goal):
        from kernal.route import check_plan, propose

        _, proposal = propose(self.db, goal, [self.graph])
        candidate = proposal["candidates"][0]["calls"]
        graph, report = check_plan(
            self.db, goal, [self.graph], candidate=candidate
        )
        self.assertEqual(report["status"], "ready", report["near_matches"])
        self.db.extend(graph)
        return report["plan_graph"]

    def test_invalid_fixed_case_output_rejected_before_oracle(self):
        self.turtle(":out n:min 1 ; n:max 5 .")
        result = self.result()  # Both implementation and reference deliver 6.
        self.assertEqual(
            (result["status"], result["stage"], result["code"]),
            ("failed", "run", "interface_mismatch"),
        )
        events = self.db.quads_for_pattern(
            None, TYPE, n("CheckEvidence"), NamedNode(result["execution"])
        )
        self.assertEqual(list(events), [])

    def test_imported_goal_input_checked_before_call_and_rejection_replays(self):
        self.turtle(
            ":component n:requires :number ; n:provides :result . "
            ':inputPort n:concept :number ; n:portName "sample" ; '
            'n:field [ n:pointer "/items/0/a~1b~0c" ; n:valueType "number" ; n:min 1 ; n:max 2 ] .'
        )
        self.replace("out", "concept", ex("result"))
        self.source("target", b'def run(values, p): return {"y": values["x"]["items"][0]["a/b~c"]}')
        goal = self.load_goal(
            ":goal a n:Goal ; n:usesGraph :revision ; n:available :number ; "
            "n:availablePort :inputPort ; n:requires :result ."
        )
        ready = self.ready(goal)
        invalid = (
            {"items": [{"a/b~c": 2.001}]},
            {"items": []},
            {"items": [{"a/b~c": True}]},
            {"items": [{"a/b~c": "2"}]},
        )
        for i, value in enumerate(invalid):
            with self.subTest(value=value):
                execution = ex(f"bad-{i}")
                outcome = run(
                    self.db,
                    ready,
                    execution,
                    inputs={ex("number").value: value},
                    load_blob=lambda _: self.fail("Invalid input reached the binding"),
                )
                self.assertEqual(
                    (outcome["status"], outcome["accepted"], outcome["steps"]),
                    ("rejected", False, 0),
                )
                self.assertIn("/items/0/a~1b~0c", outcome["material_mismatch"])
                self.assertEqual(run(self.db, ready, execution), outcome)
        for boundary in (1, 2.0):
            outcome = run(
                self.db,
                ready,
                ex(f"ok-{boundary}"),
                inputs={ex("number").value: {"items": [{"a/b~c": boundary}]}},
                load_blob=self.blobs.__getitem__,
            )
            self.assertEqual(outcome["data"][ex("result").value], boundary)
            self.assertEqual(outcome["status"], "completed")

    def test_pass_through_required_port_uses_selected_subtype_key(self):
        self.turtle(":sub <http://www.w3.org/2000/01/rdf-schema#subClassOf> :super .")
        goal = self.load_goal(
            ":goal a n:Goal ; n:available :sub ; n:requires :super ; "
            'n:availablePort [ n:concept :sub ; n:portName "raw" ; n:min 1 ] ; '
            'n:requiredPort [ n:concept :super ; n:portName "delivered" ; n:min 0 ] .'
        )
        self.assertEqual(
            run(self.db, self.ready(goal), ex("direct"), inputs={ex("sub").value: 1})["status"],
            "completed",
        )

    def test_goal_output_checked_after_resume_at_selected_key(self):
        self.load_goal(
            ":goal a n:Goal ; n:requiredPort :output ; "
            'n:requires :number . :output n:portName "reading" ; '
            'n:concept :number ; n:field [ n:pointer "/v" ; n:max 2 ] .'
        )
        self.turtle(
            ":chart a n:Plan ; n:goal :goal ; n:goalGraph :goal-graph ; "
            "n:usesGraph :goal-graph ; n:entry :ask ; "
            "n:resultBinding [ n:concept :number ; n:dataKey :specific ] . "
            ":ask a n:External ; n:resultKey :specific ; n:next :end ."
        )
        for i, value in enumerate(({"v": 3}, {}, {"v": 2})):
            execution = ex(f"answer-{i}")
            pending = run(self.db, ex("chart"), execution, inputs={ex("number").value: {"v": 1}})
            result = run(
                self.db,
                ex("chart"),
                execution,
                answer={"request": pending["request"], "value": value},
            )
            self.assertEqual(result["status"], "completed" if value == {"v": 2} else "rejected")

    def test_invoke_uses_selected_revision_for_actual_values(self):
        self.turtle(":in n:max 2 .")
        other = ex("another-revision")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> . "
                ":component n:entry :other-entry ; n:inputPort :in . "
                ':in n:portName "x" ; n:concept :number ; n:max 100 . '
                ":other-entry a n:Final ."
            ),
            format=RdfFormat.TURTLE,
            to_graph=other,
        )
        self.load_goal(
            ":chart n:usesGraph :revision, :another-revision ; n:entry :call . "
            ":call a n:Invoke ; n:usesGraph :revision ; n:invokes :component ; "
            'n:input [ n:portName "x" ; n:dataKey :sample ] ; n:next :done . '
            ":done a n:Final ."
        )
        outcome = run(
            self.db,
            ex("chart"),
            ex("wrong"),
            inputs={ex("sample").value: 3},
            load_blob=lambda _: self.fail("Out-of-range input reached the binding"),
        )
        self.assertEqual((outcome["status"], outcome["accepted"]), ("rejected", False))
        self.assertTrue(
            list(self.db.quads_for_pattern(None, n("portGraph"), self.graph, ex("wrong")))
        )
        ok = run(
            self.db,
            ex("chart"),
            ex("right"),
            inputs={ex("sample").value: 2},
            load_blob=self.blobs.__getitem__,
        )
        self.assertEqual(ok["status"], "completed")
