"""Graph-level route tests."""

from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad

from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri, n


class RouteTests(RouteFixture):
    def test_subclass_scope_guarantee_and_near_matches_have_graph_witnesses(self):
        goal = self.goal(
            "n:requires :report ; n:scope :probe ; n:hardConstraint :calibrated ; "
            "n:componentType :reader"
        )
        types = self.load(
            "terms",
            """:probe a :probeType . :probeType rdfs:subClassOf :instrument .
            :specific rdfs:subClassOf :intermediate . :intermediate rdfs:subClassOf :report .
            :report rdfs:subClassOf :document . :reader rdfs:subClassOf n:Component .""",
        )
        library = self.load(
            "lib",
            """
            :good a :reader ; n:scope :instrument ; n:satisfies :calibrated ;
                n:provides :specific ; n:evidence :case ; n:entry :read .
            :read a n:Final . :case a n:QualificationCase .
            :broad a :reader ; n:provides :document ; n:entry :read .
            :wrongScope a :reader ; n:provides :report ; n:scope :room ; n:entry :read .
            :wrongKind a n:Component ; n:provides :report ; n:scope :instrument ;
                n:satisfies :calibrated ; n:entry :read .
        """,
        )
        self.load("hidden", ":hidden a :reader ; n:provides :report ; n:entry :hiddenEntry .")
        graph, result = check_plan(
            self.db, goal.value, [library, types], candidate=[call("good", "lib")]
        )
        self.assertEqual(result["status"], "ready")
        (candidate,) = result["candidates"]
        self.assertEqual(candidate["steps"][0]["component"], iri("good").value)
        self.assertEqual(candidate["steps"][0]["evidence"], [iri("case").value])
        self.assertEqual([edge[-1] for edge in candidate["outputs"][0]["path"]], [types.value] * 2)
        self.assertEqual(
            {
                near["reason"]
                for near in propose(self.db, goal, [library, types])[1]["near_matches"]
            },
            {
                "scope_mismatch",
                "component_type_mismatch",
                "unproven_constraint",
                "output_too_broad",
            },
        )
        root = NamedNode(result["plan_graph"])
        entry = NamedNode(result["entry"])
        self.assertIn(Quad(root, n("entry"), entry, root), graph)
        self.assertIn(Quad(entry, n("invokes"), iri("good"), root), graph)
        self.assertEqual(
            {q.object for q in graph if q.predicate == n("usesGraph")}, {goal, library, types}
        )
        self.db.extend(graph)
        self.assertEqual(
            run(self.db, root, iri("run"), inputs={iri("specific").value: 1})["status"], "completed"
        )

    def test_recursive_composition_binds_different_port_names_and_honors_checks(self):
        goal = self.goal("n:requires :report ; n:available :seed ; n:requiresCheck :verified")

        def blob(function):
            raw = function.encode()
            return "sha256:" + sha256(raw).hexdigest(), raw

        producer, one = blob(
            "def run(inputs, parameters):\n    return {'reading': inputs['start'] + 1}\n"
        )
        consumer, two = blob(
            "def run(inputs, parameters):\n    return {'result': inputs['sample'] * 2}\n"
        )
        source = self.load(
            "producer",
            f"""
            :p a n:Component ; n:requires :seed ; n:provides :reading ; n:entry :one ;
                n:inputPort [ n:concept :seed ; n:portName "start" ] ;
                n:outputPort [ n:concept :reading ; n:portName "reading" ] .
            :one a n:Bound ; n:source <urn:noema:blob:{producer}> ; n:next :end1 .
            :end1 a n:Final .
        """,
        )
        target = self.load(
            "consumer",
            f"""
            :c a n:Component ; n:requires :measurement ; n:provides :report ; n:entry :two ;
                n:inputPort [ n:concept :measurement ; n:portName "sample" ] ;
                n:outputPort [ n:concept :report ; n:portName "result" ] .
            :two a n:Bound ; n:source <urn:noema:blob:{consumer}> ; n:next :verified .
            :verified a n:Check ; n:guardKey "result" ; n:equals 10 ; n:next :end2 .
            :end2 a n:Final .
        """,
        )
        terms = self.load("terms", ":reading rdfs:subClassOf :measurement .")
        graph, result = check_plan(
            self.db,
            goal,
            [target, terms, source],
            candidate=[call("p", "producer"), call("c", "consumer")],
        )
        again, summary = check_plan(
            self.db,
            goal,
            [source, target, terms, target],
            candidate=[call("p", "producer"), call("c", "consumer")],
        )
        self.assertEqual((set(again), summary), (set(graph), result))
        (candidate,) = result["candidates"]
        self.assertEqual(
            [s["component"] for s in candidate["steps"]], [iri("p").value, iri("c").value]
        )
        self.assertEqual(candidate["steps"][1]["inputs"][0]["component"], iri("p").value)
        self.assertFalse(self.db.contains_named_graph(NamedNode(result["plan_graph"])))
        self.db.extend(graph)
        blobs = {producer: one, consumer: two}
        execution = run(
            self.db,
            result["plan_graph"],
            iri("run"),
            load_blob=blobs.__getitem__,
            inputs={iri("seed").value: 4},
        )
        self.assertEqual(execution["status"], "completed")
        self.assertEqual(execution["data"][iri("report").value], 10)
        self.assertTrue(execution["accepted"])

    def test_single_and_composed_routes_use_public_concept_keys(self):
        goal = self.goal("n:available :seed ; n:requires :reading")
        raw = b"def run(inputs, parameters):\n    return {'measurement': inputs['sample'] * 3}\n"
        digest = "sha256:" + sha256(raw).hexdigest()
        source = self.load(
            "producer",
            f"""
            :p a n:Component ; n:requires :seed ; n:provides :reading ; n:entry :compute ;
                n:inputPort [ n:concept :seed ; n:portName "sample" ] ;
                n:outputPort [ n:concept :reading ; n:portName "measurement" ] .
            :compute a n:Bound ; n:source <urn:noema:blob:{digest}> ; n:next :done .
            :done a n:Final .
        """,
        )
        graph, result = check_plan(self.db, goal, [source], candidate=[call("p", "producer")])
        self.db.extend(graph)
        out = run(
            self.db,
            result["plan_graph"],
            iri("execution"),
            inputs={iri("seed").value: 2},
            load_blob=lambda ref: {digest: raw}[ref],
        )
        self.assertEqual(out["data"][iri("reading").value], 6)

    def test_field_frame_and_range_match_with_graph_evidence(self):
        goal = self.goal("n:requires :report ; n:available :sample ; n:availablePort :wire")
        self.load(
            "goal",
            """
            :wire n:portName "sample" ; n:concept :sample ;
                n:field [ n:pointer "/value" ; n:hasUnit :K ; n:role "point" ;
                          n:frame :sensor ; n:valueType "integer" ; n:min 2 ; n:max 5 ] .
        """,
        )
        library = self.load(
            "lib",
            """
            :c a n:Component ; n:requires :sample ; n:provides :report ; n:entry :e ;
                n:inputPort :expects .
            :expects n:portName "x" ; n:concept :sample ; n:field :expected . :e a n:Final .
            :expected n:pointer "/value" ; n:hasUnit :K ; n:role "point" ;
                      n:frame :sensor ; n:valueType "number" ; n:min 1 ; n:max 6 .
        """,
        )
        graph, result = check_plan(self.db, goal, [library], candidate=[call("c", "lib")])
        self.assertEqual(result["status"], "ready")
        self.assertTrue(
            any(q.predicate == n("fromPort") and q.object == iri("wire") for q in graph)
        )
        for prop, before, after in [
            ("frame", iri("sensor"), iri("world")),
            ("role", Literal("point"), Literal("difference")),
            ("hasUnit", iri("K"), iri("Cel")),
            ("max", Literal(6), Literal(4)),
        ]:
            good = Quad(iri("expected"), n(prop), before, library)
            bad = Quad(iri("expected"), n(prop), after, library)
            self.db.remove(good)
            self.db.add(bad)
            _, report = check_plan(self.db, goal, [library], candidate=[call("c", "lib")])
            self.assertEqual(report["status"], "blocked", prop)
            self.assertIn("interface_mismatch", {x["reason"] for x in report["near_matches"]})
            self.db.remove(bad)
            self.db.add(good)
        self.db.remove(Quad(iri("g"), n("availablePort"), iri("wire"), goal))
        _, report = check_plan(self.db, goal, [library], candidate=[call("c", "lib")])
        self.assertEqual(report["status"], "blocked")

    def test_ambiguous_subtype_sources_require_a_more_specific_input(self):
        goal = self.goal("n:requires :report ; n:available :a, :b")
        lib = self.load(
            "lib",
            """:a rdfs:subClassOf :reading . :b rdfs:subClassOf :reading .
            :c a n:Component ; n:requires :reading ; n:provides :report ; n:entry :e . :e a n:Final .""",
        )
        _, result = check_plan(self.db, goal, [lib], candidate=[call("c", "lib")])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("ambiguous_input", {x["reason"] for x in result["near_matches"]})

    def test_evidence_has_one_owner_in_pinned_graphs(self):
        goal = self.goal("n:requires :answer")
        release = self.load(
            "lib",
            """
            :c a n:Component ; n:provides :answer ; n:entry :e ; n:evidence :case ;
               n:usesGraph :cases . :e a n:Final .
        """,
        )
        references = self.load("cases", ":other a n:QualificationCase .")
        _, missing = check_plan(self.db, goal, [release, references], candidate=[call("c", "lib")])
        self.assertIn("missing_evidence", {d["reason"] for d in missing["near_matches"]})
        self.load("cases", ":case a n:QualificationCase .")
        graph, ok = check_plan(self.db, goal, [release, references], candidate=[call("c", "lib")])
        self.assertEqual(ok["status"], "ready")
        self.assertIn(
            Quad(
                NamedNode(ok["selected"]), n("usesGraph"), references, NamedNode(ok["plan_graph"])
            ),
            graph,
        )
        self.load("lib", ":case a n:QualificationCase .")
        _, ambiguous = check_plan(
            self.db, goal, [release, references], candidate=[call("c", "lib")]
        )
        self.assertIn("ambiguous_evidence", {d["reason"] for d in ambiguous["near_matches"]})

    def test_existing_input_graph_cannot_be_used_as_plan_destination(self):
        goal = self.goal("n:requires :answer")
        release = self.load(
            "lib", ":c a n:Component ; n:provides :answer ; n:entry :e . :e a n:Final ."
        )
        _, result = check_plan(self.db, goal, [release], candidate=[call("c", "lib")])
        reserved = NamedNode(result["plan_graph"])
        existing = Quad(iri("authored"), n("version"), Literal("1"), reserved)
        self.db.add(existing)
        with self.assertRaisesRegex(ValueError, "collides"):
            check_plan(self.db, goal, [release, reserved], candidate=[call("c", "lib")])
        self.assertEqual(list(self.db.quads_for_pattern(None, None, None, reserved)), [existing])

    def test_only_explicit_supplemental_inference_can_supply_an_input_type(self):
        from noema.reasoning import classify

        goal = self.goal("n:requires :report ; n:available :item")
        lib = self.load(
            "lib",
            ":c a n:Component ; n:requires :Observation ; n:provides :report ; n:entry :end . :end a n:Final .",
        )
        ontology = self.load(
            "domain",
            """
            @prefix owl: <http://www.w3.org/2002/07/owl#> .
            :Observation a owl:Class . :by a owl:ObjectProperty ; rdfs:domain :Observation .
            :item a owl:NamedIndividual ; :by :meter . :meter a owl:NamedIndividual .
        """,
        )
        inferred = classify(self.db, [ontology])["reasoning_graph"]
        _, without = propose(self.db, goal, [lib, ontology])
        self.assertEqual(without["status"], "blocked")
        _, with_inference = propose(self.db, goal, [lib, ontology, inferred])
        self.assertEqual(with_inference["status"], "proposed")
        (route,) = with_inference["candidates"]
        self.assertIn(inferred, route["graphs"])
        self.assertEqual(route["steps"][0]["inputs"][0]["path"][0][-1], inferred)

    def test_unknown_goal_constraint_is_never_silently_ignored(self):
        goal = self.goal("n:requires :x ; n:hardConstraint [ :unimplemented 3 ]")
        with self.assertRaisesRegex(ValueError, "hardConstraint"):
            propose(self.db, goal, [])
