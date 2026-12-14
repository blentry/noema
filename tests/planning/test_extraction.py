"""Re-solving an extracted study keeps the obligations of its original question."""

from tests.support.vocabulary import BASE, ProtocolCase, document


def wanted(component, result="C"):
    return {
        "concept": BASE + result,
        "requiredComponent": component["component"],
        "requiredGraph": component["graph"],
        "requireActivity": True,
    }


class ExtractionTests(ProtocolCase):
    def method(self, name, initial, final, increment=1, *, checked=True, bias=False):
        code = self.upload("method.py", b"def run(d,p): return {'y':d['x']+p['k']+d.get('b',0)}")
        body = dict(
            mode="bound",
            source="urn:noema:blob:" + code,
            function="run",
            parameters={"k": increment},
        )
        if checked:
            criterion = self.upload(
                "verify.py", b"def check(d,p): return d['y']-d['x']==p['k']+d.get('b',0)"
            )
            body["checker"] = dict(
                source="urn:noema:blob:" + criterion,
                function="check",
                parameters={"k": increment},
                effect="pure",
            )
        inputs = [{"name": "x", "concept": BASE + initial, "valueType": "integer"}]
        if bias:
            inputs.append({"name": "b", "concept": BASE + "bias", "valueType": "integer"})
        spec = dict(
            component=BASE + name,
            version="1",
            scope="integers",
            promise="add",
            verification="check difference",
            effect="pure",
            inputs=inputs,
            outputs=[dict(name="y", concept=BASE + final, valueType="integer")],
            execution=body,
        )
        draft = self.result("draft-component", spec=spec)
        self.publish(draft["document"])
        return {k: draft[k] for k in ("component", "graph")}

    def plan(self, name, inputs, output, steps, **params):
        available = (
            [{"concept": BASE + k, "value": v} for k, v in inputs.items()]
            if isinstance(inputs, dict)
            else inputs
        )
        draft = self.result(
            "draft-goal", goal=BASE + name, available=available, requires=[output], **params
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        return self.result("check-plan", goal=goal, candidate=steps)

    def extract(self, **kwargs):
        draft = self.result("draft-component", **kwargs)
        self.assertFalse(draft["blocked"], draft["blocked"])
        self.publish(draft["document"])
        return draft, {k: draft[k] for k in ("component", "graph")}

    def test_receipt_reopens_only_named_facts_and_preserves_pinned_constants(self):
        self.method("sum", "A", "C", bias=True)
        first = self.result(
            "advance", request="study", want=[BASE + "C"], given={BASE + "A": 4, BASE + "bias": 5}
        )
        draft, extracted = self.extract(from_receipt=first["receipt"], open_facts=[BASE + "A"])
        self.assertEqual(draft["plans"], first["plans"])
        self.assertEqual(draft["open_facts"], [BASE + "A"])
        result = self.result(
            "advance",
            request="again",
            given={BASE + "A": 8, BASE + "bias": 500},
            want=[wanted(extracted)],
        )
        self.assertEqual(result["outputs"][BASE + "C"], 14)
        self.assertEqual(self.result("inspect", receipt=first["receipt"]), first)

    def test_replacement_is_real_and_still_requires_a_checked_source(self):
        old = self.method("add1", "A", "B")
        final = self.method("final", "B", "C")
        source = self.plan("old", {"A": 1}, BASE + "C", [old, final])
        changed = self.method("add5", "A", "B", 5)
        unchecked = self.method("guess", "A", "B", 6, checked=False)
        draft, extracted = self.extract(
            from_plan=source["plan_graph"], open_methods=[0], open_facts=[BASE + "A"]
        )
        self.assertIn(final["graph"], draft["fixed"])
        self.assertNotIn(old["graph"], draft["fixed"])
        blocked = self.plan("guessing", {"A": 4}, wanted(extracted), [unchecked, extracted])
        self.assertEqual(blocked["status"], "blocked", blocked)
        reused = self.plan("prior", {"B": 9}, wanted(extracted), [extracted])
        self.assertEqual(reused["status"], "blocked")
        plan = self.plan("selected", {"A": 4}, wanted(extracted), [changed, extracted])
        self.assertEqual(plan["status"], "ready", plan.get("near_matches"))
        run = self.result("run", plan=plan["plan_graph"], execution=BASE + "selected-run")
        self.assertEqual(run["data"][BASE + "C"], 10)
        self.assertTrue(self.ask(plan["plan_graph"], "?s n:invokes :add5"))
        self.assertFalse(self.ask(plan["plan_graph"], "?s n:invokes :add1"))

    def test_two_checked_plans_can_form_a_nested_requirement(self):
        left = self.method("first", "A", "B")
        right = self.method("second", "B", "C")
        before = self.plan("p", {"A": 2}, BASE + "B", [left])
        run = self.result("run", plan=before["plan_graph"], execution=BASE + "p-run")
        after = self.plan(
            "q",
            [{"concept": BASE + "B", "key": BASE + "B", "execution": run["execution"]}],
            BASE + "C",
            [right],
        )
        draft, component = self.extract(
            from_plan=[before["plan_graph"], after["plan_graph"]], open_facts=[BASE + "A"]
        )
        self.assertEqual(len(draft["plans"]), 2)
        tail = self.method("third", "C", "D")
        plan = self.plan("nested", {"A": 8}, BASE + "D", [component, tail])
        self.assertEqual(plan["status"], "ready", plan.get("near_matches"))
        result = self.result("run", plan=plan["plan_graph"], execution=BASE + "nested-run")
        self.assertEqual(result["data"][BASE + "D"], 11)
        self.assertTrue(self.ask(result["execution"], "?event n:parentInvocation ?real"))

    def test_explicit_activity_is_materialized_and_cannot_be_replaced_by_history(self):
        sensor = self.method("measurement", "A", "B")
        display = self.method("display", "B", "C")
        activity = {**sensor, "name": BASE + "reading"}
        source = self.plan(
            "original",
            {"A": 1},
            {"concept": BASE + "C", "derivedFromActivity": activity["name"]},
            [sensor, display],
            activities=[activity],
        )
        _, recipe = self.extract(from_plan=source["plan_graph"], open_facts=[BASE + "A"])
        old = self.plan("spoof", {"B": 3}, wanted(recipe), [recipe])
        self.assertEqual(old["status"], "blocked")
        current = self.plan("actual", {"A": 3}, wanted(recipe), [sensor, recipe])
        self.assertEqual(current["status"], "ready", current.get("near_matches"))
        result = self.result("run", plan=current["plan_graph"], execution=BASE + "actual-run")
        self.assertEqual(result["data"][BASE + "C"], 5)
        self.assertEqual(len(result["activities"]), 1)
        self.assertIsNotNone(result["activities"][0]["event"])
        self.assertTrue(result["derivations"][0]["verified"])
        self.assertEqual(result["derivations"][0]["event"], result["activities"][0]["event"])

    def test_no_old_verdict_is_adopted_with_the_new_fact(self):
        compute = self.method("calc", "A", "C")
        code = self.upload(
            "sign.py", b"def run(d,p): return {'ok':{'verdict':'pass' if d['x']>=0 else 'fail'}}"
        )
        oracle = self.upload(
            "sign-check.py", b"def check(d,p): return (d['x']<0)==(d['ok']['verdict']=='fail')"
        )
        relation = {"relation": BASE + "positive", "scope": BASE + "domain"}
        spec = dict(
            component=BASE + "judge",
            version="1",
            effect="pure",
            scope="integers",
            promise="test sign",
            verification="compare sign",
            inputs=[dict(name="x", concept=BASE + "A", valueType="integer")],
            outputs=[dict(name="ok", concept=BASE + "judged")],
            assertions=[{**relation, "arguments": {"n": "x"}, "output": "ok"}],
            execution={
                "mode": "bound",
                "source": "urn:noema:blob:" + code,
                "function": "run",
                "checker": {
                    "source": "urn:noema:blob:" + oracle,
                    "function": "check",
                    "effect": "pure",
                },
            },
        )
        doc = self.result("draft-component", spec=spec)
        self.publish(doc["document"])
        method = {k: doc[k] for k in ("graph", "component")}
        verdict = {**relation, "arguments": {"n": BASE + "A"}, "expect": "pass"}
        fixed = {"name": BASE + "regime", "source": "test", "value": 1}
        source = self.plan(
            "positive",
            {"A": 1},
            BASE + "C",
            [compute, method],
            adopt=[method["graph"]],
            adoption_basis={method["graph"]: "integer comparison"},
            assumptions=[fixed],
            decide=[verdict],
        )
        old = self.result("run", plan=source["plan_graph"], execution=BASE + "old-proof")
        self.assertTrue(old["accepted"])
        _, recipe = self.extract(from_plan=source["plan_graph"], open_facts=[BASE + "A"])
        missing = self.plan("missing", {"A": -2}, wanted(recipe), [recipe])
        self.assertEqual(missing["status"], "blocked")
        conflict = self.plan(
            "changed",
            {"A": -2},
            wanted(recipe),
            [recipe, method],
            assumptions=[{**fixed, "value": 2}],
        )
        self.assertEqual(conflict["status"], "blocked")
        plan = self.plan("negative", {"A": -2}, wanted(recipe), [recipe, method])
        self.assertEqual(plan["status"], "ready", plan.get("near_matches"))
        new = self.result("run", plan=plan["plan_graph"], execution=BASE + "new-proof")
        self.assertFalse(new["accepted"])
        self.assertEqual(new["decisions"][0]["verdict"], "fail")
        self.assertNotEqual(old["decisions"][0]["proposition"], new["decisions"][0]["proposition"])

    def test_refuse_unknown_or_ambiguous_openings(self):
        source = self.method("single", "A", "C")
        plan = self.plan("once", {"A": 4}, BASE + "C", [source])["plan_graph"]
        for options in [
            dict(open_facts=[BASE + "absent"]),
            dict(open_methods=[7]),
            dict(open_implementations=[0], open_methods=[0]),
        ]:
            self.assertIn("error", self.request("draft-component", from_plan=plan, **options))

    def test_a_joint_implementation_is_one_real_call_and_the_replacement_is_pinned(self):
        for name, before, after in [("model", "A", "B"), ("solve", "B", "C"), ("joint", "A", "C")]:
            spec = dict(
                component=BASE + name,
                version="1",
                scope="whole numbers",
                promise="add",
                verification="arithmetic",
                effect="pure",
                inputs=[{"name": "x", "concept": BASE + before, "valueType": "integer"}],
                outputs=[{"name": "y", "concept": BASE + after, "valueType": "integer"}],
            )
            self.publish(self.result("draft-component", spec=spec)["document"])
        calls = []
        for name, inc in [("once", 1), ("twice", 2)]:
            code = self.upload(f"{name}.py", f"def run(d,p): return {{'y':d['x']+{inc}}}".encode())
            graph = BASE + name + "/impl"
            self.publish(
                document(
                    graph,
                    f"""
                :{name} a n:Implementation ; n:version "1" ; n:implements :joint ;
                    n:componentGraph :joint:1 ; n:effect "pure" ; n:entry :{name}-compute ;
                    n:usesGraph :model:1, :solve:1 ; n:coverage :{name}-left, :{name}-right ;
                    n:internalBinding :{name}-edge .
                :{name}-left n:component :model ; n:componentGraph :model:1 ; n:claim <{BASE}model:1/claim> .
                :{name}-right n:component :solve ; n:componentGraph :solve:1 ; n:claim <{BASE}solve:1/claim> .
                :{name}-edge n:fromCoverage :{name}-left ; n:toCoverage :{name}-right ;
                    n:sourcePort <{BASE}model:1/out/y> ; n:targetPort <{BASE}solve:1/in/x> .
                :{name}-compute a n:Bound ; n:source <urn:noema:blob:{code}> ; n:next :{name}-done .
                :{name}-done a n:Final .""",
                )
            )
            calls.append(
                {
                    "component": BASE + "joint",
                    "graph": BASE + "joint:1",
                    "implementation": BASE + name,
                    "implementation_graph": graph,
                }
            )
        source = self.plan("joint-source", {"A": 1}, BASE + "C", calls[:1])
        self.assertEqual(source["status"], "ready", source.get("near_matches"))
        fixed, pinned = self.extract(from_plan=source["plan_graph"], open_facts=[BASE + "A"])
        self.assertIn(calls[0]["implementation_graph"], fixed["fixed"])
        denied = self.plan("wrong-impl", {"A": 8}, wanted(pinned), [calls[1], pinned])
        self.assertEqual(denied["status"], "blocked")
        _, recipe = self.extract(
            from_plan=source["plan_graph"], open_implementations=[0], open_facts=[BASE + "A"]
        )
        plan = self.plan("rebinding", {"A": 8}, wanted(recipe), [calls[1], recipe])
        self.assertEqual(plan["status"], "ready", plan.get("near_matches"))
        run = self.result("run", plan=plan["plan_graph"], execution=BASE + "joint-run")
        self.assertNotIn(BASE + "B", run["data"])
        self.assertNotEqual(run.get("accepted"), True)
        self.assertEqual(run["data"][plan["candidates"][0]["outputs"][0]["data_key"]], 10)
        self.assertTrue(self.ask(plan["plan_graph"], "?i n:usesImplementation :twice"))
        self.assertFalse(
            self.ask(plan["plan_graph"], "?i n:invokes ?c . VALUES ?c { :model :solve }")
        )
