"""A match is not an authorization, and an authorization is not a plan."""

from noema.route import check_plan, propose
from tests.support.planning import RouteFixture, call, iri, n
from tests.support.vocabulary import BASE, ProtocolCase, component, document


class Choices(RouteFixture):
    def test_partial_matches_do_not_create_an_entry_or_guess_a_missing_input(self):
        graph = self.load("lib", """
            :compute a n:Component ; n:requires :model ; n:provides :time ; n:entry :end .
            :end a n:Final .
            :method a n:Component ; n:provides :model .
        """)
        proposal, result = propose(self.db, self.goal("n:requires :time"), [graph])
        self.assertEqual(result["status"], "blocked")
        parts = {p["component"]: p for p in result["partial_candidates"]}
        self.assertEqual(parts[iri("compute").value]["requires"], [iri("model").value])
        method = parts[iri("method").value]
        self.assertEqual(method["matched_outputs"], [iri("model").value])
        self.assertIn("invalid_entry", [g["reason"] for g in method["gaps"]])
        self.assertTrue(any(q.predicate == n("partialCandidate") for q in proposal))
        self.assertFalse(any(q.predicate == n("entry") for q in proposal))

    def test_unique_choice_is_explicit_and_must_still_be_checked(self):
        graph = self.load("lib", """
            :a a n:Component ; n:provides :time ; n:entry :end ; :cost 1 . :end a n:Final .
        """)
        goal = self.goal("n:requires :time")
        self.assertIsNone(propose(self.db, goal, [graph])[1]["selected"])
        self.load("goal", ':g n:selection "pareto" ; n:minimize :cost .')
        proposal, result = propose(self.db, goal, [graph])
        self.assertEqual(result["selected"], result["candidates"][0]["id"])
        self.assertFalse(any(q.predicate == n("entry") for q in proposal))
        self.assertTrue(any(q.predicate == n("selected") for q in proposal))
        _, checked = check_plan(self.db, goal, [graph], candidate=[call("a", "lib")])
        self.assertEqual(checked["status"], "ready")
        self.load("lib", ':b a n:Component ; n:provides :time ; n:entry :end ; :cost 1 .')
        for options, reason in (({}, "tie"), ({"search_budget": 1}, "inconclusive"),
                                ({"semantic_unknown": True}, "inconclusive")):
            with self.subTest(options=options):
                _, result = propose(self.db, goal, [graph], **options)
                self.assertIsNone(result["selected"])
                self.assertEqual(result["selection"]["reason"], reason)

    def test_unknown_cost_is_not_an_implicit_penalty(self):
        graph = self.load("lib", """
            :a a n:Component ; :cost 1 ; n:provides :time ; n:entry :end . :end a n:Final .
            :b a n:Component ; :cost 2 ; n:provides :time ; n:entry :end .
        """)
        goal = self.goal('n:requires :time ; n:minimize :cost ; n:selection "pareto"')
        _, report = propose(self.db, goal, [graph], max_calls=1)
        self.assertEqual(report["selected"], report["candidates"][0]["id"])
        self.load("lib", ":cheap a n:Component ; n:provides :time ; n:entry :end .")
        _, report = propose(self.db, goal, [graph], max_calls=1)
        self.assertIsNone(report["selected"])
        self.assertEqual(report["selection"]["reason"], "inconclusive")

    def test_packaging_does_not_rank_alternatives(self):
        graph = self.load("lib", """
            :a a n:Component ; n:provides :raw ; n:entry :end . :end a n:Final .
            :b a n:Component ; n:provides :time ; n:requires :raw ; n:entry :end .
            :c a n:Component ; n:provides :time ; n:entry :end .
            :d a n:Component ; n:provides :side ; n:entry :end .
        """)
        goal = self.goal('n:requires :time')
        _, result = propose(self.db, goal, [graph])
        self.assertEqual(sorted(len(r["calls"]) for r in result["candidates"]), [1, 2])
        self.assertIsNone(result["selected"])
        self.load("goal", ':g n:selection "fewest_calls" .')
        with self.assertRaises(ValueError):
            propose(self.db, goal, [graph])

    def test_conversion_is_an_explicit_component_not_an_inferred_unit(self):
        goal = self.goal('''n:requires :duration ; n:available :raw ; n:availablePort :point .
            :point n:concept :raw ; n:portName "v" ; n:unitCode "km/h" ; n:role :measured''')
        lib = self.load("lib", '''
            :travel a n:Component ; n:entry :end ; n:requires :speed ; n:provides :duration ;
                n:inputPort [ n:concept :speed ; n:portName "speed" ; n:unitCode "m/s" ; n:role :measured ] .
            :end a n:Final .
        ''')
        self.assertEqual(propose(self.db, goal, [lib])[1]["status"], "blocked")
        self.load("lib", '''
            :convert a n:Component ; n:entry :end ; n:requires :raw ; n:provides :speed ;
              n:inputPort [ n:concept :raw ; n:portName "kmh" ; n:unitCode "km/h" ; n:role :measured ] ;
              n:outputPort [ n:concept :speed ; n:portName "mps" ; n:unitCode "m/s" ; n:role :measured ] .
        ''')
        _, proposal = propose(self.db, goal, [lib])
        self.assertEqual(proposal["candidates"][0]["calls"], [call("convert", "lib"), call("travel", "lib")])
        limit = self.load("limit", '''
            :other a n:Goal ; n:requires :duration ; n:available :raw ; n:availablePort :limit .
            :limit n:concept :raw ; n:portName "v" ; n:unitCode "km/h" ; n:role :speedLimit .
        ''')
        self.assertEqual(propose(self.db, limit, [lib])[1]["status"], "blocked")


