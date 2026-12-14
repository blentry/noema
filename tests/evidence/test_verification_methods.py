"""An engineering assertion must run as the exact knowledge revision the case adopted."""

import json

from pyoxigraph import Literal, NamedNode, RdfFormat

from noema import graph_workspace as ws, verifiers
from noema.assessment import assess
from noema.scope_evidence import entails
from noema.workflow import BLOB, JSON, n
from tests.support.assessment import CaseFixture, ex
from tests.support.vocabulary import ProtocolCase


METHOD = "urn:test:gain-check"
RELATION = "urn:test:gain-within-limit"
SCOPE = "urn:test:positive-gain"
SOURCE = b"""def evaluate(values, parameters):
    x, y = values["stimulus"], values["response"]
    verdict = "unknown" if x <= 0 else "pass" if y <= parameters["limit"] * x else "fail"
    return {"report": {"gain": {"verdict": verdict}}}
"""
CHECK = b"""def check(v, p):
    expected = "unknown" if v["stimulus"] <= 0 else ("fail" if v["response"] / v["stimulus"] > p["limit"] else "pass")
    return v["report"]["gain"]["verdict"] == expected
"""


class FoundationCase(CaseFixture):
    def setUp(self):
        super().setUp()
        self.revisions = [self.graph]

    def select_verifier(self, name):
        super().select_verifier(name)
        verifiers.install(self.db, self.save)
        pin = verifiers.descriptor("urn:noema:verifier:" + name)
        self.revisions.append(NamedNode(pin["graph"]))
        self.turtle(f":case n:usesGraph <{pin['graph']}> ; n:adopt <{pin['graph']}> .")

    def result(self):
        return assess(
            self.db,
            ex("case"),
            self.revisions,
            load_blob=self.blobs.__getitem__,
            save_blob=self.save,
        )


