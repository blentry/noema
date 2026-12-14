"""An engineering question can be continued without reassembling its route."""

from tests.support.vocabulary import BASE, ProtocolCase


class WorkTests(ProtocolCase):
    def test_unfinished_search_does_not_choose_the_only_candidate_seen(self):
        self.install("one")
        self.install("two")
        params = dict(want=[BASE + "result"], given={BASE + "x": 5})
        trial = self.result("advance", request="limited", search_budget=6, **params)
        self.assertEqual(trial["coverage"]["searches"][0]["candidates"], 1)
        self.assertFalse(trial["executions"])
        self.assertEqual(trial["questions"][0]["reason"], "search_budget_exhausted")
        any_answer = self.result("advance", request="witness", search="any", **params)
        self.assertTrue(any_answer["accepted"])
        self.assertFalse(any_answer["coverage"]["complete"])

    def test_invalid_supplied_structure_locates_missing_fields_before_dispatch(self):
        schema = {"type": "object", "required": ["a", "b"]}
        self.install(
            inputs=[{"name": "x", "concept": BASE + "x", "valueType": "object", "schema": schema}]
        )
        params = dict(want=[BASE + "result"], given={BASE + "x": {}})
        before = self.result("inspect")["graphs"]
        view = self.result("explore", **params)
        issues = view["candidates"][0]["conflicts"][0]["issues"]
        self.assertEqual({i["pointer"] for i in issues}, {"/a", "/b"})
        self.assertEqual(before, self.result("inspect")["graphs"])
        self.assertFalse(self.result("advance", request="incomplete", **params)["executions"])

    def test_exploration_exposes_leaves_not_intermediate_work(self):
        self.install("get", "x", "reading")
        self.install("format", "reading", "report")
        p = dict(want=[BASE + "report"], given={BASE + "x": 3})
        solution = self.result("explore", **p)
        self.assertEqual(solution["candidates"][0]["missing"], [])
        self.assertIn(BASE + "reading", solution["candidates"][0]["derivable"])
        self.assertEqual(solution["questions"], [])
        report = self.result("advance", request="explored", **p)
        self.assertEqual(report["outputs"][BASE + "report"], 12)

    def test_exploration_checks_applicability_not_just_concept(self):
        self.install(
            inputs=[
                {"name": "x", "concept": BASE + "x", "valueType": "integer", "protocol": "fixed"}
            ]
        )
        p = dict(
            want=[BASE + "result"], given=[{"concept": BASE + "x", "value": 5, "protocol": "flow"}]
        )
        result = self.result("explore", **p)
        self.assertTrue(result["questions"])
        self.assertIn("fixed", str(result["candidates"][0]["conflicts"]))
        self.assertFalse(self.result("advance", request="conflict", **p)["executions"])

    def install(self, name="double", source="x", target="result", effect="pure", **extras):
        code = self.upload("step.py", b"def run(d,p): return {'y': 2*d['x']}")
        check = self.upload("check.py", b"def check(d,p): return d['y']==2*d['x']")
        spec = {
            "component": BASE + name,
            "version": "1",
            "scope": "integer",
            "promise": "twice the reading",
            "verification": "arithmetic",
            "inputs": [{"name": "x", "concept": BASE + source, "valueType": "integer"}],
            "outputs": [{"name": "y", "concept": BASE + target, "valueType": "integer"}],
            "execution": {
                "mode": "bound",
                "source": "urn:noema:blob:" + code,
                "function": "run",
                "checker": {
                    "source": "urn:noema:blob:" + check,
                    "function": "check",
                    "effect": "pure",
                },
            },
            **extras,
        }
        if effect:
            spec["effect"] = effect
        draft = self.result("draft-component", spec=spec)
        self.publish(draft["document"])
        return {k: draft[k] for k in ("component", "graph")}

    def test_one_question_then_only_changes(self):
        self.install()
        first = dict(request="one", task="example", want=[BASE + "result"], given={BASE + "x": 7})
        report = self.result("advance", **first)
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["outputs"], {BASE + "result": 14})
        self.assertEqual(report, self.result("advance", **first))
        self.assertIn("error", self.request("advance", **{**first, "given": {BASE + "x": 4}}))
        changed = self.result(
            "advance", request="two", base=report["receipt"], change={BASE + "x": 9}
        )
        self.assertEqual(changed["outputs"], {BASE + "result": 18})
        self.assertEqual(self.result("inspect", task="example"), changed)
        records = self.result("inspect", receipt=report["receipt"], view="records")
        self.assertEqual(records["request"], first)
        (row,) = records["rounds"]
        self.assertEqual(row["run"]["data"][BASE + "result"], 14)
        self.assertEqual(row["plan"]["submitted_calls"], report["work"])
        bundle = str(self.base / "transfer")
        self.result("export-bundle", roots=[changed["receipt"]], directory=bundle)
        self.result("import-bundle", directory=bundle)

    def test_actual_reading_must_flow_to_report(self):
        meter = self.install("measure", "x", "reading")
        render = self.install("render", "reading", "report")
        activity = BASE + "again"
        params = dict(
            activities=[{**meter, "name": activity}],
            available=[
                {"concept": BASE + "x", "value": 7},
                {"concept": BASE + "reading", "value": 99},
            ],
            requires=[{"concept": BASE + "report", "derivedFromActivity": activity}],
        )
        draft = self.result("draft-goal", goal=BASE + "fresh", **params)
        goal = self.publish(draft["document"], "goal")["graph"]
        old = {**render, "inputs": {"x": BASE + "reading"}}
        wrong = self.result("check-plan", goal=goal, candidate=[meter, old])
        self.assertEqual(wrong["status"], "blocked", wrong)
        report = self.result("advance", request="real", **params)
        self.assertTrue(report["accepted"], report)
        self.assertEqual(report["outputs"], {BASE + "report": 28})
        self.assertTrue(report["activities"][0]["event"])

    def test_unknown_effect_and_unrequested_write_stop_before_execution(self):
        for name, effect in (("unsafe", None), ("write", "external")):
            self.install(name, target=name + "Result", effect=effect)
            report = self.result(
                "advance",
                request=name,
                want=[BASE + name + "Result"],
                given={BASE + "x": 7},
                simulation=True,
            )
            self.assertFalse(report["executions"], report)
            self.assertIsNone(report["accepted"])
            self.assertTrue(report["questions"])
            self.assertEqual(report["work"], [])

    def test_partial_work_keeps_the_original_question_open(self):
        common = self.install("common", "x", "intermediate")
        left = self.install("left", "intermediate", "answer")
        self.install("right", "intermediate", "answer")
        evidence = self.result("explore", want=[BASE + "answer"], given={BASE + "x": 3})
        self.assertEqual(len(evidence["candidates"]), 2)
        partial = self.result(
            "advance", request="choose", want=[BASE + "answer"], given={BASE + "x": 3}
        )
        self.assertIsNone(partial["accepted"], partial)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["work"], [common])
        self.assertEqual(partial["outputs"], {BASE + "intermediate": 6})
        self.assertEqual(partial["questions"][0]["reason"], "choose_basis")
        answer = self.result(
            "advance", request="resolve", base=partial["receipt"], candidate=[left]
        )
        self.assertEqual(answer["outputs"], {BASE + "answer": 12})
        self.assertEqual(answer["reused"][0]["execution"], partial["executions"][0])

    def test_a_missing_requirement_does_not_hide_an_independent_result(self):
        self.install()
        partial = self.result(
            "advance",
            request="some",
            want=[BASE + "result", BASE + "missing"],
            given={BASE + "x": 11},
        )
        self.assertEqual(partial["outputs"], {BASE + "result": 22})
        self.assertIsNone(partial["accepted"])
        self.assertTrue(partial["questions"])

    def test_facts_before_intent_and_pause_before_an_activity(self):
        self.install()
        facts = self.result("advance", request="material", given={BASE + "x": 5})
        self.assertFalse(facts["executions"])
        self.assertTrue(facts["questions"])
        held = self.result(
            "advance", request="hold", base=facts["receipt"], want=[BASE + "result"], max_steps=1
        )
        self.assertEqual(held["status"], "limit", held)
        self.assertEqual(held["outputs"], {})
        final = self.result("advance", request="finish", base=held["receipt"])
        self.assertEqual(final, self.result("advance", request="finish", base=held["receipt"]))
        self.assertEqual(final["executions"], held["executions"])
        self.assertEqual(final["outputs"], {BASE + "result": 10})
        self.assertEqual(self.result("inspect", receipt=held["receipt"]), held)
        repeated = self.result("advance", request="reuse", base=final["receipt"])
        self.assertEqual(repeated["work"], [])
        self.assertTrue(repeated["accepted"])
