"""A fused call must prove which logical ports are internal, revision by revision."""

from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad

from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri, n


class JointImplementationTests(RouteFixture):
    def setUp(self):
        super().setUp()
        self.request = self.goal("n:available :Raw ; n:requires :Report")
        self.candidate = call("joint", "interface") | {
            "implementation": iri("solver").value,
            "implementation_graph": iri("fusion").value,
        }
        body = b'def run(inputs, parameters): return {"report": 2 * inputs["raw"] + 1}'
        oracle = b'def check(data, parameters): return data["report"] == 9'
        self.blobs = {"sha256:" + sha256(raw).hexdigest(): raw for raw in (body, oracle)}
        compute, verify = self.blobs
        self.graphs = [
            self.load("interface", '''
                :joint a n:Component ; n:requires :Raw ; n:provides :Report ;
                    n:inputPort :in ; n:outputPort :out .
                :in n:concept :Raw ; n:portName "raw" .
                :out n:concept :Report ; n:portName "report" ; n:valueType "integer" .
            '''),
            self.load("first", '''
                :measure a n:Component ; n:claim :shared ; n:requires :Raw ; n:provides :Reading ;
                    n:inputPort :sensor ; n:outputPort :reading ; n:effect n:read ;
                    n:requiresCheck :verify ; n:usesGraph :support .
                :sensor n:concept :Raw ; n:portName "raw" .
                :reading n:concept :Reading ; n:portName "raw_value" ; n:unitCode "m" ;
                    n:valueType "integer" ; n:min 2 ; n:subjectInstance :station .
            '''),
            self.load("second", '''
                :summarize a n:Component ; n:claim :shared ; n:requires :Length ; n:provides :Report ;
                    n:inputPort :length ; n:outputPort :result ; n:requiresCheck :confirm .
                :length n:concept :Length ; n:portName "sample" ; n:unitCode "m" ;
                    n:valueType "number" ; n:min 1 ; n:subjectVariable :site .
                :result n:concept :Report ; n:portName "report" ; n:valueType "integer" .
            '''),
            self.load("terms", ":Reading rdfs:subClassOf :Length ."),
            self.load("support", ":support n:usesGraph :history ."),
            self.load("history", ":history n:version '1' ."),
            self.load("fusion", f'''
                :solver a n:Implementation ; n:version "1" ; n:implements :joint ;
                    n:componentGraph :interface ; n:entry :compute ; n:coverage :a, :b ;
                    n:internalBinding :wire .
                :a n:component :measure ; n:componentGraph :first ; n:claim :shared .
                :b n:component :summarize ; n:componentGraph :second ; n:claim :shared .
                :wire n:fromCoverage :a ; n:sourcePort :reading ; n:toCoverage :b ; n:targetPort :length .
                :compute a n:Bound ; n:source <urn:noema:blob:{compute}> ; n:next :verify .
                :verify a n:Check ; n:claim :shared ; n:coverage :a, :b ; n:next :confirm .
                :shared n:checker :oracle . :oracle n:source <urn:noema:blob:{verify}> .
                :confirm a n:Check ; n:guardKey "report" ; n:equals 9 ; n:next :end .
                :end a n:Final .
            '''),
        ]

    def plan(self):
        return check_plan(self.db, self.request, self.graphs, candidate=[self.candidate])

    def blocked(self, reason):
        graph, result = self.plan()
        self.assertEqual(result["status"], "blocked")
        self.assertIn(reason, {item["reason"] for item in result["near_matches"]})
        self.assertFalse(any(q.predicate == n("entry") for q in graph))

    def test_only_one_invocation_no_intermediate_or_lost_revision(self):
        _, proposal = propose(self.db, self.request, self.graphs, max_calls=1)
        self.assertEqual(proposal["status"], "proposed", proposal["near_matches"])
        graph, result = self.plan()
        self.assertEqual(result["status"], "ready", result["near_matches"])
        candidate, = result["candidates"]
        step, = candidate["steps"]
        self.assertEqual(step["input_keys"], {"raw": iri("Raw").value})
        self.assertEqual(step["output_keys"], {"report": iri("Report").value})
        self.assertEqual(set(candidate["graphs"]), {g.value for g in [self.request, *self.graphs]})
        invoke = NamedNode(result["entry"])

        def objects(subject, name):
            return {q.object for q in graph if q.subject == subject and q.predicate == n(name)}

        binding, = objects(invoke, "invokes")
        self.assertEqual(objects(binding, "effect"), {n("read")})
        self.assertEqual(objects(binding, "requiresCheck"), {iri("verify"), iri("confirm")})
        edge, = objects(invoke, "internalBinding")
        producer, = objects(edge, "fromCoverage")
        consumer, = objects(edge, "toCoverage")
        self.assertEqual(objects(invoke, "coverage"), {producer, consumer})
        self.assertEqual(objects(producer, "componentGraph"), {iri("first")})
        self.assertEqual(objects(consumer, "componentGraph"), {iri("second")})
        self.assertEqual(objects(edge, "sourcePort"), {iri("reading")})
        self.assertEqual(objects(edge, "targetPort"), {iri("length")})
        self.db.extend(graph)
        outcome = run(self.db, result["plan_graph"], iri("run"), inputs={iri("Raw").value: 4},
                      load_blob=self.blobs.__getitem__)
        self.assertTrue(outcome["accepted"], outcome)
        self.assertEqual(outcome["data"][iri("Report").value], 9)
        self.assertNotIn(iri("Reading").value, outcome["data"])

    def test_missing_edge_is_not_inferred_from_a_type_match(self):
        self.db.remove(Quad(iri("solver"), n("internalBinding"), iri("wire"), iri("fusion")))
        self.blocked("incomplete_call_boundary")

    def test_inline_implementation_has_the_same_obligations(self):
        self.candidate = call("joint", "fusion")
        for quad in self.db.quads_for_pattern(None, None, None, iri("interface")):
            self.db.add(Quad(quad.subject, quad.predicate, quad.object, iri("fusion")))
        self.load("fusion", ":joint n:entry :compute ; n:coverage :a, :b ; n:internalBinding :wire .")
        self.graphs.remove(iri("interface"))
        graph, result = self.plan()
        self.assertEqual(result["status"], "ready", result["near_matches"])
        invoke = NamedNode(result["entry"])
        self.assertEqual({q.object for q in graph if q.subject == invoke and q.predicate == n("requiresCheck")},
                         {iri("verify"), iri("confirm")})
        self.assertIn(Quad(invoke, n("effect"), n("read"), NamedNode(result["plan_graph"])), graph)

    def test_same_claim_on_two_revisions_does_not_transfer_a_check(self):
        # The same component and claim IRIs appear in both pinned revisions.
        for quad in list(self.db.quads_for_pattern(iri("summarize"), None, None, iri("second"))):
            self.db.remove(quad)
            self.db.add(Quad(iri("measure"), quad.predicate, quad.object, iri("second")))
        self.db.remove(Quad(iri("b"), n("component"), iri("summarize"), iri("fusion")))
        self.load("fusion", ":b n:component :measure .")
        self.db.remove(Quad(iri("verify"), n("coverage"), iri("b"), iri("fusion")))
        graph, result = self.plan()
        self.assertEqual(result["status"], "ready", result["near_matches"])
        self.db.extend(graph)
        outcome = run(self.db, result["plan_graph"], iri("partial"), inputs={iri("Raw").value: 4},
                      load_blob=self.blobs.__getitem__)
        self.assertIsNone(outcome["accepted"])
        self.assertIn(iri("shared").value, outcome["unverified"])

    def test_shared_required_check_must_name_both_responsibilities(self):
        self.load("second", ":summarize n:requiresCheck :verify .")
        self.assertEqual(self.plan()[1]["status"], "ready")
        self.db.remove(Quad(iri("verify"), n("coverage"), iri("b"), iri("fusion")))
        self.blocked("ambiguous_coverage_check")

    def test_equal_coverage_targets_cannot_collapse_to_one_mapping(self):
        self.load("fusion", '''
            :solver n:coverage :copy .
            :copy n:component :measure ; n:componentGraph :first ; n:claim :shared .
        ''')
        self.blocked("duplicate_coverage_mapping")

    def test_ports_are_looked_up_in_the_mapped_revision(self):
        self.db.remove(Quad(iri("wire"), n("sourcePort"), iri("reading"), iri("fusion")))
        self.load("fusion", '''
            :wire n:sourcePort :imposter .
            :imposter n:portName "raw_value" ; n:concept :Reading ; n:unitCode "m" .
        ''')
        self.blocked("invalid_internal_binding")

    def test_same_concept_sibling_input_and_unported_output_are_still_public(self):
        self.load("second", '''
            :summarize n:inputPort :baseline . :baseline n:concept :Length ; n:portName "base" .
        ''')
        self.blocked("incomplete_call_boundary")
        self.load("interface", ":joint n:requires :Length .")
        self.blocked("unmapped_interface")
        self.load("interface", ':joint n:inputPort :base . :base n:concept :Length ; n:portName "base" .')
        self.load("first", ":measure n:provides :Audit .")
        self.blocked("incomplete_call_boundary")

    def test_public_output_facets_and_member_check_are_enforced(self):
        self.load("second", ':result n:unitCode "m" .')
        self.blocked("unmapped_interface")
        self.load("interface", ':out n:unitCode "m" .')
        self.load("second", ":summarize n:requiresCheck :missing .")
        self.blocked("unreachable_check")

    def test_exposing_an_internal_output_also_requires_its_contract(self):
        self.load("interface", ":joint n:provides :Reading .")
        self.blocked("unmapped_interface")

    def test_two_consumers_cannot_hide_behind_one_material_input(self):
        self.load("interface", ":in n:resource n:consumable .")
        self.load("first", ":sensor n:resource n:consumable .")
        self.load("second", '''
            :summarize n:requires :Raw ; n:inputPort :another .
            :another n:concept :Raw ; n:portName "raw" ; n:resource n:consumable .
        ''')
        self.blocked("shared_resource_port")

    def test_internal_match_requires_type_units_bounds_and_consistent_subjects(self):
        self.graphs.remove(iri("terms"))
        self.blocked("internal_interface_mismatch")
        self.graphs.append(iri("terms"))
        for field, old, wrong in (("unitCode", Literal("m"), Literal("s")),
                                  ("min", Literal(1), Literal(3))):
            with self.subTest(field=field):
                before = Quad(iri("length"), n(field), old, iri("second"))
                after = Quad(iri("length"), n(field), wrong, iri("second"))
                self.db.remove(before)
                self.db.add(after)
                self.blocked("internal_interface_mismatch")
                self.db.remove(after)
                self.db.add(before)
        self.load("second", ":result n:subjectVariable :site .")
        self.load("interface", ":out n:subjectInstance :other .")
        self.blocked("unmapped_interface")

    def test_neither_endpoint_can_hide_a_physical_resource(self):
        for graph, port in (("first", "reading"), ("second", "length")):
            for mode in ("exclusive", "consumable"):
                with self.subTest(graph=graph, mode=mode):
                    extra = Quad(iri(port), n("resource"), n(mode), iri(graph))
                    self.db.add(extra)
                    self.blocked("internal_resource")
                    self.db.remove(extra)

    def test_one_target_cannot_have_two_sources(self):
        self.load("fusion", '''
            :solver n:internalBinding [ n:fromCoverage :a ; n:sourcePort :reading ;
                n:toCoverage :b ; n:targetPort :length ] .
        ''')
        self.blocked("ambiguous_internal_input")

    def test_cycle_is_not_a_proof_even_with_matching_ports(self):
        self.load("first", '''
            :measure n:requires :Report ; n:inputPort :again .
            :again n:concept :Report ; n:portName "again" .
        ''')
        self.load("fusion", '''
            :solver n:internalBinding [ n:fromCoverage :b ; n:sourcePort :result ;
                n:toCoverage :a ; n:targetPort :again ] .
        ''')
        self.blocked("internal_binding_cycle")
