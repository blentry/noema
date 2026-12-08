"""Persisted microstep budgets, handoff receipts, and replay across public requests."""

from tests.vocabulary_fixtures import BASE, ProtocolCase, component


class ProjectRecoveryTests(ProtocolCase):
    def test_deferred_answer_and_budget_extension_reuse_the_same_execution(self):
        self.publish(
            component(
                "external",
                properties=""":external n:outputPort [ a n:Port ; n:portName "measurement" ; n:concept :Report ] .""",
                states=""":external-entry-1 a n:Step ; n:next :ask .
            :ask a n:External ; n:resultKey "measurement" ; n:next :check .
            :check a n:Check ; n:guardKey "measurement" ; n:equals 7 ; n:next :done .
            :done a n:Final .""",
            )
        )
        plan = self.result("plan", goal=self.goal("n:requires :Report ; n:requiresCheck :check"))[
            "plan_graph"
        ]
        job = {"execution": BASE + "job", "plan": plan}
        self.assertIn("error", self.request("resume", **job))
        paused = self.result("run", max_steps=1, **job)
        self.assertEqual((paused["status"], paused["steps"]), ("limit", 1))
        waiting = self.result("resume", max_steps=5, **job)
        self.assertEqual(waiting["status"], "waiting")
        self.assertEqual(self.result("resume", **job), waiting)
        wrong = self.request("resume", answer={"request": BASE + "unrelated", "value": 7}, **job)
        self.assertIn("error", wrong)
        answer = {"request": waiting["request"], "value": 7}
        done = self.result("resume", answer=answer, **job)
        self.assertEqual(
            (done["status"], done["accepted"], done["data"][BASE + "Report"]),
            ("completed", True, 7),
        )
        self.assertEqual(self.result("resume", answer=answer, **job), done)
        conflict = self.request("resume", **job, answer=dict(answer, value=6))
        self.assertIn("error", conflict)
        self.assertTrue(
            self.ask(
                job["execution"],
                f"<{waiting['request']}> a n:Handoff ; n:answerValue '7'^^rdf:JSON .",
            )
        )
