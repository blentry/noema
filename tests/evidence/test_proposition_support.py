"""Follow one proposition across different materials and actual proof obligations."""

from tests.support.vocabulary import BASE, ProtocolCase


VALUE = BASE + "candidate"
SCOPE = BASE + "domain"
QUESTION = {"relation": BASE + "optimal", "scope": SCOPE, "arguments": {"x": VALUE}}


class PropositionTests(ProtocolCase):
    def method(self, name, statement, body, **options):
        source = self.upload(name + ".py", f"def run(d,p): return {{'report': {body}}}".encode())
        checker = self.upload(
            name + "_check.py", b"def check(d,p): return 'verdict' in d['report']"
        )
        draft = self.result("draft-component", spec={
            "component": BASE + name, "version": "1", "scope": "finite",
            "promise": "Decide a property", "verification": "Check the result",
            "inputs": [{"name": "value", "concept": VALUE}],
            "outputs": [{"name": "report", "concept": BASE + name + "Report"}],
            "assertions": [{"output": "report", **statement}],
            "execution": {
                "mode": "bound", "source": "urn:noema:blob:" + source, "function": "run",
                "checker": {"source": "urn:noema:blob:" + checker, "function": "check"},
            },
            **options,
        })
        self.publish(draft["document"])
        return {k: draft[k] for k in ("component", "graph")}

    def examine(self, name, methods, value, *, questions=None, calls=None, **options):
        draft = self.result(
            "draft-goal", goal=BASE + name, decide=questions or [QUESTION],
            adopt=[m["graph"] for m in methods],
            available=[{"concept": VALUE, "value": value}], **options,
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        checked = self.result("check-plan", goal=goal, candidate=methods if calls is None else calls)
        self.assertEqual(checked["status"], "ready", checked)
        return self.result("run", plan=checked["plan_graph"], execution=goal + "/run")

    def test_change_of_certificate_does_not_change_what_the_question_is_about(self):
        method = self.method(
            "inspect", {**QUESTION, "arguments": {"x": {"port": "value", "pointer": "/point"}}},
            "{'verdict':'fail' if 'alternative' in d['value'] else 'unknown'}",
        )
        answers = []
        for name, value in [("first", {"point": 3}), ("second", {"point": 3, "alternative": 2}),
                            ("third", {"point": 4})]:
            run = self.examine(name, [method], value)
            answers.append(run["decisions"][0])
        first, second, third = answers
        self.assertEqual([first["verdict"], second["verdict"]], ["unknown", "fail"])
        self.assertEqual(first["proposition"], second["proposition"])
        self.assertNotEqual(first["proposition"], third["proposition"])
        self.assertNotEqual(first["evidence"][0]["materials"], second["evidence"][0]["materials"])
        review = self.result("inspect", graph=BASE + "first/run", current=True)["recheck"]
        self.assertEqual(review["then"]["decisions"], [first])
        (now,) = review["now"]["decisions"]
        self.assertEqual(now["verdict"], "fail", now)
        self.assertEqual(now["proposition"], first["proposition"])
        (change,) = review["now"]["changes"]
        self.assertEqual(change["evidence"][0]["kind"], "counterexample")
        self.assertEqual({p["execution"] for p in now["evidence"]},
                         {BASE + "first/run", BASE + "second/run"})
        proof = next(p for p in now["evidence"] if p["verdict"] == "fail")
        self.assertEqual(proof["materials"], second["evidence"][0]["materials"])

    def test_disproof_must_use_an_adopted_method_and_the_same_scientific_assumptions(self):
        method = self.method(
            "method", {**QUESTION, "arguments": {"x": {"port": "value", "pointer": "/point"}}},
            "{'verdict':'fail' if 'alternative' in d['value'] else 'pass'}",
        )
        assumption = {"name": BASE + "costModel", "source": "design", "value": "linear"}
        old = self.examine("first", [method], {"point": 7}, assumptions=[assumption])
        counter = {"point": 7, "alternative": 5}
        self.examine("other", [method], counter, assumptions=[{**assumption, "value": "integer"}])
        self.examine("model", [method], counter, assumptions=[assumption], simulation=True)
        def review():
            return self.result("inspect", graph=old["execution"], current=True)["recheck"]["now"]

        self.assertEqual(review()["decisions"][0]["verdict"], "pass")
        self.examine("comparable", [method], counter, assumptions=[assumption])
        self.assertEqual(review()["decisions"][0]["verdict"], "conflict")

    def test_a_premise_is_a_checked_fact_not_just_a_successful_return(self):
        premise = {**QUESTION, "relation": BASE + "excluded", "expect": "fail"}
        by_value = {"x": "value"}
        conclusion = self.method("conclude", {
            **QUESTION, "arguments": by_value, "premises": [{**premise, "arguments": by_value}],
        }, "{'verdict':'pass'}")
        reference = self.method("criterion", {
            **QUESTION, "relation": premise["relation"], "arguments": by_value,
        }, "d['value']")
        for name, value, expected in [
            ("met", {"verdict": "fail"}, "pass"),
            ("opposite", {"verdict": "pass"}, "unknown"),
            ("missing", {"verdict": "unknown"}, "unknown"),
            ("limited", {"verdict": "fail", "conditions": ["sampling"]}, "conditional"),
        ]:
            result = self.examine(name, [reference, conclusion], value, questions=[QUESTION, premise])
            answer = result["decisions"][0]
            self.assertEqual(answer["verdict"], expected, answer)
            self.assertEqual(answer["evidence"][0]["requirements"][0]["expect"], "fail")

    def test_recheck_keeps_the_original_conflict_and_remaining_alternatives(self):
        statement = {**QUESTION, "arguments": {"x": "value"}}
        methods = [self.method(key, statement, repr({"verdict": verdict}))
                   for key, verdict in [("one", "pass"), ("two", "pass"), ("disproof", "fail")]]
        initial = self.examine("opposites", methods, {"point": 7})
        self.assertEqual(initial["decisions"][0]["verdict"], "conflict")
        for index, expected in [(2, "pass"), (0, "pass"), (1, "unknown")]:
            graph = methods[index]["graph"]
            self.result("disposition", graph=graph, state="withdrawn", request=graph + "/drop",
                        reason="corrupted reference")
            audit = self.result("inspect", graph=initial["execution"], current=True)["recheck"]
            self.assertEqual(audit["then"]["decisions"], initial["decisions"])
            self.assertEqual(audit["now"]["decisions"][0]["verdict"], expected, audit)
            self.assertEqual(audit["now"]["changes"][0]["evidence"][0]["kind"], "invalidated")
        self.assertEqual(self.result("run", execution=initial["execution"], plan=initial["plan"]), initial)

    def test_a_pinned_historical_proof_is_revalidated_at_use(self):
        from pyoxigraph import NamedNode
        from noema import graph_workspace as ws
        from noema.knowledge import n

        method = self.method("method", {**QUESTION, "arguments": {"x": "value"}}, "{'verdict':'pass'}")
        initial = self.examine("first", [method], {"point": 7})
        draft = self.result("draft-goal", goal=BASE + "second", decide=[QUESTION],
                            adopt=[method["graph"]], available=[{"concept": VALUE, "value": {"point": 7}}])
        goal = self.publish(draft["document"], "goal")["graph"]
        plan = self.result("check-plan", goal=goal, candidate=[])
        self.assertEqual(plan["status"], "ready", plan)
        with ws.open_workspace(self.project_workspace) as store:
            run = NamedNode(initial["execution"])
            for binding in list(store.quads_for_pattern(None, n("testedBinding"), None, run)):
                store.remove(binding)
        del store
        result = self.result("run", plan=plan["plan_graph"], execution=BASE + "check-again")
        self.assertEqual(result["decisions"][0]["verdict"], "unknown", result)
        self.assertIsNone(result["accepted"])