class DraftTests(ProtocolCase):
    def test_metric_selection_has_to_be_defined_and_consistent(self):
        request = {"goal": BASE + "project", "requires": [BASE + "Report"]}
        for settings in ({"selection": "pareto"},
                         {"selection": "fewest_calls", "minimize": [BASE + "cost"]},
                         {"maximize": [BASE + "cost"], "minimize": [BASE + "cost"]}):
            self.assertIn("error", self.request("draft-goal", **request, **settings))
        draft = self.result("draft-goal", **request, selection="pareto", minimize=[BASE + "cost"])
        self.assertEqual(draft["document"]["@graph"][0]["minimize"], [{"@id": BASE + "cost"}])

    def test_draft_uses_supplied_values_and_never_copies_the_consumers_assumptions(self):
        published = self.publish(component("meter", properties='''
            :meter n:requires :Packet ; n:inputPort :input ; n:outputPort :output .
            :input a n:Port ; n:portName "input" ; n:concept :Packet ; n:valueType "object" ; n:encoding "json" .
            :output a n:Port ; n:portName "result" ; n:concept :Report .
            :loose a n:Port ; n:portName "other" ; n:concept :Packet .
        '''))
        card, = self.result("discover", output=BASE + "Report")["candidates"]
        self.assertEqual(card["ports"]["input"][0]["facets"][""]["encoding"], "json")
        self.assertIn("no_claim_assessment", card["gaps"])
        params = {"goal": BASE + "project", "requires": [{"graph": published["graph"], "port": BASE + "output"}]}
        for name in ("input", "loose"):
            bad = self.request("draft-goal", **params, available=[{"graph": published["graph"], "port": BASE + name}])
            self.assertIn("error", bad)
        draft = self.result("draft-goal", **params, available=[{"concept": BASE + "Packet", "value": {"v": 72}}])
        self.assertNotIn(params["goal"], self.result("inspect")["graphs"])
        self.assertEqual(draft["inputs"], {BASE + "Packet": {"v": 72}})
        self.assertNotIn("unitCode", str(draft["document"]))
        goal = self.publish(draft["document"], "goal")["graph"]
        self.assertEqual(self.checked(goal=goal)["status"], "ready")

    def test_model_port_is_pinned_not_invented(self):
        model = self.publish(document(BASE + "sensor", '''
            :speed a n:Port ; n:concept :Speed ; n:portName "v" ; n:unitCode "m/s" .
        '''), "model")["graph"]
        supplied = [{"graph": model, "port": BASE + "speed"}]
        draft = self.result("draft-goal", goal=BASE + "goal", requires=[BASE + "Report"], available=supplied)
        self.assertEqual(draft["missing_values"], [BASE + "Speed"])
        self.assertEqual(draft["document"]["@graph"][0]["usesGraph"], [{"@id": model}])
        self.assertIn("error", self.request("draft-goal", goal=BASE + "goal", requires=[BASE + "Report"],
                                            available=supplied * 2))
