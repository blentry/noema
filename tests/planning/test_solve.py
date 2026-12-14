"""Requirements may share inputs without identifying distinct events or alternatives."""

import json

from noema.route import check_plan, propose
from noema.requirements import common_work
from tests.support.planning import RouteFixture, call


class SolveTests(RouteFixture):
    def test_common_work_follows_dependencies_across_orderings(self):
        goal = self.goal("n:available :x ; n:requires :result")
        library = self.load(
            "lib",
            """
            :a a n:Component ; n:requires :x ; n:provides :first ; n:entry :e .
            :b a n:Component ; n:requires :x ; n:provides :second ; n:entry :e .
            :u a n:Component ; n:requires :first, :second ; n:provides :result ; n:entry :e .
            :v a n:Component ; n:requires :first, :second ; n:provides :result ; n:entry :e .
            :e a n:Final .
        """,
        )
        candidates = []
        for order in ("abu", "bav"):
            calls = [call(c, "lib") for c in order]
            _, result = check_plan(self.db, goal, [library], candidate=calls)
            candidates.extend(result["candidates"])
        calls, boundary = common_work(candidates)
        self.assertEqual(calls, [call("a", "lib"), call("b", "lib")])
        self.assertEqual(len(boundary), 2)

    def test_named_occurrences_are_injective_even_for_identical_calls(self):
        graph = self.load(
            "lib",
            ":meter a n:Component ; n:entry :read ; n:requires :sample ; n:provides :reading . :read a n:Final .",
        )
        method = call("meter", "lib")
        activities = [dict(name="urn:test:" + name, **method) for name in ("first", "second")]
        literal = json.dumps(json.dumps(activities))
        goal = self.goal(
            f"n:available :sample ; n:activities {literal}^^<http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON>"
        )
        self.assertEqual(
            check_plan(self.db, goal, [graph], candidate=[method])[1]["status"], "blocked"
        )
        for action, opts in ((check_plan, {"candidate": [method, method]}), (propose, {})):
            _, result = action(self.db, goal, [graph], **opts)
            (route,) = result["candidates"]
            self.assertEqual([q["position"] for q in route["inquiry"]["activities"]], [0, 1])

    def test_related_methods_can_be_enumerated_without_scoring_empty_metrics(self):
        goal = self.goal("n:available :x0 ; n:requires :x3")
        graph = self.load(
            "lib",
            " ".join(
                f":c{i}_{j} a n:Component ; n:requires :x{i} ; n:provides :x{i + 1} ; n:entry :e{i}_{j} . :e{i}_{j} a n:Final ."
                for i in range(3)
                for j in range(5)
            ),
        )
        _, result = propose(self.db, goal, [graph])
        self.assertEqual(result["status"], "proposed")
        self.assertEqual(len(result["candidates"]), 125)
        self.assertTrue(result["coverage"]["complete"])
        _, any_result = propose(self.db, goal, [graph], search="any")
        self.assertEqual(len(any_result["candidates"]), 1)
        self.assertFalse(any_result["coverage"]["complete"])
        self.assertLess(any_result["explored"], result["explored"])
