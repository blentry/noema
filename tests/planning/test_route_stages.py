"""Graph-level route tests."""

from fractions import Fraction
from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad

from noema.route import check_plan, propose
from noema.workflow import completed_outputs, run
from tests.support.planning import RouteFixture, call, iri, n
from tests.support.vocabulary import BASE, ProtocolCase, document


class RouteTests(RouteFixture):
    def test_stage_freezes_bound_anonymous_output_and_rechecks_numeric_fields(self):
        goal = self.goal("n:available :seed ; n:availablePort :given ; n:requires :reading")
        self.load("goal", ':given n:concept :seed ; n:portName "raw" ; n:subjectInstance :probe .')
        code = b"def run(inputs, parameters): return {'out': {'v': 1.25}, 'ok': True}"
        digest = "sha256:" + sha256(code).hexdigest()
        release = self.load(
            "release",
            f"""
            :producer a n:Component ; n:entry :compute ; n:requiresCheck :check ;
                n:requires :seed ; n:provides :measured ;
                n:inputPort [ n:concept :seed ; n:portName "seed" ; n:subjectVariable :s ] ;
                n:outputPort [ n:concept :measured ; n:portName "out" ; n:resource "consumable" ;
                    n:subjectVariable :s ; n:field [ n:pointer "/v" ; n:min 1.25 ; n:max 1.50 ;
                        n:valueType "number" ; n:unitCode "K" ] ] .
            :measured rdfs:subClassOf :reading .
            :compute a n:Bound ; n:source <urn:noema:blob:{digest}> ; n:next :check .
            :check a n:Check ; n:guardKey "ok" ; n:equals true ; n:next :end . :end a n:Final .
        """,
        )
        plan, ready = check_plan(self.db, goal, [release], candidate=[call("producer", "release")])
        self.assertEqual(ready["status"], "ready", ready["near_matches"])
        previous = NamedNode(ready["plan_graph"])
        self.db.extend(plan)
        execution = iri("observed")
        result = run(
            self.db,
            previous,
            execution,
            inputs={iri("seed").value: 1},
            load_blob={digest: code}.__getitem__,
        )
        self.assertTrue(result["accepted"], result)
        ((key, delivery),) = completed_outputs(self.db, execution, previous).items()
        port = delivery["source_port"]
        self.assertEqual(
            (key, port.graph, delivery["material"]),
            (iri("measured").value, previous, iri("probe").value),
        )
        self.assertIsInstance(port.node, NamedNode)
        self.assertEqual(
            port.facets[""], {"subjectInstance": iri("probe"), "resource": Literal("consumable")}
        )
        self.assertEqual(
            port.facets["/v"],
            {
                "min": Fraction(5, 4),
                "max": Fraction(3, 2),
                "unitCode": Literal("K"),
                "valueType": Literal("number"),
            },
        )

        successor = self.load("next-goal", ":nextGoal a n:Goal ; n:requires :measured .")
        stage = {"root_goal": goal.value, "previous_execution": execution.value}
        graph, checked = check_plan(
            self.db, successor, [previous], candidate=[], stage=stage, inherited={key: port}
        )
        root = NamedNode(checked["plan_graph"])
        self.assertEqual(checked["status"], "ready", checked["near_matches"])
        self.assertIn(Quad(root, n("previousExecution"), execution, root), graph)
        self.assertIn(Quad(root, n("rootGoalGraph"), goal, root), graph)
        self.assertIn(Quad(root, n("usesGraph"), previous, root), graph)
        (binding,) = [
            q.object for q in graph if q.subject == root and q.predicate == n("stageInput")
        ]
        for predicate, obj in (
            ("dataKey", iri("measured")),
            ("sourcePort", port.node),
            ("portGraph", previous),
            ("material", Literal(iri("probe").value)),
            ("resource", Literal("consumable")),
        ):
            self.assertIn(Quad(binding, n(predicate), obj, root), graph)
        self.db.extend(graph)
        ok = run(self.db, root, iri("received"), inputs={key: delivery["value"]})
        bad = run(self.db, root, iri("outside"), inputs={key: {"v": 2}})
        self.assertEqual((ok["status"], bad["status"], bad["steps"]), ("completed", "rejected", 0))

    def test_inherited_untyped_value_cannot_bootstrap_an_available_port_facet(self):
        goal = self.goal(
            'n:available :reading ; n:requires :reading ; n:availablePort [ n:concept :reading ; n:portName "r" ; n:min 1 ]'
        )
        stage = {"root_goal": goal.value, "previous_execution": iri("prior").value}
        for handler, args in ((propose, {}), (check_plan, {"candidate": []})):
            graph, result = handler(
                self.db, goal, [], inherited={iri("reading"): None}, stage=stage, **args
            )
            self.assertEqual(result["status"], "blocked")
            self.assertIn("inherited_port_mismatch", {x["reason"] for x in result["near_matches"]})
            self.assertFalse(any(q.predicate == n("entry") for q in graph))


"""Public multi-stage route tests."""


