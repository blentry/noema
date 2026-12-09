"""Persisted plans carry their witnesses and enforce the public selection boundary."""

from tests.vocabulary_fixtures import BASE, ProtocolCase, component


class ComponentPlanning(ProtocolCase):
    def test_only_an_explicit_feasible_choice_can_run(self):
        for name, cost, accuracy in [
            ("fast", 1, 2),
            ("exact", 3, 5),
            ("dominated", 4, 4),
            ("over", 9, 20),
        ]:
            self.publish(
                self.constant_component(
                    name, accuracy, properties=f":{name} :cost {cost} ; :accuracy {accuracy} ."
                )
            )
        goal = self.goal(
            "n:requires :Report ; n:minimize :cost ; n:maximize :accuracy ; "
            "n:hardConstraint [ n:metric :cost ; n:max 4 ]"
        )
        pending = self.result("propose", goal=goal)
        self.assertEqual(pending["status"], "proposed")
        choices = {c["steps"][0]["component"]: c for c in pending["candidates"]}
        self.assertEqual(set(choices), {BASE + "fast", BASE + "exact"})
        self.assertTrue(
            self.ask(
                pending["proposal_graph"], "?plan n:nearMatch [ n:reason 'constraint_violation' ] ."
            )
        )
        refused = self.request("run", plan=pending["proposal_graph"], execution=BASE + "attempt")
        self.assertIn("error", refused)
        self.assertNotIn(BASE + "attempt", self.result("inspect")["graphs"])
        invalid = self.result(
            "check-plan",
            goal=goal,
            candidate=[{"component": BASE + "over", "graph": BASE + "over/v1"}],
        )
        self.assertNotEqual(invalid["status"], "ready")
        choice = choices[BASE + "exact"]
        ready = self.result("check-plan", goal=goal, candidate=choice["calls"])
        self.assertEqual((ready["status"], ready["selected"]), ("ready", choice["id"]))
        self.assertEqual(
            self.result("check-plan", goal=goal, candidate=choice["calls"])["plan_graph"],
            ready["plan_graph"],
        )
        self.assertTrue(
            self.ask(
                ready["plan_graph"],
                f"?plan n:selected <{choice['id']}> ; n:usesGraph <{goal}>, <{BASE}exact/v1> .",
            )
        )
        executed = self.result("run", plan=ready["plan_graph"], execution=BASE + "attempt")
        self.assertEqual((executed["status"], executed["data"][BASE + "Report"]), ("completed", 5))

    def test_an_upstream_promise_cannot_be_invented_by_the_consumer(self):
        self.publish(component("source", provides=":Sample"))
        self.publish(
            component("reader", properties=":reader n:requires :Sample ; n:satisfies :calibrated .")
        )
        goal = self.goal("n:requires :Report ; n:hardConstraint :calibrated")
        result = self.result("propose", goal=goal)
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(
            any(
                r.get("component") == BASE + "source" and r.get("constraint") == BASE + "calibrated"
                for r in result["near_matches"]
            )
        )
        self.publish(
            component(
                "calibrated-source",
                provides=":Sample",
                properties=":calibrated-source n:satisfies :calibrated .",
            )
        )
        ready = self.checked(goal=goal)
        (route,) = ready["candidates"]
        self.assertEqual(
            [s["component"] for s in route["steps"]], [BASE + "calibrated-source", BASE + "reader"]
        )
        self.assertTrue(self.ask(result["proposal_graph"], "?plan n:status n:blocked ."))