class VerificationMethodTests(ProtocolCase):
    def test_foundation_is_discoverable_and_runs_as_an_ordinary_component(self):
        relation = "urn:noema:check:measurement.within_tolerance"
        self.assertFalse(self.result("discover", relation=relation)["candidates"])
        installed = self.result("open-project", foundations=True)["foundations"]
        self.assertEqual(len(installed), 3)
        self.assertEqual(self.result("open-project", foundations=True)["foundations"], installed)
        (card,) = self.result("discover", relation=relation)["candidates"]
        self.assertEqual(card["sources"], ["project"])
        (assertion,) = card["assertions"]
        observation = "urn:noema:verification:AbsoluteErrorObservation"
        prediction = "urn:noema:verification:Prediction"
        draft = self.result(
            "draft-goal",
            goal="urn:test:guard-band",
            adopt=[card["graph"]],
            available=[
                {
                    "concept": observation,
                    "value": {"observed": "5.7", "bound": "0.2", "tolerance": "0.5"},
                },
                {"concept": prediction, "value": 6, "valueType": "number"},
            ],
            decide=[
                {
                    "relation": relation,
                    "scope": assertion["scope"],
                    "arguments": {"observation": observation, "prediction": prediction},
                }
            ],
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        plan = self.checked(goal=goal)
        self.assertEqual(plan["status"], "ready", plan)
        result = self.result("run", plan=plan["plan_graph"], execution="urn:test:guard-band-run")
        self.assertTrue(result["accepted"], result)
        (answer,) = result["decisions"]
        self.assertEqual(answer["verdict"], "pass")
        (proof,) = answer["evidence"]
        self.assertEqual(proof["graph"], card["graph"])
        self.assertTrue(proof["checks"])

    def method(self, limit=2, version="1", checker=CHECK):
        ref = self.upload("evaluate.py", SOURCE)
        spec = {
            "component": METHOD,
            "version": version,
            "scope": "Positive input, same stimulus and response units",
            "promise": "The gain does not exceed the specified limit",
            "verification": "Cross-multiply the response against the bound",
            "inputs": [
                {"name": key, "concept": ex("number").value, "valueType": "number"}
                for key in ("stimulus", "response")
            ],
            "outputs": [{"name": "report", "concept": "urn:test:gain-report"}],
            "assertions": [
                {
                    "relation": RELATION,
                    "scope": SCOPE,
                    "arguments": {"x": "stimulus", "y": "response"},
                    "output": "report",
                    "pointer": "/gain",
                }
            ],
            "execution": {
                "mode": "bound",
                "source": BLOB + ref,
                "function": "evaluate",
                "parameters": {"limit": limit},
            },
        }
        if checker:
            spec["execution"]["checker"] = {
                "source": BLOB + self.upload("check.py", checker),
                "function": "check",
                "parameters": {"limit": limit},
            }
        draft = self.result("draft-component", spec=spec)
        graph = self.publish(draft["document"])["graph"]
        return graph, ref

    def case(self, graph, ref, *, adopt=True, version="1", scope=SCOPE):
        fixture = CaseFixture()
        fixture.setUp()
        fixture.turtle(f'''
            :component n:scope :scope ; n:claim :claim ; n:requires :number ; n:provides :number .
            :in a n:Port ; n:valueType "number" ; n:encoding "json" .
            :out a n:Port ; n:valueType "number" ; n:encoding "json" .
            :offered n:valueType "number" ; n:encoding "json" .
            :goal a n:Goal ; n:requires :number .
            :claim n:predicate <{RELATION}> .
            :case n:verifier <{METHOD}> ; n:verifierVersion "{version}" ;
                n:verifierDigest "{ref}" ; n:usesGraph <{graph}> .
        ''')
        if adopt:
            fixture.replace("case", "adopt", NamedNode(graph))
        request = [
            {
                "relation": RELATION,
                "scope": scope,
                "arguments": {"x": ex("in").value, "y": ex("out").value},
            }
        ]
        fixture.replace("case", "decide", Literal(json.dumps(request), datatype=JSON))
        for key, raw in fixture.blobs.items():
            self.assertEqual(self.upload(key[7:], raw), key)
        return self.publish(json.loads(fixture.db.dump(format=RdfFormat.JSON_LD)))["graph"]

    def check_reuse(self, graph, result, verdict):
        with ws.open_workspace(self.project_workspace) as dataset:
            req_graph = ex("requirements")
            dataset.load(
                input="""
                @prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> .
                :g a n:Goal ; n:requiresEvidence :need .
                :need n:component :component ; n:componentGraph :revision ; n:claim :claim ;
                    n:axis "verification" ; n:evidenceKind "test" ; n:minGrade 2 ;
                    n:target "realization" ; n:realization "python" ; n:scope :scope .
            """,
                format=RdfFormat.TURTLE,
                to_graph=req_graph,
            )
            assessment = NamedNode(result["assessment_graph"])
            pins = [
                q.object
                for q in dataset.quads_for_pattern(assessment, n("usesGraph"), None, assessment)
            ]
            graphs = [req_graph, assessment, *pins]
            self.assertEqual(entails(dataset, ex("need"), graphs)["status"], "unknown")
            decision = entails(dataset, ex("need"), graphs, adopted=[graph])
            self.assertEqual(decision["status"], verdict, decision)
            self.assertEqual(
                entails(dataset, ex("need"), set(graphs) - {NamedNode(graph)}, adopted=[graph])[
                    "status"
                ],
                "unknown",
            )
            dataset.remove_graph(req_graph)

    def test_adopted_assertion_runs_once_and_retracts_with_its_revision(self):
        graph, ref = self.method()
        revision = self.case(graph, ref)
        params = {"case": ex("case").value, "graphs": [revision, graph]}
        result = self.result("assess", **params)
        self.assertTrue(result["positive"], result)
        self.assertEqual(result, self.result("assess", **params))
        self.assertEqual(result["verifier"]["graph"], graph)
        self.assertEqual(result["decisions"][0]["verdict"], "pass")
        self.check_reuse(graph, result, "pass")
        self.assertTrue(
            self.ask(
                result["assessment_graph"],
                f'''
            <{result["judgment"]}> n:adopt <{graph}> ; n:verifier <{METHOD}> ;
                n:verifierDigest "{ref}" ; n:evidence ?event .
            <{result["assessment_graph"]}> n:usesGraph <{graph}> ; prov:used <{BLOB + ref}> .
        ''',
            )
        )
        self.assertTrue(self.ask(result["execution"], f"?event prov:used <{BLOB + ref}> ."))
        directory = self.base / "export"
        self.result("export-bundle", roots=[result["assessment_graph"]], directory=str(directory))
        manifest = json.loads((directory / "manifest.json").read_text())
        self.assertIn(graph, {row["graph"] for row in manifest["graphs"]})
        self.assertIn(ref, {row["digest"] for row in manifest["blobs"]})
        self.assertIn(
            self.upload("checker.py", CHECK), {row["digest"] for row in manifest["blobs"]}
        )
        self.assertIn("error", self.request("assess", case=params["case"], graphs=[revision]))
        impact = self.result("impact", graph=graph)
        self.assertIn(result["assessment_graph"], impact["assessments"])
        self.result(
            "disposition",
            graph=graph,
            state="withdrawn",
            reason="test",
            request="urn:test:withdraw",
        )
        self.assertIn("error", self.request("assess", **params))

    def test_engineering_counterexample_overrides_positive_case_checker(self):
        graph, ref = self.method(limit=1)
        self.case(graph, ref)
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["positive"]), ("fail", False), result)
        self.check_reuse(graph, result, "fail")

    def test_pinned_but_unadopted_method_has_no_authority(self):
        self.case(*self.method(), adopt=False)
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["execution"]), ("unknown", None), result)

    def test_another_revision_with_same_source_is_not_the_adopted_one(self):
        self.method()
        self.case(*self.method(limit=1, version="2"), version="1")
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["execution"]), ("unknown", None), result)

    def test_a_decision_in_another_scope_cannot_substitute(self):
        self.case(*self.method(), scope="urn:test:all-real-inputs")
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["execution"]), ("unknown", None), result)

    def test_adoption_does_not_replace_an_output_check(self):
        self.case(*self.method(checker=None))
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["execution"]), ("unknown", None), result)

    def test_checker_failure_is_not_a_counterexample_to_the_tested_component(self):
        self.case(*self.method(checker=b"def check(v,p): return False"))
        result = self.result("assess", case=ex("case").value)
        self.assertEqual((result["verdict"], result["status"]), ("unknown", "blocked"), result)

    def test_ordinary_goal_uses_engineering_method_without_any_foundations(self):
        graph, _ = self.method(limit=1)
        (card,) = self.result("discover", relation=RELATION)["candidates"]
        self.assertEqual(card["graph"], graph)
        positions = {"x": "urn:test:stimulus", "y": "urn:test:response"}
        draft = self.result(
            "draft-goal",
            goal="urn:test:ask-gain",
            adopt=[graph],
            available=[
                {
                    "concept": ex("number").value,
                    "name": positions[k],
                    "valueType": "number",
                    "value": v,
                }
                for k, v in (("x", 3), ("y", 6))
            ],
            decide=[{"relation": RELATION, "scope": SCOPE, "arguments": positions}],
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        plan = self.checked(goal=goal)
        self.assertEqual(plan["status"], "ready", plan)
        job = {"plan": plan["plan_graph"], "execution": goal + "/answer"}
        result = self.result("run", **job)
        self.assertIs(result["accepted"], True, result)
        (answer,) = result["decisions"]
        self.assertEqual(answer["verdict"], "fail")
        self.assertEqual(answer["arguments"], positions)
        self.assertEqual(result, self.result("run", **job))
        self.result(
            "disposition", graph=graph, state="withdrawn", reason="test", request=goal + "/withdraw"
        )
        self.assertIn("error", self.request("run", plan=job["plan"], execution=goal + "/new"))
