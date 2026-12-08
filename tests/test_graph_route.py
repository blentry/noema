"""Native goals through graph discovery, explanation, selection and execution."""

from hashlib import sha256
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from kernal.rdf import NOEMA
from kernal.route import plan
from kernal.workflow import run


def iri(local):
    return NamedNode("urn:test:" + local)


def n(local):
    return NamedNode(NOEMA + local)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.db = Store()

    def load(self, graph, turtle):
        prefixes = """@prefix : <urn:test:> . @prefix n: <https://w3id.org/noema/> .
            @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
            @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
        """
        self.db.load(input=prefixes + turtle, format=RdfFormat.TURTLE, to_graph=iri(graph))
        return iri(graph)

    def goal(self, properties):
        return self.load("goal", ":g a n:Goal ; " + properties + " .")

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
        graph, result = plan(self.db, goal.value, [library, types])
        self.assertEqual(result["status"], "ready")
        (candidate,) = result["candidates"]
        self.assertEqual(candidate["steps"][0]["component"], iri("good").value)
        self.assertEqual(candidate["steps"][0]["evidence"], [iri("case").value])
        self.assertEqual([edge[-1] for edge in candidate["outputs"][0]["path"]], [types.value] * 2)
        self.assertEqual(
            {near["reason"] for near in result["near_matches"]},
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
        graph, result = plan(self.db, goal, [target, terms, source])
        again, summary = plan(self.db, goal, [source, target, terms, target])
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
        graph, result = plan(self.db, goal, [source])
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
            :expects n:portName "x" ; n:concept :sample ; n:field :expected .
            :expected n:pointer "/value" ; n:hasUnit :K ; n:role "point" ;
                      n:frame :sensor ; n:valueType "number" ; n:min 1 ; n:max 6 .
        """,
        )
        graph, result = plan(self.db, goal, [library])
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
            _, report = plan(self.db, goal, [library])
            self.assertEqual(report["status"], "blocked", prop)
            self.assertIn("interface_mismatch", {x["reason"] for x in report["near_matches"]})
            self.db.remove(bad)
            self.db.add(good)
        self.db.remove(Quad(iri("g"), n("availablePort"), iri("wire"), goal))
        _, report = plan(self.db, goal, [library])
        self.assertEqual(report["status"], "blocked")

    def test_ambiguous_subtype_sources_require_a_more_specific_input(self):
        goal = self.goal("n:requires :report ; n:available :a, :b")
        lib = self.load(
            "lib",
            """:a rdfs:subClassOf :reading . :b rdfs:subClassOf :reading .
            :c a n:Component ; n:requires :reading ; n:provides :report ; n:entry :e .""",
        )
        _, result = plan(self.db, goal, [lib])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("ambiguous_input", {x["reason"] for x in result["near_matches"]})

    def test_evidence_has_one_owner_in_pinned_graphs(self):
        goal = self.goal("n:requires :answer")
        release = self.load(
            "lib",
            """
            :c a n:Component ; n:provides :answer ; n:entry :e ; n:evidence :case ;
               n:usesGraph :cases .
        """,
        )
        references = self.load("cases", ":other a n:QualificationCase .")
        _, missing = plan(self.db, goal, [release, references])
        self.assertIn("missing_evidence", {d["reason"] for d in missing["near_matches"]})
        self.load("cases", ":case a n:QualificationCase .")
        graph, ok = plan(self.db, goal, [release, references])
        self.assertEqual(ok["status"], "ready")
        self.assertIn(
            Quad(
                NamedNode(ok["selected"]), n("usesGraph"), references, NamedNode(ok["plan_graph"])
            ),
            graph,
        )
        self.load("lib", ":case a n:QualificationCase .")
        _, ambiguous = plan(self.db, goal, [release, references])
        self.assertIn("ambiguous_evidence", {d["reason"] for d in ambiguous["near_matches"]})

    def test_existing_input_graph_cannot_be_used_as_plan_destination(self):
        goal = self.goal("n:requires :answer")
        release = self.load("lib", ":c a n:Component ; n:provides :answer ; n:entry :e .")
        _, result = plan(self.db, goal, [release])
        reserved = NamedNode(result["plan_graph"])
        existing = Quad(iri("authored"), n("version"), Literal("1"), reserved)
        self.db.add(existing)
        with self.assertRaisesRegex(ValueError, "collides"):
            plan(self.db, goal, [release, reserved])
        self.assertEqual(list(self.db.quads_for_pattern(None, None, None, reserved)), [existing])

    def test_missing_inputs_cycles_and_hard_constraints_on_upstream_components(self):
        goal = self.goal("n:requires :z ; n:hardConstraint :safe")
        library = self.load(
            "lib",
            """
            :use a n:Component ; n:requires :b ; n:provides :z ; n:satisfies :safe ; n:entry :use1 .
            :cycle a n:Component ; n:requires :z ; n:provides :b ; n:satisfies :safe ; n:entry :u .
            :unsafe a n:Component ; n:provides :b ; n:entry :v .
            :other a n:Component ; n:provides :b ; n:requires :missing ; n:satisfies :safe ; n:entry :w .
        """,
        )
        self.load("outside", ":supplier a n:Component ; n:provides :missing ; n:satisfies :safe .")
        graph, result = plan(self.db, goal, [library])
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(any(q.predicate == n("entry") for q in graph))
        self.assertIn("cycle", {d["reason"] for d in result["near_matches"]})
        self.assertTrue(
            any(
                d["reason"] == "missing_input" and d["required"] == iri("missing").value
                for d in result["near_matches"]
            )
        )
        self.assertTrue(
            any(
                d["reason"] == "unproven_constraint" and d["component"] == iri("unsafe").value
                for d in result["near_matches"]
            )
        )
        self.load("lib", ":ok a n:Component ; n:provides :b ; n:satisfies :safe ; n:entry :end .")
        _, result = plan(self.db, goal, [library])
        self.assertEqual(result["status"], "ready")

    def test_only_explicit_supplemental_inference_can_supply_an_input_type(self):
        from kernal.reasoning import classify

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
        _, without = plan(self.db, goal, [lib, ontology])
        self.assertEqual(without["status"], "blocked")
        _, with_inference = plan(self.db, goal, [lib, ontology, inferred])
        self.assertEqual(with_inference["status"], "ready")
        (route,) = with_inference["candidates"]
        self.assertIn(inferred, route["graphs"])
        self.assertEqual(route["steps"][0]["inputs"][0]["path"][0][-1], inferred)

    def test_shared_prerequisite_runs_once_for_multiple_goal_outputs(self):
        goal = self.goal("n:requires :x, :y")
        library = self.load(
            "lib",
            """
            :p a n:Component ; n:provides :a, :b ; n:entry :p1 .
            :x1 a n:Component ; n:provides :x ; n:requires :a ; n:entry :x2 .
            :y1 a n:Component ; n:provides :y ; n:requires :b ; n:entry :y2 .
        """,
        )
        _, result = plan(self.db, goal, [library])
        (route,) = result["candidates"]
        self.assertEqual(
            [s["component"] for s in route["steps"]], [iri(c).value for c in ("p", "x1", "y1")]
        )

    def test_pareto_requires_selection_excludes_dominated_and_unproven(self):
        goal = self.goal(
            "n:requires :answer ; n:minimize :cost ; n:maximize :quality ; "
            "n:hardConstraint [ n:metric :cost ; n:max 9 ]"
        )
        library = self.load(
            "lib",
            """
            :a a n:Component ; n:provides :answer ; n:entry :A ; :cost 1 ; :quality 2 .
            :b a n:Component ; n:provides :answer ; n:entry :B ; :cost 5 ; :quality 8 .
            :c a n:Component ; n:provides :answer ; n:entry :C ; :cost 6 ; :quality 7 .
            :d a n:Component ; n:provides :answer ; n:entry :D ; :cost 10 ; :quality 12 .
            :e a n:Component ; n:provides :answer ; n:entry :E ; :quality 30 .
        """,
        )
        graph, report = plan(self.db, goal, [library])
        self.assertEqual(report["status"], "selection_required")
        self.assertFalse(any(q.predicate == n("entry") for q in graph))
        choices = {c["steps"][0]["component"]: c for c in report["candidates"]}
        self.assertEqual(set(choices), {iri("a").value, iri("b").value})
        self.assertEqual(
            {d["reason"] for d in report["near_matches"]},
            {"constraint_violation", "missing_or_ambiguous_metric"},
        )
        invalid = Quad(iri("g"), n("select"), iri("d"), goal)
        self.db.add(invalid)
        _, bad = plan(self.db, goal, [library])
        self.assertIsNone(bad["selected"])
        self.assertIn("invalid_selection", {d["reason"] for d in bad["near_matches"]})
        self.db.remove(invalid)
        selected = choices[iri("b").value]["id"]
        via_graph, via_api = plan(self.db, goal, [library], choice=selected)
        self.assertEqual(via_api["status"], "ready")
        self.assertTrue(
            any(q.predicate == n("invokes") and q.object == iri("b") for q in via_graph)
        )
        self.db.add(Quad(iri("g"), n("select"), NamedNode(selected), goal))
        graph, result = plan(self.db, goal, [library])
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["selected"], selected)

    def test_route_bound_counts_shared_step_once_and_fails_closed_without_aggregation(self):
        goal = self.goal(
            "n:requires :z ; n:hardConstraint [ n:metric :cost ; n:max 3.0 ] ; n:minimize :cost"
        )
        library = self.load(
            "lib",
            """
            :one a n:Component ; n:entry :e ; n:provides :x, :y ; :cost 1.75 .
            :two a n:Component ; n:entry :f ; n:requires :x, :y ; n:provides :z ; :cost 1.25 .
        """,
        )
        _, result = plan(self.db, goal, [library])
        self.assertIn("unknown_aggregation", {d["reason"] for d in result["near_matches"]})
        self.load("lib", ":cost n:aggregate n:sum .")
        _, result = plan(self.db, goal, [library])
        self.assertEqual(result["status"], "selection_required")
        self.assertEqual(result["candidates"][0]["metrics"], {iri("cost").value: "3.00"})

    def test_available_output_can_complete_empty_plan_but_cannot_bypass_guarantee(self):
        goal = self.goal("n:requires :x ; n:available :x")
        graph, result = plan(self.db, goal, [])
        self.db.extend(graph)
        self.assertEqual(run(self.db, result["plan_graph"], iri("run"))["status"], "completed")
        self.load("goal", ":g n:hardConstraint :verified .")
        _, report = plan(self.db, goal, [])
        self.assertEqual(report["status"], "blocked")

    def test_available_and_unreachable_check_cannot_bypass_runtime_acceptance(self):
        goal = self.goal("n:available :x ; n:requires :x ; n:requiresCheck :verify")
        library = self.load(
            "lib",
            """:c a n:Component ; n:entry :done ; n:provides :x .
            :done a n:Final . :verify a n:Check ; n:guardKey "ok" ; n:equals true ; n:next :done .
        """,
        )
        _, result = plan(self.db, goal, [library])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("unreachable_check", {r["reason"] for r in result["near_matches"]})
        self.load("lib", ":checked a n:Component ; n:entry :verify ; n:provides :x .")
        graph, result = plan(self.db, goal, [library])
        self.db.extend(graph)
        self.assertEqual(
            run(self.db, result["plan_graph"], iri("run"), inputs={"ok": False})["status"],
            "rejected",
        )

    def test_two_arguments_may_share_information_but_not_one_physical_supply(self):
        goal = self.goal("n:requires :result ; n:available :sample ; n:availablePort :given")
        self.load("goal", ':given n:concept :sample ; n:portName "given" .')
        lib = self.load(
            "lib",
            """
            :c a n:Component ; n:requires :sample ; n:provides :result ; n:entry :e ;
               n:inputPort [ n:concept :sample ; n:portName "left" ],
                           [ n:concept :sample ; n:portName "right" ] .
            :e a n:Final .
        """,
        )
        for mode, expected in [
            ("information", "ready"),
            ("exclusive", "blocked"),
            ("consumable", "blocked"),
        ]:
            with self.subTest(mode=mode):
                q = Quad(iri("given"), n("resource"), Literal(mode), goal)
                self.db.add(q)
                _, report = plan(self.db, goal, [lib])
                self.assertEqual(report["status"], expected)
                if mode == "information":
                    self.assertEqual(
                        report["candidates"][0]["steps"][0]["input_keys"],
                        {"left": iri("sample").value, "right": iri("sample").value},
                    )
                else:
                    self.assertTrue(
                        {"resource_consumed", "resource_alias"}
                        & {d["reason"] for d in report["near_matches"]}
                    )
                self.db.remove(q)

    def test_physical_identities_follow_subtypes_and_aliases_across_sequential_calls(self):
        goal = self.goal("n:requires :answer ; n:available :left, :right ; n:availablePort :a, :b")
        self.load(
            "goal",
            """
            :a n:concept :left ; n:portName "a" ; n:subjectInstance :single .
            :b n:concept :right ; n:portName "b" ; n:subjectInstance :single .
        """,
        )
        lib = self.load(
            "lib",
            """
            :left rdfs:subClassOf :input .
            :first a n:Component ; n:requires :input ; n:provides :reading ; n:entry :e .
            :second a n:Component ; n:requires :reading, :right ; n:provides :answer ; n:entry :e .
            :e a n:Final .
        """,
        )
        for mode in ("exclusive", "consumable"):
            for p in ("a", "b"):
                self.db.add(Quad(iri(p), n("resource"), n(mode), goal))
            _, report = plan(self.db, goal, [lib])
            if mode == "exclusive":
                self.assertEqual(report["status"], "ready")
            else:
                self.assertEqual(report["status"], "blocked")
                (conflict,) = (
                    d for d in report["near_matches"] if d["reason"] == "resource_consumed"
                )
                self.assertEqual(conflict["material"], iri("single").value)
                self.assertEqual(conflict["first_use"]["consumer"], iri("first").value)
                self.assertEqual(conflict["consumer"], iri("second").value)
            for p in ("a", "b"):
                self.db.remove(Quad(iri(p), n("resource"), n(mode), goal))
        for p in ("a", "b"):
            self.db.add(Quad(iri(p), n("resource"), n("consumable"), goal))
        self.db.remove(Quad(iri("b"), n("subjectInstance"), iri("single"), goal))
        self.db.add(Quad(iri("b"), n("subjectInstance"), iri("another"), goal))
        self.assertEqual(plan(self.db, goal, [lib])[1]["status"], "ready")

    def test_consumed_input_cannot_be_delivered_again_but_can_be_replenished(self):
        goal = self.goal(
            "n:requires :answer, :sample ; n:available :sample ; n:availablePort :given"
        )
        self.load("goal", ':given n:concept :sample ; n:portName "x" ; n:resource "consumable" .')
        lib = self.load(
            "lib",
            ":test a n:Component ; n:requires :sample ; n:provides :answer ; n:entry :e . :e a n:Final .",
        )
        self.assertEqual(plan(self.db, goal, [lib])[1]["status"], "blocked")
        self.load(
            "lib",
            """:supply a n:Component ; n:requires :answer ; n:provides :sample ; n:entry :e ;
                    n:outputPort [n:concept :sample ; n:portName "fresh" ; n:resource "consumable"] .""",
        )
        _, ready = plan(self.db, goal, [lib])
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(
            [s["component"] for s in ready["candidates"][0]["steps"]],
            [iri("test").value, iri("supply").value],
        )

    def test_budget_is_global_and_partial_candidates_never_become_an_executable_plan(self):
        goal = self.goal("n:requires :report")
        lib = self.load(
            "lib",
            """
            :a a n:Component ; n:provides :report ; n:entry :one .
            :b a n:Component ; n:provides :report ; n:entry :two .
        """,
        )
        full, report = plan(self.db, goal, [lib])
        candidate = report["candidates"][0]["id"]
        for budget, count in ((1, 0), (4, 1)):
            graph, partial = plan(self.db, goal, [lib], choice=candidate, search_budget=budget)
            self.assertEqual((partial["status"], partial["selected"]), ("unknown", None))
            self.assertEqual(len(partial["candidates"]), count)
            self.assertEqual(partial["explored"], budget)
            reasons = {x["reason"] for x in partial["near_matches"]}
            self.assertIn("search_budget_exhausted", reasons)
            self.assertNotIn("unsatisfied_goal", reasons)
            self.assertNotIn("invalid_selection", reasons)
            self.assertFalse(any(q.predicate == n("entry") for q in graph))
        again, complete = plan(self.db, goal, [lib], search_budget=100)
        self.assertEqual((complete, set(again)), (report, set(full)))
        _, chosen = plan(self.db, goal, [lib], search_budget=100, choice=candidate)
        self.assertEqual(chosen["selected"], candidate)
        for invalid in (0, -1, True, 2.5):
            with self.assertRaisesRegex(ValueError, "positive integer"):
                plan(self.db, goal, [lib], search_budget=invalid)

    def test_default_budget_bounds_a_wide_pareto_frontier(self):
        from kernal.route import DEFAULT_SEARCH_BUDGET

        goal = self.goal("n:requires :report")
        lib = self.load(
            "lib",
            " ".join(
                f":p{i} a n:Component ; n:provides :report ; n:entry :e ." for i in range(150)
            ),
        )
        graph, result = plan(self.db, goal, [lib])
        self.assertEqual((result["status"], result["explored"]), ("unknown", DEFAULT_SEARCH_BUDGET))
        self.assertGreater(len(result["candidates"]), 1)
        self.assertFalse(any(q.predicate == n("entry") for q in graph))

    def test_independent_implementation_revisions_select_pin_execute_and_retry(self):
        from kernal import ontology
        from kernal.graph_workspace import publish, published

        goal = self.goal("n:requires :report")
        contract = self.load(
            "contract",
            """
            :c a n:Component ; n:version "3" ; n:scope :bench ; n:contract :promise ; n:provides :report ;
               n:outputPort [n:concept :report ; n:portName "out" ; n:valueType "integer"; n:max 2] .
        """,
        )
        blobs = {}
        versions = []
        for v in (1, 2):
            raw = f"def run(inputs, parameters):\n    return {{'out': {v}}}\n".encode()
            ref = "sha256:" + sha256(raw).hexdigest()
            blobs[ref] = raw
            versions.append(
                self.load(
                    f"v{v}",
                    f"""
                :solver a n:Implementation ; n:implements :c ; n:componentGraph :contract ;
                        n:version "{v}" ; n:entry :work{v} ; n:requiresCheck :check{v} .
                :work{v} a n:Bound ; n:source <urn:noema:blob:{ref}> ; n:next :check{v} .
                :check{v} a n:Check ; n:guardKey "out" ; n:equals {v} ; n:next :done{v} .
                :done{v} a n:Final .
            """,
                )
            )
        available = [contract, *versions]
        registry = Store()
        ontology.load(registry)
        for g in [goal, *available]:
            quads = list(self.db.quads_for_pattern(None, None, None, g))
            kind = "goal" if g == goal else "knowledge"
            publication = publish(registry, quads, kind)
            self.assertEqual(publish(registry, quads, kind), publication)
        self.assertEqual(published(registry, "knowledge"), sorted(g.value for g in available))
        self.db = registry
        _, initial = plan(self.db, goal, available)
        self.assertEqual(initial["status"], "selection_required")
        by_version = {c["steps"][0]["implementation_version"]: c for c in initial["candidates"]}
        self.assertEqual(set(by_version), {"1", "2"})
        for v, release in enumerate(versions, 1):
            selected = by_version[str(v)]["id"]
            opts = {"choice": selected, "semantic_basis": iri("basis").value}
            graph, ready = plan(self.db, goal, available, **opts)
            step = by_version[str(v)]["steps"][0]
            self.assertEqual(
                (
                    step["component"],
                    step["graph"],
                    step["implementation"],
                    step["implementation_graph"],
                ),
                tuple(x.value for x in (iri("c"), contract, iri("solver"), release)),
            )
            self.assertEqual(
                set(by_version[str(v)]["graphs"]), {goal.value, contract.value, release.value}
            )
            root = NamedNode(ready["plan_graph"])
            self.assertIn(Quad(root, n("semanticBasis"), iri("basis"), root), graph)
            self.assertTrue(any(q.predicate == n("resultBinding") for q in graph))
            self.db.extend(graph)
            outcome = run(self.db, root, iri(f"run-{v}"), load_blob=blobs.__getitem__)
            self.assertEqual(outcome["data"][iri("report").value], v)
            self.assertEqual(
                outcome, run(self.db, root, iri(f"run-{v}"), load_blob=blobs.__getitem__)
            )
            retry, retried = plan(self.db, goal, list(reversed(available)), **opts)
            self.assertEqual((set(retry), retried), (set(graph), ready))
        self.db.add(Quad(iri("g"), n("usesGraph"), versions[1], goal))
        _, pinned = plan(self.db, goal, available)
        self.assertEqual(pinned["status"], "ready")
        self.assertEqual(pinned["selected"], by_version["2"]["id"])
        _, missing = plan(self.db, goal, versions)
        self.assertIn("missing_component_revision", {d["reason"] for d in missing["near_matches"]})

    def test_external_implementation_preserves_contract_port_and_required_checks(self):
        goal = self.goal("n:requires :report ; n:scope :bench")
        contract = self.load(
            "contract",
            """
            :c a n:Component ; n:version "1"; n:scope :bench ; n:provides :report ; n:requiresCheck :ok ;
                n:outputPort [ n:concept :report ; n:portName "out" ;
                n:field [ n:pointer "/value" ; n:valueType "integer"; n:max 1 ] ] .
        """,
        )
        v1 = self.load(
            "v1",
            """
            :impl a n:Implementation ; n:implements :c ; n:componentGraph :contract ; n:version "1" ;
                  n:entry :ok ; n:scope :other .
            :ok a n:Check ; n:guardKey "valid" ; n:equals true ; n:next :end . :end a n:Final .
        """,
        )
        v2 = self.load(
            "v2",
            """
            :impl a n:Implementation ; n:implements :c ; n:componentGraph :contract ; n:version "2" ;
                  n:entry :done ; n:scope :bench .
            :done a n:Final .
        """,
        )
        _, rejected = plan(self.db, goal, [contract, v1, v2])
        self.assertEqual(rejected["status"], "blocked")
        self.assertTrue(
            {"unreachable_check", "implementation_scope_mismatch"}
            <= {d["reason"] for d in rejected["near_matches"]}
        )
        self.db.remove(Quad(iri("impl"), n("scope"), iri("other"), v1))
        self.db.add(Quad(iri("impl"), n("scope"), iri("bench"), v1))
        graph, ready = plan(self.db, goal, [contract, v1, v2])
        self.assertEqual(ready["status"], "ready")
        self.db.extend(graph)
        for value, expected in ((1, "completed"), (2, "rejected")):
            out = run(
                self.db,
                ready["plan_graph"],
                iri(f"typed{value}"),
                inputs={"valid": True, "out": {"value": value}},
            )
            self.assertEqual(out["status"], expected)

    def test_separate_entry_state_must_be_pinned_by_the_implementation(self):
        goal = self.goal("n:requires :answer ; n:usesGraph :code")
        contract = self.load("contract", ':c a n:Component ; n:version "3" ; n:provides :answer .')
        impl = self.load(
            "implementation",
            """
            :engine a :LocalSolver ; n:implements :c ; n:componentGraph :contract ;
                    n:version "1" ; n:entry :execute .
        """,
        )
        code = self.load("code", ":execute a n:Final .")
        graphs = [contract, impl, code]
        _, missing = plan(self.db, goal, graphs)
        self.assertEqual(missing["status"], "blocked")
        self.assertIn(
            "invalid_implementation_entry", {d["reason"] for d in missing["near_matches"]}
        )
        self.load("implementation", ":engine n:usesGraph :code .")
        _, ready = plan(self.db, goal, graphs)
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["candidates"][0]["steps"][0]["implementation_graph"], impl.value)

    def test_scoped_evidence_gates_planning_and_pins_the_witness(self):
        from kernal.graph_workspace import KIND, REGISTRY, fingerprint

        raw = [b'{"x":1}', b'{ "x": 1 }']
        refs = ["sha256:" + sha256(b).hexdigest() for b in raw]
        context = """
            n:component :c ; n:componentGraph :release ; n:claim :claim ; n:target "realization" ;
            n:realization "python" ; n:axis "verification" ; n:evidenceKind "test"
        """
        goal = self.goal("n:requires :answer ; n:requiresEvidence :need")
        self.load(
            "goal",
            f"""
            :need {context} ; n:minGrade 2 ; n:scope :wanted .
            :wanted a n:FixedValueScope ; n:version "1" ; n:material :requested .
            :requested n:port :p ; n:mediaType "application/json" ; n:source <urn:noema:blob:{refs[0]}> .
        """,
        )
        release = self.load(
            "release",
            f"""
            :c a n:Component ; n:version "1" ; n:provides :answer ; n:entry :done .
            :done a n:Final . :p n:portName "sample" ; n:concept :sample .
            :tested a n:FixedValueScope ; n:version "1" ; n:material :fixed .
            :fixed n:port :p ; n:mediaType "application/json" ; n:source <urn:noema:blob:{refs[1]}> .
        """,
        )
        digest = fingerprint(self.db.quads_for_pattern(None, None, None, release))
        assessment = self.load(
            "assessment",
            f"""
            :assessment n:claimJudgment :observed ; n:usesGraph :release .
            :release n:graphDigest "{digest}" .
            :observed {context} ; n:version "1" ; n:scope :tested ; n:verdict "pass" ;
                n:positive true ; n:grade 2 ; n:expectedOutcome "pass" ; n:certificate :certificate .
            :certificate n:claim :claim ; n:scope :tested .
        """,
        )
        self.db.add(Quad(assessment, KIND, Literal("assessment"), REGISTRY))
        load = dict(zip(refs, raw)).__getitem__
        for graphs, reader in [([release], load), ([release, assessment], None)]:
            graph, report = plan(self.db, goal, graphs, load_blob=reader, search_budget=1)
            self.assertEqual(report["status"], "unknown")
            self.assertEqual(report["near_matches"][0]["reason"], "evidence_not_entailed")
            self.assertEqual(report["evidence_decisions"][0]["scope"], iri("wanted").value)
            self.assertFalse(any(q.predicate == n("entry") for q in graph))
            self.assertTrue(any(q.predicate == n("limit") for q in graph))
        graph, report = plan(self.db, goal, [assessment, release], load_blob=load)
        (decision,) = report["evidence_decisions"]
        self.assertEqual(
            (report["status"], decision["status"], decision["judgment"]),
            ("ready", "pass", iri("observed").value),
        )
        root = NamedNode(report["plan_graph"])
        (node,) = (
            q.object for q in graph if q.subject == root and q.predicate == n("evidenceDecision")
        )
        for predicate, value in [
            ("requirement", "need"),
            ("requirementGraph", "goal"),
            ("assessmentGraph", "assessment"),
            ("judgment", "observed"),
            ("witness", "certificate"),
            ("scope", "wanted"),
        ]:
            self.assertIn(Quad(node, n(predicate), iri(value), root), graph)
        self.assertIn(Quad(root, n("evidenceGraph"), assessment, root), graph)
        self.assertFalse(self.db.contains_named_graph(root))
        retry, result = plan(self.db, goal, [release, assessment], load_blob=load)
        self.assertEqual((set(retry), result), (set(graph), report))
        second = Quad(iri("g"), n("requiresEvidence"), iri("unproved"), goal)
        self.db.add(second)
        _, mixed = plan(self.db, goal, [release, assessment], load_blob=load)
        self.assertEqual(mixed["status"], "unknown")
        self.assertEqual({d["status"] for d in mixed["evidence_decisions"]}, {"pass", "unknown"})
        self.db.remove(second)
        self.db.add(Quad(iri("c"), n("version"), Literal("2"), release))
        _, changed = plan(self.db, goal, [release, assessment], load_blob=load)
        self.assertEqual(changed["status"], "unknown")

    def test_evidence_requirements_must_be_named(self):
        goal = self.goal('n:requires :answer ; n:requiresEvidence "not-a-reference"')
        with self.assertRaisesRegex(ValueError, "requiresEvidence"):
            plan(self.db, goal, [])

    def test_unknown_goal_constraint_is_never_silently_ignored(self):
        goal = self.goal("n:requires :x ; n:hardConstraint [ :unimplemented 3 ]")
        with self.assertRaisesRegex(ValueError, "hardConstraint"):
            plan(self.db, goal, [])

    def test_versions_stay_in_their_own_graphs_and_explicit_pins_must_exist(self):
        goal = self.goal("n:requires :x ; n:hardConstraint :safe")
        first = self.load("v1", ":c a n:Component ; n:provides :x ; n:entry :old .")
        second = self.load(
            "v2",
            """:c a n:Component ; n:provides :x ; n:entry :new ;
            n:satisfies :safe ; n:usesGraph :support .""",
        )
        support = self.load("support", ":new a n:Final .")
        _, missing = plan(self.db, goal, [first, second])
        self.assertEqual(missing["status"], "blocked")
        graph, result = plan(self.db, goal, [first, second, support])
        (candidate,) = result["candidates"]
        self.assertEqual(set(candidate["graphs"]), {goal.value, second.value, support.value})
        self.db.extend(graph)
        self.assertEqual(
            run(self.db, result["plan_graph"], iri("run"), inputs={iri("x").value: 1})["status"],
            "completed",
        )


if __name__ == "__main__":
    unittest.main()
