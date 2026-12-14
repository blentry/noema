"""A compact component is a draft of one native knowledge graph, not a publication."""

import unittest

from pyoxigraph import Store

from noema import authoring
from noema.graph_workspace import jsonld
from tests.support.vocabulary import BASE, PREFIXES, ProtocolCase


def spec(**changes):
    return {
        "component": BASE + "pair",
        "version": "1",
        "scope": "Two readings from one calibration run",
        "promise": "Deliver two independent corrected readings",
        "verification": "Compare both readings with the reference",
        "inputs": [
            {"name": "left", "concept": BASE + "Reading", "subjectVariable": BASE + "site"},
            {
                "name": "right", "concept": BASE + "Reading", "subjectInstance": BASE + "other",
                "differentFromPort": "left", "sameSourceAs": "left", "requireActivity": True,
                "requiredComponent": BASE + "probe", "requiredGraph": BASE + "probe:2",
            },
        ],
        "outputs": [
            {"name": "a", "concept": BASE + "Result"},
            {"name": "b", "concept": BASE + "Result"},
            {
                "name": "model", "concept": BASE + "Model", "projectFrom": "a",
                "pointer": "/value/model",
                "fields": [{"pointer": "/mass", "valueType": "number", "unitCode": "kg"}],
            },
        ],
        **changes,
    }


class ComponentDraftTests(unittest.TestCase):
    def test_state_and_typed_field_facets_apply_to_positions(self):
        inputs = [{
            "name": "buffer", "concept": BASE + "Buffer", "resource": "exclusive",
            "resourceState": BASE + "empty", "property": "capacity",
            "fields": [{"pointer": "/capacity", "min": 0, "sourcePointer": "/limit"}],
        }]
        graph = Store()
        graph.extend(jsonld(authoring.draft(graph, spec=spec(inputs=inputs))["document"]))
        self.assertTrue(graph.query('''ASK { GRAPH :pair:1 {
            :pair n:inputPort [n:resource "exclusive"; n:resourceState :empty; n:property "capacity";
              n:field [n:pointer "/capacity"; n:min 0; n:sourcePointer "/limit"]] .
        } }''', prefixes=PREFIXES))

    def test_invalid_ports_sources_and_lost_constraints_reject_the_draft(self):
        port = {"name": "same", "concept": BASE + "Model"}
        bad = [
            spec(inputs=[port, port]), spec(outputs=[]), spec(inputs=[dict(port, unit="kg")]),
            spec(inputs=[dict(port, differentFromPort="missing")]),
            spec(inputs=[dict(port, requireActivity="true")]),
            spec(inputs=[dict(port, min=3, max=2)]), spec(inputs=[dict(port, resource="unspecified")]),
            spec(outputs=[port, dict(port, name="bad", projectFrom="same")]),
            spec(outputs=[dict(port, projectFrom="same", pointer="/v")]),
            spec(execution={"mode": "bound", "function": "run", "source": "local.py"}),
            spec(dependencies=[]), spec(sources="incorrect"),
        ]
        for invalid in bad:
            with self.subTest(spec=invalid), self.assertRaises(ValueError):
                authoring.draft(Store(), spec=invalid)

    def test_named_open_requirements_and_distinct_outputs_preserve_their_relationships(self):
        project = Store()
        result = authoring.draft(project, spec=spec())
        self.assertEqual(len(project), 0)
        self.assertEqual(result["component"], BASE + "pair")
        self.assertEqual(result["graph"], BASE + "pair:1")
        graph = Store()
        graph.extend(jsonld(result["document"]))
        self.assertTrue(graph.query("""ASK { GRAPH :pair:1 {
            :pair a n:Component ; n:requires :Reading ; n:provides :Result, :Model ;
                n:inputPort ?l, ?r ; n:outputPort ?a, ?b, ?model ; n:claim ?claim .
            ?claim n:verificationMethod "Compare both readings with the reference" .
            ?l n:portName "left" ; n:subjectVariable :site .
            ?r n:portName "right" ; n:subjectInstance :other ; n:requireActivity true ;
                n:requiredComponent :probe ; n:requiredGraph :probe:2 ;
                n:differentFromPort ?l ; n:sameSourceAs ?l .
            ?a n:portName "a" ; n:concept :Result . ?b n:portName "b" ; n:concept :Result .
            ?model n:portName "model" ; n:projectFrom ?a ; n:pointer "/value/model" ;
                n:field [n:pointer "/mass"; n:unitCode "kg"; n:valueType "number"] .
            FILTER (?a != ?b)
            FILTER NOT EXISTS { :pair n:entry ?step }
        } }""", prefixes=PREFIXES))