class StageAliasTests(ProtocolCase):
    def test_conditional_delivery_survives_renaming_another_check_and_a_third_stage(self):
        revision = BASE + "estimate/v1"
        self.publish(document(revision, '''
            :estimate a n:Component ; n:version "1" ; n:scope :bench ; n:claim :promise ;
                n:provides :Estimate ; n:entry :ask ; n:outputPort :out .
            :promise n:scope :bench ; n:statement "Estimate the reading" ;
                n:verificationMethod "Compare to observations" .
            :out a n:Port ; n:concept :Estimate ; n:portName "estimate" ; n:valueType "integer" .
            :ask a n:External ; n:question "Which reading?" ; n:resultKey "estimate" ;
                n:respondentRole "author" ; n:acceptanceBasis "Lab log" ; n:onUnable "reject" ;
                n:answerPort :out ; n:next :end . :end a n:Final .
        '''))
        first = self.result("check-plan", goal=self.goal("n:requires :Estimate", name="first"),
                            candidate=[{"component": BASE + "estimate", "graph": revision,
                                        "outputs": {"estimate": BASE + "alias"}}])
        job = {"plan": first["plan_graph"], "execution": BASE + "initial"}
        waiting = self.result("run", **job)
        conditions = ["Calibration pending"]
        response = self.result("resume", **job, answer={
            "request": waiting["request"], "respondent": BASE + "operator", "role": "author",
            "basis": "Log entry 2", "conditions": conditions, "value": 7,
        })
        self.assertEqual(response["output_conditions"], {BASE + "alias": conditions})
        self.assertEqual(response["claim_conditions"], {BASE + "promise": conditions})
        self.assertIsNone(response["accepted"])
        code = self.upload("derive.py", b"def run(d, p): return {'value': d['raw'] + 1}")
        revision = BASE + "derive/v1"
        self.publish(document(revision, f'''
            :derive a n:Component ; n:version "1" ; n:scope :bench ; n:claim :computed ;
                n:requires :Estimate ; n:provides :Computed ; n:entry :compute ;
                n:inputPort [ n:concept :Estimate ; n:portName "raw" ] ;
                n:outputPort [ n:concept :Computed ; n:portName "value" ] ; n:requiresCheck :verify .
            :computed n:scope :bench ; n:statement "Offset reading" ; n:verificationMethod "Check sum" .
            :compute a n:Bound ; n:source <urn:noema:blob:{code}> ; n:next :verify .
            :verify a n:Check ; n:guardKey "value" ; n:equals 8 ; n:next :ok . :ok a n:Final .
        '''))
        previous = job["execution"]
        for name, calls in (("second", [{"component": BASE + "derive", "graph": revision,
                                         "inputs": {"raw": BASE + "alias"}}]), ("third", [])):
            goal = self.goal("n:requires :Computed", name=name)
            plan = self.result("check-plan", goal=goal, candidate=calls, previous_execution=previous)
            self.assertEqual(plan["status"], "ready", plan)
            previous = BASE + name + "-run"
            result = self.result("run", plan=plan["plan_graph"], execution=previous)
            self.assertEqual(result["status"], "completed", result)
            self.assertEqual(result["data"][BASE + "Computed"], 8)
            self.assertIsNone(result["accepted"])
            self.assertEqual(result["output_conditions"], {BASE + "Computed": conditions})

    def test_stage_uses_predecessor_key_with_its_original_concept(self):
        raw = f"def run(inputs, parameters): return {{'{BASE}Concrete': 4, 'verified': True}}".encode()
        source = self.upload("stage.py", raw)
        revision = BASE + "producer/v1"
        self.publish(
            document(
                revision,
                f"""
            :producer a n:Component ; n:version "1" ; n:scope :bench ; n:claim :claim ;
                n:provides :Concrete ; n:entry :produce ; n:requiresCheck :verify .
            :claim n:scope :bench ; n:statement "Produces a reading" ;
                n:verificationMethod "Check fixture" .
            :produce a n:Bound ; n:source <urn:noema:blob:{source}> ; n:next :verify .
            :verify a n:Check ; n:guardKey "verified" ; n:equals true ; n:next :end .
            :end a n:Final .
        """,
            )
        )
        root_goal = self.goal("n:requires :Concrete", name="root")
        key = BASE + "reading-key"
        first = self.result(
            "check-plan",
            goal=root_goal,
            candidate=[
                {
                    "component": BASE + "producer",
                    "graph": revision,
                    "outputs": {BASE + "Concrete": key},
                }
            ],
        )
        self.assertEqual(first["status"], "ready", first)
        previous = BASE + "previous"
        result = self.result("run", plan=first["plan_graph"], execution=previous)
        self.assertEqual((result["accepted"], result["data"][key]), (True, 4), result)

        terms = BASE + "reading-types/v1"
        self.publish(document(terms, ":Concrete rdfs:subClassOf :Reading ."))
        next_goal = self.goal(f"n:requires :Reading ; n:usesGraph <{terms}>", name="successor")
        proposal = self.result("propose", goal=next_goal, previous_execution=previous)
        self.assertEqual(proposal["status"], "proposed", proposal)
        (candidate,) = proposal["candidates"]
        self.assertEqual(candidate["calls"], [])
        successor = self.result(
            "check-plan", goal=next_goal, candidate=candidate["calls"], previous_execution=previous
        )
        self.assertEqual(successor["status"], "ready", successor)
        plan = successor["plan_graph"]
        self.assertTrue(
            self.ask(
                plan,
                """
            ?p n:stageInput [ n:dataKey :reading-key ; n:actualConcept :Concrete ] ;
                n:resultBinding [
                    n:concept :Reading ; n:dataKey :reading-key ; n:actualConcept :Concrete
                ] .
        """,
            )
        )
        self.assertEqual(successor["candidates"][0]["outputs"][0]["path"][0][-1], terms)
        blocked = self.request("run", plan=plan, execution=BASE + "override", inputs={key: 9})
        self.assertIn("Cannot override inherited", blocked["error"]["message"], blocked)
        handed_off = self.result("run", plan=plan, execution=BASE + "successor-run")
        self.assertEqual((handed_off["status"], handed_off["data"][key]), ("completed", 4))
