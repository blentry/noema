"""Persisted microstep budgets, handoff receipts, and replay across public requests."""

from tests.support.vocabulary import BASE, ProtocolCase, component


class ProjectRecoveryTests(ProtocolCase):
    def test_deferred_answer_and_budget_extension_reuse_the_same_execution(self):
        self.publish(
            component(
                "external",
                properties=""":external n:outputPort :measurementPort .
            :measurementPort a n:Port ; n:portName "measurement" ; n:concept :Report .""",
                states=""":external-entry-1 a n:Step ; n:next :ask .
            :ask a n:External ; n:question "What was measured?" ; n:answerPort :measurementPort ;
                n:respondentRole "author" ; n:acceptanceBasis "Read the log" ; n:onUnable "reject" ;
                n:resultKey "measurement" ; n:next :check .
            :check a n:Check ; n:guardKey "measurement" ; n:equals 7 ; n:next :done .
            :done a n:Final .""",
            )
        )
        plan = self.checked(goal=self.goal("n:requires :Report ; n:requiresCheck :check"))[
            "plan_graph"
        ]
        job = {"execution": BASE + "job", "plan": plan}
        self.assertIn("error", self.request("resume", **job))
        paused = self.result("run", max_steps=1, **job)
        self.assertEqual((paused["status"], paused["steps"]), ("limit", 1))
        waiting = self.result("resume", max_steps=5, **job)
        self.assertEqual(waiting["status"], "waiting")
        self.assertEqual(self.result("resume", **job), waiting)
        answer = {
            "request": waiting["request"], "value": 7, "respondent": BASE + "operator",
            "role": "author", "basis": "Log entry 1", "conditions": [],
        }
        wrong = self.request("resume", answer=dict(answer, request=BASE + "unrelated"), **job)
        self.assertIn("error", wrong)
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
                f"""<{waiting['request']}> a n:Handoff ; n:action [ n:receipt [
                    a n:ActionReceipt ; n:respondent :operator ; n:respondentRole "author" ;
                    n:basis "Log entry 1" ] ] .""",
            )
        )
