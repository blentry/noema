"""A question can be settled by a counterexample without a new deliverable."""

from tests.support.vocabulary import BASE, ProtocolCase


Q = {"relation": BASE + "within", "scope": BASE + "bench", "arguments": {"value": BASE + "x"}}


class InquiryTests(ProtocolCase):
    def test_method_convention_is_explicit_and_does_not_override_a_branch(self):
        original = self.method("old", "pass")["graph"]
        rival = self.method("new", "fail", scope=BASE + "different-scope")["graph"]
        params = dict(decide=[Q], given={BASE + "x": 7})
        first = self.result("advance", request="initial", **params, adopt=[original])
        self.assertTrue(first["accepted"])
        (option,) = first["alternative_methods"]
        self.assertEqual(option["graph"], rival)
        self.assertFalse(option["same_signature"])
        self.assertFalse(self.result("advance", request="unrelated", **params)["plans"])
        basis = {
            original: dict(
                source="bench 2", reason="commissioning", scope="bench", limits="indoor only"
            )
        }
        self.result(
            "advance",
            request="establish",
            **params,
            project_adoption=True,
            adopt=[original],
            adoption_basis=basis,
        )
        third = self.result("advance", request="other", **params)
        self.assertEqual(third["adoption_basis"], basis)
        self.assertTrue(third["accepted"])
        self.result("advance", request="reset", **params, project_adoption=True, adopt=[])
        self.assertFalse(self.result("advance", request="after", **params)["plans"])
        branch = self.result("advance", request="inherited", base=third["receipt"])
        self.assertEqual(branch["adoption_basis"], basis)
        self.assertTrue(branch["accepted"])

    def test_method_demands_a_separately_checked_premise(self):
        condition = {**Q, "relation": BASE + "calibrated"}
        checker = self.method("reference", "pass", relation=condition["relation"])
        method = self.method(
            "conclusion", "pass", premises=[{**condition, "arguments": {"value": "x"}}]
        )
        goal = self.ask_goal("nested", decide=[Q], adopt=[method["graph"], checker["graph"]])
        self.assertEqual(
            self.result("check-plan", goal=goal, candidate=[method])["status"], "blocked"
        )
        plan = self.checked(goal=goal)
        self.assertEqual(plan["status"], "ready", plan)
        self.assertEqual(len(plan["submitted_calls"]), 2)
        run = self.result("run", plan=plan["plan_graph"], execution=goal + "/r")
        self.assertTrue(run["accepted"], run)
        self.assertEqual(len(run["decisions"]), 1)
        self.assertEqual(run["premises"][0]["verdict"], "pass")

    def method(self, key, verdict="fail", *, result=None, **extra):
        value = {"observation": {"verdict": verdict, **(result or {})}}
        source = self.upload(key + ".py", f"def solve(d,p): return {value!r}".encode())
        check = self.upload(
            key + "_check.py",
            (
                "def check(d,p): return d['observation']['verdict']=='"
                + verdict
                + "' and d['x']==7"
            ).encode(),
        )
        spec = {
            "component": BASE + key,
            "effect": "pure",
            "version": "1",
            "scope": "bench",
            "promise": "Check a given interval",
            "verification": "Reference reading",
            "inputs": [{"name": "x", "concept": BASE + "x", "valueType": "integer"}],
            "outputs": [{"name": "observation", "concept": BASE + key + "Result"}],
            "assertions": [{**Q, "arguments": {"value": "x"}, "output": "observation", **extra}],
            "execution": {
                "mode": "bound",
                "source": "urn:noema:blob:" + source,
                "function": "solve",
                "checker": {
                    "source": "urn:noema:blob:" + check,
                    "function": "check",
                    "effect": "pure",
                },
            },
        }
        result = self.result("draft-component", spec=spec)
        self.publish(result["document"])
        return {name: result[name] for name in ("graph", "component")}

    def test_answer_checked_condition_without_asking_for_the_whole_observation(self):
        condition = {**Q, "relation": BASE + "aligned"}
        question = dict(
            concept=BASE + "x",
            question="Is the instrument aligned?",
            condition=condition,
            branches={"pass": dict(verdict="pass", basis="sufficient")},
        )
        parent = self.method("primary", "unknown", result={"questions": [question]})
        checker = self.method("alignment", "pass", relation=condition["relation"])
        task = dict(
            request="check",
            given={BASE + "x": 7},
            decide=[Q],
            adopt=[parent["graph"], checker["graph"]],
        )
        result = self.result("advance", **task)
        self.assertEqual(len(result["executions"]), 2, result.get("questions"))
        self.assertTrue(result["accepted"], result)
        self.assertEqual(result["questions"], [])
        self.assertEqual(result["decisions"][0]["verdict"], "pass")
        self.assertEqual(self.result("advance", **task), result)
        self.assertEqual(
            self.result("inspect", receipt=result["receipt"], current=True)["current_decisions"][0][
                "verdict"
            ],
            "pass",
        )
        self.result(
            "disposition",
            graph=checker["graph"],
            state="withdrawn",
            reason="out of scope",
            request=BASE + "withdraw",
        )
        current = self.result("inspect", receipt=result["receipt"], current=True)
        self.assertEqual(current["current_decisions"][0]["verdict"], "unknown")
        self.assertEqual(current["decisions"][0]["verdict"], "pass")

    def test_observation_is_attributed_and_bound_to_the_unchanged_request(self):
        condition = {**Q, "relation": BASE + "aligned"}
        question = dict(
            concept=BASE + "x",
            question="Is the instrument aligned?",
            condition=condition,
            branches={"pass": dict(verdict="fail", basis="specific counterexample")},
        )
        parent = self.method("primary", "unknown", result={"questions": [question]})
        task = dict(request="ask", given={BASE + "x": 7}, decide=[Q], adopt=[parent["graph"]])
        report = self.result("advance", **task)
        (question,) = report["questions"]
        obs = dict(
            question=question["id"],
            role="author",
            respondent=BASE + "lab",
            source="bench record",
            conditions=[],
            basis="inspection",
            verdict="pass",
        )
        for role, expected in [("author", "fail"), ("ai", "conditional")]:
            data = dict(request=role, base=report["receipt"], observations=[{**obs, "role": role}])
            answer = self.result("advance", **data)
            self.assertEqual(answer["decisions"][0]["verdict"], expected)
            self.assertEqual(answer["work"], [])
            self.assertEqual(answer["accepted"], True if role == "author" else None)
            self.assertEqual(self.result("advance", **data), answer)
        self.assertIn(
            "error",
            self.request(
                "advance",
                request="other",
                base=report["receipt"],
                observations=[obs],
                change={BASE + "x": 9},
            ),
        )
        self.assertIn(
            "error",
            self.request(
                "advance",
                request="stale",
                base=report["receipt"],
                observations=[{**obs, "question": BASE + "other"}],
            ),
        )

    def ask_goal(self, name, **params):
        draft = self.result(
            "draft-goal",
            goal=BASE + name,
            available=[{"concept": BASE + "x", "value": 7}],
            **params,
        )
        return self.publish(draft["document"], "goal")["graph"]

    def test_disproof_settles_question_but_not_a_demand_for_success(self):
        method = self.method("counterexample")
        for query, result, name in ((Q, True, "ask"), ({**Q, "expect": "pass"}, False, "ensure")):
            goal = self.ask_goal(name, decide=[query], adopt=[method["graph"]])
            plan = self.checked(goal=goal)
            self.assertEqual(plan["status"], "ready", plan)
            job = {"plan": plan["plan_graph"], "execution": goal + "/r"}
            run = self.result("run", **job)
            self.assertEqual(run["decisions"][0]["verdict"], "fail")
            self.assertIs(run["accepted"], result, run)
            self.assertEqual(self.result("run", **job), run)

    def test_activity_cannot_be_satisfied_by_an_old_proof(self):
        method = self.method("measure")
        goal = self.ask_goal("again", activities=[method])
        self.assertEqual(self.result("check-plan", goal=goal, candidate=[])["status"], "blocked")
        plan = self.checked(goal=goal)
        run = self.result("run", plan=plan["plan_graph"], execution=goal + "/r")
        self.assertTrue(run["activities"][0]["event"])
        self.assertTrue(run["accepted"])

    def test_method_can_request_a_fact_as_a_separate_goal(self):
        request = {"concept": BASE + "reading", "question": "What is the measured value?"}
        method = self.method("needs_reading", "unknown", result={"questions": [request]})
        goal = self.ask_goal("missing", decide=[Q], adopt=[method["graph"]])
        plan = self.checked(goal=goal)
        run = self.result("run", plan=plan["plan_graph"], execution=goal + "/run")
        self.assertIsNone(run["accepted"])
        self.assertEqual(run["questions"], [request])
        child = self.result("draft-goal", goal=BASE + "obtain", **run["subgoals"][0])
        node = child["document"]["@graph"][0]
        self.assertEqual(node["requires"], [{"@id": BASE + "reading"}])
        self.assertNotIn("decide", node)
        self.assertEqual(child["inputs"], {BASE + "x": 7})

    def test_repeated_question_distinguishes_two_objects_with_equal_values(self):
        method = self.method("evaluate")
        names = [BASE + "first", BASE + "second"]
        draft = self.result(
            "draft-goal",
            goal=BASE + "pair",
            adopt=[method["graph"]],
            available=[
                {"concept": BASE + "x", "name": k, "value": 7, "subjectInstance": k} for k in names
            ],
            decide=[{**Q, "arguments": {"value": k}} for k in names],
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        self.assertEqual(
            self.result("check-plan", goal=goal, candidate=[method | {"inputs": {"x": names[0]}}])[
                "status"
            ],
            "blocked",
        )
        proposal = self.result("propose", goal=goal)
        self.assertEqual(proposal["status"], "proposed", proposal)
        calls = proposal["candidates"][0]["calls"]
        self.assertEqual(len(calls), 2)
        plan = self.result("check-plan", goal=goal, candidate=calls)
        run = self.result("run", plan=plan["plan_graph"], execution=goal + "/run")
        self.assertTrue(run["accepted"], run)
        self.assertEqual(len({d["proposition"] for d in run["decisions"]}), 2)

    def test_opposite_checked_answers_conflict(self):
        left, right = self.method("left"), self.method("right", "pass")
        goal = self.ask_goal("opposites", decide=[Q], adopt=[left["graph"], right["graph"]])
        plan = self.result("check-plan", goal=goal, candidate=[left, right])
        run = self.result("run", plan=plan["plan_graph"], execution=goal + "/run")
        (answer,) = run["decisions"]
        self.assertEqual(answer["verdict"], "conflict")
        self.assertEqual(len(answer["evidence"]), 2)
        self.assertIsNone(run["accepted"])

    def branch(self, goal, name, **params):
        draft = self.result("draft-goal", goal=BASE + name, revises=goal, inherit=True, **params)
        return self.publish(draft["document"], "goal")["graph"]

    def test_reuse_keeps_independent_proofs_and_loses_only_withdrawn_support(self):
        methods = [self.method("negative"), self.method("positive", "pass")]
        goal = self.ask_goal("check", decide=[Q], adopt=[m["graph"] for m in methods])
        for method in methods:
            plan = self.result("check-plan", goal=goal, candidate=[method])
            self.result("run", plan=plan["plan_graph"], execution=method["graph"] + "/run")
        branch = self.branch(goal, "compare")
        comparison = self.checked(goal=branch)
        self.assertEqual(comparison["submitted_calls"], [])
        run = self.result("run", plan=comparison["plan_graph"], execution=branch + "/run")
        self.assertEqual(run["decisions"][0]["verdict"], "conflict")
        self.assertIsNone(run["accepted"])
        self.result(
            "disposition",
            graph=methods[0]["graph"],
            state="withdrawn",
            request=BASE + "retract",
            reason="invalid control",
        )
        self.assertIn(
            comparison["plan_graph"], self.result("impact", graph=methods[0]["graph"])["plans"]
        )
        plan = self.checked(goal=branch)
        self.assertEqual(plan["submitted_calls"], [])
        current = self.result("run", plan=plan["plan_graph"], execution=branch + "/recheck")
        (answer,) = current["decisions"]
        self.assertTrue(current["accepted"])
        self.assertEqual(answer["verdict"], "pass")
        self.assertEqual(answer["evidence"][0]["execution"], methods[1]["graph"] + "/run")
        self.assertEqual(answer["proposition"], run["decisions"][0]["proposition"])
        changed = self.branch(branch, "changed", available=[{"concept": BASE + "x", "value": 8}])
        self.assertEqual(self.result("check-plan", goal=changed, candidate=[])["status"], "blocked")

    def test_unadopted_method_and_wrong_argument_cannot_decide(self):
        method = self.method("inspector")
        for name, question, adopt in [
            ("unadopted", Q, []),
            ("different", {**Q, "arguments": {"value": BASE + "other"}}, [method["graph"]]),
        ]:
            goal = self.ask_goal(name, decide=[question], adopt=adopt)
            self.assertEqual(
                self.result("check-plan", goal=goal, candidate=[method])["status"], "blocked"
            )

    def test_conflicting_assumptions_are_not_global(self):
        method = self.method("reference")
        for name, accepted in [("x", None), ("unrelated", True)]:
            goal = self.ask_goal(
                "assume" + name,
                decide=[Q],
                adopt=[method["graph"]],
                assumptions=[{"name": BASE + name, "source": str(i), "value": i} for i in [7, 8]],
            )
            plan = self.checked(goal=goal)
            run = self.result("run", plan=plan["plan_graph"], execution=goal + "/run")
            self.assertIs(run["accepted"], accepted, run)
