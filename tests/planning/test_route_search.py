"""Graph-level route tests."""

from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad

from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri, n


class RouteTests(RouteFixture):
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
        graph, result = propose(self.db, goal, [library])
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
        self.load(
            "lib",
            ":ok a n:Component ; n:provides :b ; n:satisfies :safe ; n:entry :end . :end a n:Final . :use1 a n:Final .",
        )
        _, result = propose(self.db, goal, [library])
        self.assertEqual(result["status"], "proposed")

    def test_shared_prerequisite_runs_once_for_multiple_goal_outputs(self):
        goal = self.goal("n:requires :x, :y")
        library = self.load(
            "lib",
            """
            :p a n:Component ; n:provides :a, :b ; n:entry :p1 .
            :x1 a n:Component ; n:provides :x ; n:requires :a ; n:entry :x2 . :x2 a n:Final . :p1 a n:Final . :y2 a n:Final .
            :y1 a n:Component ; n:provides :y ; n:requires :b ; n:entry :y2 .
        """,
        )
        _, result = propose(self.db, goal, [library])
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
            :e a n:Component ; n:provides :answer ; n:entry :E ; :quality 30 . :A a n:Final . :B a n:Final . :C a n:Final . :D a n:Final . :E a n:Final .
        """,
        )
        graph, report = propose(self.db, goal, [library])
        self.assertEqual(report["status"], "proposed")
        self.assertFalse(any(q.predicate == n("entry") for q in graph))
        choices = {c["steps"][0]["component"]: c for c in report["candidates"]}
        self.assertEqual(set(choices), {iri("a").value, iri("b").value})
        self.assertEqual(
            {d["reason"] for d in report["near_matches"]},
            {"constraint_violation", "missing_or_ambiguous_metric"},
        )
        selected = choices[iri("b").value]
        graph, result = check_plan(
            self.db, goal, [library], candidate=selected["calls"], optimality=True
        )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["selected"], selected["id"])
        self.assertTrue(any(q.predicate == n("invokes") and q.object == iri("b") for q in graph))
        dominated = [call("c", "lib")]
        self.assertEqual(
            check_plan(self.db, goal, [library], candidate=dominated)[1]["status"], "ready"
        )
        _, rejected = check_plan(self.db, goal, [library], candidate=dominated, optimality=True)
        self.assertIn("dominated_candidate", {r["reason"] for r in rejected["near_matches"]})

    def test_route_bound_counts_shared_step_once_and_fails_closed_without_aggregation(self):
        goal = self.goal(
            "n:requires :z ; n:hardConstraint [ n:metric :cost ; n:max 3.0 ] ; n:minimize :cost"
        )
        library = self.load(
            "lib",
            """
            :one a n:Component ; n:entry :e ; n:provides :x, :y ; :cost 1.75 .
            :two a n:Component ; n:entry :f ; n:requires :x, :y ; n:provides :z ; :cost 1.25 . :e a n:Final . :f a n:Final .
        """,
        )
        _, result = propose(self.db, goal, [library])
        self.assertIn("unknown_aggregation", {d["reason"] for d in result["near_matches"]})
        self.load("lib", ":cost n:aggregate n:sum .")
        _, result = propose(self.db, goal, [library])
        self.assertEqual(result["status"], "proposed")
        self.assertEqual(result["candidates"][0]["metrics"], {iri("cost").value: "3.00"})

    def test_available_output_can_complete_empty_plan_but_cannot_bypass_guarantee(self):
        goal = self.goal("n:requires :x ; n:available :x")
        graph, result = check_plan(self.db, goal, [], candidate=[])
        self.db.extend(graph)
        self.assertEqual(run(self.db, result["plan_graph"], iri("run"))["status"], "completed")
        self.load("goal", ":g n:hardConstraint :verified .")
        _, report = check_plan(self.db, goal, [], candidate=[])
        self.assertEqual(report["status"], "blocked")

    def test_available_and_unreachable_check_cannot_bypass_runtime_acceptance(self):
        goal = self.goal("n:available :x ; n:requires :x ; n:requiresCheck :verify")
        library = self.load(
            "lib",
            """:c a n:Component ; n:entry :done ; n:provides :x .
            :done a n:Final . :verify a n:Check ; n:guardKey "ok" ; n:equals true ; n:next :done .
        """,
        )
        _, result = propose(self.db, goal, [library])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("unreachable_check", {r["reason"] for r in result["near_matches"]})
        self.load("lib", ":checked a n:Component ; n:entry :verify ; n:provides :x .")
        graph, result = check_plan(self.db, goal, [library], candidate=[call("checked", "lib")])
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
                _, report = check_plan(self.db, goal, [lib], candidate=[call("c", "lib")])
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
            _, report = check_plan(
                self.db, goal, [lib], candidate=[call("first", "lib"), call("second", "lib")]
            )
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
        self.assertEqual(
            check_plan(
                self.db, goal, [lib], candidate=[call("first", "lib"), call("second", "lib")]
            )[1]["status"],
            "ready",
        )

    def test_consumed_input_cannot_be_delivered_again_but_can_be_replenished(self):
        goal = self.goal(
            "n:requires :answer, :sample ; n:available :sample ; n:availablePort :given"
        )
        self.load("goal", ':given n:concept :sample ; n:portName "x" ; n:resource "consumable" .')
        lib = self.load(
            "lib",
            ":test a n:Component ; n:requires :sample ; n:provides :answer ; n:entry :e . :e a n:Final .",
        )
        self.assertEqual(propose(self.db, goal, [lib])[1]["status"], "blocked")
        self.load(
            "lib",
            """:supply a n:Component ; n:requires :answer ; n:provides :sample ; n:entry :e ;
                    n:outputPort [n:concept :sample ; n:portName "fresh" ; n:resource "consumable"] .""",
        )
        _, ready = propose(self.db, goal, [lib])
        self.assertEqual(ready["status"], "proposed")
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
            :b a n:Component ; n:provides :report ; n:entry :two . :one a n:Final . :two a n:Final .
        """,
        )
        full, report = propose(self.db, goal, [lib])
        candidate = report["candidates"][0]["id"]
        for budget, count in ((1, 0), (4, 1)):
            graph, partial = propose(self.db, goal, [lib], search_budget=budget)
            self.assertEqual((partial["status"], partial["selected"]), ("unknown", None))
            self.assertEqual(len(partial["candidates"]), count)
            self.assertEqual(partial["explored"], budget)
            reasons = {x["reason"] for x in partial["near_matches"]}
            self.assertIn("search_budget_exhausted", reasons)
            self.assertNotIn("unsatisfied_goal", reasons)
            self.assertNotIn("invalid_selection", reasons)
            self.assertFalse(any(q.predicate == n("entry") for q in graph))
        again, complete = propose(self.db, goal, [lib], search_budget=100)
        self.assertEqual((complete, set(again)), (report, set(full)))
        _, chosen = check_plan(
            self.db,
            goal,
            [lib],
            search_budget=100,
            candidate=report["candidates"][0]["calls"],
            optimality=True,
        )
        self.assertEqual(chosen["selected"], candidate)
        for invalid in (0, -1, True, 2.5):
            with self.assertRaisesRegex(ValueError, "positive integer"):
                propose(self.db, goal, [lib], search_budget=invalid)

    def test_default_budget_bounds_a_wide_pareto_frontier(self):
        from noema.route import DEFAULT_SEARCH_BUDGET

        goal = self.goal("n:requires :report")
        lib = self.load(
            "lib",
            " ".join(
                f":p{i} a n:Component ; n:provides :report ; n:entry :e . :e a n:Final ."
                for i in range(150)
            ),
        )
        graph, result = propose(self.db, goal, [lib])
        self.assertEqual((result["status"], result["explored"]), ("unknown", DEFAULT_SEARCH_BUDGET))
        self.assertGreater(len(result["candidates"]), 1)
        self.assertFalse(any(q.predicate == n("entry") for q in graph))

    def test_repeated_calls_bind_their_own_keys_and_obey_the_call_limit(self):
        goal = self.goal("n:available :seed ; n:requires :answer")
        raw = b"def run(inputs, parameters): return {'out': inputs['in'] + 1}"
        digest = "sha256:" + sha256(raw).hexdigest()
        release = self.load(
            "release",
            f"""
            :answer rdfs:subClassOf :seed .
            :step a n:Component ; n:requires :seed ; n:provides :answer ; n:entry :execute ;
                n:inputPort [ n:concept :seed ; n:portName "in" ] ;
                n:outputPort [ n:concept :answer ; n:portName "out" ] .
            :execute a n:Bound ; n:source <urn:noema:blob:{digest}> ; n:next :done .
            :done a n:Final .
        """,
        )
        first = call("step", "release") | {
            "inputs": {"in": iri("seed").value},
            "outputs": {"out": iri("intermediate").value},
        }
        second = call("step", "release") | {"inputs": {"in": iri("intermediate").value}}
        plan, checked = check_plan(self.db, goal, [release], candidate=[first, second], max_calls=2)
        self.assertEqual(checked["status"], "ready", checked)
        (route,) = checked["candidates"]
        self.assertEqual(route["calls"], [first, second])
        self.assertEqual(route["steps"][1]["inputs"][0]["position"], 0)
        self.assertEqual(route["steps"][1]["inputs"][0]["actual"], iri("answer").value)
        self.assertEqual(route["outputs"][0]["position"], 1)
        root = NamedNode(checked["plan_graph"])
        self.assertIn(Quad(root, n("maxCalls"), Literal(2), root), plan)
        self.db.extend(plan)
        execution = run(
            self.db,
            root,
            iri("repeated"),
            inputs={iri("seed").value: 7},
            load_blob={digest: raw}.__getitem__,
        )
        self.assertEqual(execution["data"][iri("intermediate").value], 8)
        self.assertEqual(execution["data"][iri("answer").value], 9)

        for candidate, maximum, reason in (
            ([first, second], 1, "route_length_exceeded"),
            ([second, first], 2, "interface_mismatch"),
            (
                [first | {"outputs": {"unknown": iri("intermediate").value}}],
                2,
                "unknown_port_binding",
            ),
        ):
            with self.subTest(candidate=candidate, maximum=maximum):
                graph, result = check_plan(
                    self.db, goal, [release], candidate=candidate, max_calls=maximum
                )
                self.assertEqual(result["status"], "blocked", result)
                self.assertIn(reason, {row["reason"] for row in result["near_matches"]})
                self.assertFalse(any(q.predicate == n("entry") for q in graph))

    def test_proposal_can_replenish_a_consumed_supply_with_a_repeated_call(self):
        goal = self.goal("n:requires :answer")
        revision = self.load(
            "revision",
            """
            :supply a n:Component ; n:provides :sample ; n:entry :done ;
                n:outputPort [ n:concept :sample ; n:portName "sample" ;
                               n:resource "consumable" ] .
            :prepare a n:Component ; n:requires :sample ; n:provides :prepared ; n:entry :done .
            :finish a n:Component ; n:requires :prepared, :sample ;
                n:provides :answer ; n:entry :done .
            :done a n:Final .
        """,
        )
        _, short = propose(self.db, goal, [revision], max_calls=3)
        self.assertEqual(short["status"], "blocked", short)
        _, long = propose(self.db, goal, [revision], max_calls=4)
        self.assertEqual(long["status"], "proposed", long)
        (candidate,) = long["candidates"]
        calls = [call(name, "revision") for name in ("supply", "prepare", "supply", "finish")]
        self.assertEqual(candidate["calls"], calls)
        self.assertEqual(candidate["steps"][1]["inputs"][0]["position"], 0)
        replenished = next(
            w for w in candidate["steps"][3]["inputs"] if w["required"] == iri("sample").value
        )
        self.assertEqual(replenished["position"], 2)
        self.assertNotEqual(replenished["material"], candidate["steps"][1]["inputs"][0]["material"])
        for invalid in (0, -1, True, 1.5):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "max_calls"):
                propose(self.db, goal, [revision], max_calls=invalid)

    def test_missing_comparison_metric_does_not_block_a_feasible_route(self):
        goal = self.goal("n:requires :answer ; n:minimize :cost")
        revision = self.load(
            "revision",
            """
            :unknown a n:Component ; n:provides :answer ; n:entry :done .
            :measured a n:Component ; n:provides :answer ; n:entry :done ; :cost 2 .
            :expensive a n:Component ; n:provides :answer ; n:entry :done ; :cost 5 .
            :done a n:Final .
        """,
        )
        for name, expected in (
            ("unknown", "unknown"),
            ("measured", "unknown"),
            ("expensive", "dominated"),
        ):
            with self.subTest(name=name):
                graph, result = check_plan(
                    self.db,
                    goal,
                    [revision],
                    max_calls=1,
                    candidate=[call(name, "revision")],
                    optimality=True,
                )
                self.assertEqual(
                    (result["status"], result["optimality_status"]), ("ready", expected), result
                )
                root = NamedNode(result["plan_graph"])
                self.assertIn(Quad(root, n("optimalityStatus"), n(expected), root), graph)
                self.assertTrue(any(q.subject == root and q.predicate == n("entry") for q in graph))

        self.load("goal", ":g n:hardConstraint [ n:metric :cost ; n:max 5 ] .")
        _, bounded = check_plan(
            self.db, goal, [revision], max_calls=1, candidate=[call("unknown", "revision")]
        )
        self.assertEqual(bounded["status"], "blocked", bounded)
        only_measured = self.load(
            "measured-only",
            """
            :one a n:Component ; n:provides :answer ; n:entry :done ; :cost 2 .
            :done a n:Final .
        """,
        )
        _, proven = check_plan(
            self.db,
            goal,
            [only_measured],
            max_calls=1,
            candidate=[call("one", "measured-only")],
            optimality=True,
        )
        self.assertEqual(
            (proven["status"], proven["optimality_status"]), ("ready", "non_dominated"), proven
        )

    def test_position_search_finds_the_cheaper_point_and_difference_route(self):
        goal = self.goal("n:requires :answer ; n:minimize :cost")
        revision = self.load(
            "revision",
            """
            :cost n:aggregate n:sum .
            :direct a n:Component ; n:provides :answer ; n:entry :done ; :cost 5 .
            :point a n:Component ; n:provides :temperature ; n:entry :done ; :cost 1 ;
                n:outputPort [ n:concept :temperature ; n:role "point" ; n:portName "value" ] .
            :delta a n:Component ; n:provides :temperature ; n:entry :done ; :cost 1 ;
                n:outputPort [ n:concept :temperature ; n:role "difference" ; n:portName "value" ] .
            :combine a n:Component ; n:requires :temperature ; n:provides :answer ;
                n:entry :done ; :cost 1 ;
                n:inputPort [ n:concept :temperature ; n:role "point" ; n:portName "p" ],
                            [ n:concept :temperature ; n:role "difference" ; n:portName "d" ] .
            :done a n:Final .
        """,
        )
        _, result = check_plan(
            self.db,
            goal,
            [revision],
            candidate=[call("direct", "revision")],
            max_calls=3,
            optimality=True,
        )
        self.assertEqual((result["status"], result["optimality_status"]), ("ready", "dominated"))
        _, proposal = propose(self.db, goal, [revision], max_calls=3)
        best = proposal["candidates"][0]
        self.assertEqual(best["metrics"], {iri("cost").value: "3"})
        self.assertEqual(len(set(best["steps"][-1]["input_keys"].values())), 2)
        _, checked = check_plan(self.db, goal, [revision], candidate=best["calls"])
        self.assertEqual(checked["selected"], best["id"])

        _, aliased = check_plan(
            self.db,
            goal,
            [revision],
            max_calls=3,
            candidate=[
                call("point", "revision") | {"outputs": {"value": iri("p").value}},
                call("delta", "revision"),
                call("combine", "revision"),
            ],
        )
        self.assertEqual(aliased["status"], "ready", aliased)
        self.assertEqual(aliased["candidates"][0]["metrics"], {iri("cost").value: "3"})