class RunnableDraftTests(ProtocolCase):
    def test_two_same_concept_outputs_and_a_projection_use_only_two_function_results(self):
        source = self.upload("produce.py", b"""def produce(inputs, params):
    return {'a': {'value': {'model': {'mass': 2}}}, 'b': {'value': {'model': {'mass': 4}}}}
""")
        declaration = spec(inputs=[], execution={
            "mode": "bound", "source": "urn:noema:blob:" + source, "function": "produce",
        })
        draft = self.result("draft-component", spec=declaration)
        self.publish(draft["document"])
        keys = {p["name"]: BASE + p["name"] for p in declaration["outputs"]}
        goal = self.result("draft-goal", goal=BASE + "both", requires=[
            {"name": keys[p["name"]], "concept": p["concept"]} for p in declaration["outputs"]
        ])
        call = {"component": draft["component"], "graph": draft["graph"], "outputs": keys}
        checked = self.result("check-plan", goal=self.publish(goal["document"], "goal")["graph"],
                              candidate=[call])
        self.assertEqual(checked["status"], "ready", checked)
        run = self.result("run", plan=checked["plan_graph"], execution=BASE + "read")
        self.assertEqual(run["status"], "completed", run)
        self.assertEqual(run["data"][keys["a"]]["value"]["model"], {"mass": 2})
        self.assertEqual(run["data"][keys["b"]]["value"]["model"], {"mass": 4})
        self.assertEqual(run["data"][keys["model"]], {"mass": 2})

    def test_bound_function_and_independent_checker_execute_on_the_published_graph(self):
        code = self.upload("pair.py", b"""def solve(values, settings):
    return {'sum': values['left'] + values['right'], 'scaled': values['left'] * settings['k']}
""")
        check = self.upload("criterion.py", b"""def verify(values, settings):
    return (values['sum'] == values['left'] + values['right']
            and values['scaled'] == settings['target'])
""")
        def integer(name):
            return {"name": name, "concept": BASE + name, "valueType": "integer"}

        declaration = spec(
            inputs=[integer("left"), integer("right")], outputs=[integer("sum"), integer("scaled")],
            execution={
                "mode": "bound", "source": "urn:noema:blob:" + code, "function": "solve",
                "parameters": {"k": 5},
                "checker": {
                    "source": "urn:noema:blob:" + check, "function": "verify",
                    "parameters": {"target": 15},
                },
            },
        )
        result = self.result("draft-component", spec=declaration)
        self.assertNotIn(result["graph"], self.result("inspect")["graphs"])
        self.publish(result["document"])
        goal = self.result(
            "draft-goal", goal=BASE + "goal", requires=[BASE + "sum", BASE + "scaled"],
            available=[{"concept": BASE + "left", "value": 3, "parameter": True},
                       {"concept": BASE + "right", "value": 4}],
        )
        plan = self.checked(goal=self.publish(goal["document"], "goal")["graph"])
        self.assertEqual(plan["status"], "ready", plan)
        run = self.result("run", plan=plan["plan_graph"], execution=BASE + "ok", inputs=goal["inputs"])
        self.assertTrue(run["accepted"], run)
        self.assertEqual(run["data"][BASE + "sum"], 7)
        self.assertEqual(run["data"][BASE + "scaled"], 15)
        rejected = self.result("run", plan=plan["plan_graph"], execution=BASE + "wrong",
                               inputs={**goal["inputs"], BASE + "left": 2})
        self.assertFalse(rejected["accepted"], rejected)
