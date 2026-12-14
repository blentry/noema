"""Unrelated investigations may use independently witnessed outputs in their own scope."""

import unittest

from noema import workflow
from tests.support.vocabulary import BASE, ProtocolCase
from tests.support.workflow import BLOB, EXEC, PLAN, chart, digest


class DelegatedEffects(unittest.TestCase):
    def test_measurement_and_unrelated_equal_number_do_not_establish_derivation(self):
        read = b"def run(d,p): return {'fresh': 7}"
        calc = b"def run(d,p): return {'saved': d['number']}"
        for source, derived in [("fresh", True), ("old", False)]:
            db = chart(f'''
                :measure n:entry :take ; n:outputPort [ n:concept :X ; n:portName "fresh" ] .
                :take a n:Bound ; n:source <{BLOB + digest(read)}> ; n:next :ok .
                :ok a n:Check ; n:guardKey "fresh" ; n:equals 7 ; n:next :return .
                :return a n:Final .
            ''', header=f'''
                :plan n:resultBinding [ n:concept :Saved ; n:dataKey "saved" ] ;
                    n:decisionPlan '{{"decisions":[],"activities":[{{"name":"urn:test:trial","component":"urn:test:measure","graph":"urn:test:knowledge:revision:1","position":0}}],"derivations":[{{"activity":"urn:test:trial","position":0,"key":"saved"}}]}}'^^<http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON> .
                :start a n:Invoke ; n:invokes :measure ; n:stepPosition 0 ; n:next :calc ;
                    n:output [ n:portName "fresh" ; n:dataKey "fresh" ] .
                :calc a n:Bound ; n:source <{BLOB + digest(calc)}> ; n:next :done ;
                    n:input [ n:portName "number" ; n:dataKey "{source}" ] .
                :done a n:Final .
            ''')
            result = workflow.run(db, PLAN, EXEC, inputs={"old": 7},
                                  load_blob={digest(read): read, digest(calc): calc}.get)
            self.assertEqual(result["data"]["saved"], 7)
            self.assertIs(result["accepted"], derived, result)
            self.assertIs(result["derivations"][0]["verified"], derived)

    def test_delegated_bound_is_local_only_with_the_current_invokes_pin_and_effect(self):
        code = b"def run(d,p): return {'ok': True}"
        entry = b"entry"
        pin = BLOB + digest(entry)
        for effect, delegated, expected in [
            ("pure", True, "completed"), ("read", True, "completed"),
            ("external", True, "limit"), ("pure", False, "limit"),
        ]:
            declaration = f"n:delegatedSource <{pin}> ;" if delegated else ""
            db = chart(f'''
                :start a n:Invoke ; n:invokes :runner ; n:next :end ;
                    {declaration} n:effect "{effect}" .
                :runner n:effect "delegated" ; n:entry :process .
                :process a n:Bound ; n:effect "delegated" ; n:source <{BLOB + digest(code)}> ; n:next :end .
                :end a n:Final .
            ''')
            result = workflow.run(db, PLAN, EXEC, max_actions=0,
                                  inputs={"job": {"entry": {"@id": pin}}},
                                  load_blob={digest(code): code, digest(entry): entry}.get)
            self.assertEqual(result["status"], expected, result)


class ResearchHistoryTests(ProtocolCase):
    def component(self, name, output, body, **options):
        source = self.upload(name + ".py", f"def run(d,p): return {{'result': {body}}}".encode())
        check = self.upload(name + "check.py", b"def check(d,p): return 'result' in d")
        spec = {
            "component": BASE + name, "version": "1", "scope": "bench",
            "promise": "Compute", "verification": "Check result",
            "inputs": [{"name": "x", "concept": BASE + "X", "valueType": "integer"}],
            "outputs": [{"name": "result", "concept": BASE + output}],
            "execution": {
                "mode": "bound", "source": "urn:noema:blob:" + source, "function": "run",
                "checker": {"source": "urn:noema:blob:" + check, "function": "check"},
            },
            **options,
        }
        draft = self.result("draft-component", spec=spec)
        self.publish(draft["document"])
        return {key: draft[key] for key in ("component", "graph")}

    def plan(self, name, calls, *, fact=None, **terms):
        draft = self.result(
            "draft-goal", goal=BASE + name, requires=[BASE + "Report"],
            available=[{"concept": BASE + "X", "value": 7, **(fact or {})}], **terms,
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        return self.result("check-plan", goal=goal, candidate=calls)

    def test_unmet_demand_leaves_separately_checked_delivery_available_elsewhere(self):
        compute = self.component("compute", "Report", "{'value': d['x'] * 2}")
        question = {"relation": BASE + "negative", "scope": BASE + "bench"}
        judge = self.component("inspect", "Observation", "{'verdict': 'fail'}", assertions=[{
            **question, "arguments": {"input": "x"}, "output": "result",
        }])
        original = self.plan("origin", [compute, judge], adopt=[judge["graph"]], decide=[{
            **question, "arguments": {"input": BASE + "X"}, "expect": "pass",
        }])
        run = self.result("run", plan=original["plan_graph"], execution=BASE + "old")
        self.assertIs(run["accepted"], False)
        self.assertEqual(run["status"], "completed")
        plan = self.plan("separate", [])
        self.assertEqual(plan["status"], "ready", plan)
        current = self.result("run", plan=plan["plan_graph"], execution=BASE + "later")
        self.assertIs(current["accepted"], True, current)
        self.assertEqual(current["data"][BASE + "Report"], {"value": 14})
        for field, value in [("source", "other"), ("value", 8), ("subjectInstance", BASE + "other")]:
            plan = self.plan("changed-" + field, [], fact={field: value})
            self.assertEqual(plan["status"], "blocked", plan)

    def test_withdrawal_invalidates_only_the_affected_call_in_one_execution(self):
        compute = self.component("compute", "Report", "{'value': d['x'] * 2}")
        extra = self.component("extra", "SideReport", "{'value': d['x'] * 3}")
        original = self.plan("origin", [compute, extra], activities=[extra])
        run = self.result("run", plan=original["plan_graph"], execution=BASE + "old")
        self.assertTrue(run["accepted"], run)
        for method in (extra, compute):
            self.result("disposition", graph=method["graph"], state="withdrawn",
                        request=method["graph"] + "/withdraw", reason="bad control")
            plan = self.plan("after-" + method["component"].split(":")[-1], [])
            if method == extra:
                self.assertEqual(plan["status"], "ready", plan)
                current = self.result("run", plan=plan["plan_graph"], execution=BASE + "other")
                self.assertTrue(current["accepted"], current)
            else:
                self.assertEqual(plan["status"], "blocked", plan)

    def test_read_effect_cannot_borrow_an_unrelated_studys_implicit_source(self):
        measure = self.component("meter", "Report", "{'value': d['x']}", effect="read")
        original = self.plan("first", [measure])
        run = self.result("run", plan=original["plan_graph"], execution=BASE + "read")
        self.assertTrue(run["accepted"], run)
        later = self.plan("unrelated", [])
        self.assertEqual(later["status"], "blocked", later)
