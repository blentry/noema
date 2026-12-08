"""Read the two installed engineering graphs without invoking domain tools."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pyoxigraph import NamedNode, RdfFormat, parse
from kernal.api import dispatch
from workbench.runner import HERE, read_scenario

N = "https://w3id.org/noema/"


class WorkbenchCatalogTests(unittest.TestCase):
    def test_systems_share_one_measuring_component_revision(self):
        with TemporaryDirectory() as tmp:

            def request(action, **fields):
                reply = dispatch(Path(tmp), dict(action=action, **fields), HERE)
                self.assertNotIn("error", reply, reply)
                return reply["result"]

            pins = []
            for system in ("scale", "water"):
                scenario = read_scenario(system)
                cards = request("discover", output=scenario["output"])["candidates"]
                (card,) = [c for c in cards if c["component"] == scenario["root"]]
                graph = request("inspect", graph=card["graph"])["document"]
                pins.append(
                    {
                        q.object.value
                        for q in parse(json.dumps(graph), format=RdfFormat.JSON_LD)
                        if q.subject == NamedNode(card["component"])
                        and q.predicate == NamedNode(N + "usesGraph")
                        and "/mechatronics/measurement/version/" in q.object.value
                    }
                )
                goal = request("publish", kind="goal", file=f"scenarios/{system}/goal.json")[
                    "graph"
                ]
                plan = request("plan", goal=goal)
                self.assertEqual(plan["status"], "ready", plan)
                (selected,) = [c for c in plan["candidates"] if c["id"] == plan["selected"]]
                self.assertIn(card["graph"], selected["graphs"])
                self.assertTrue(pins[-1].issubset(selected["graphs"]))
            self.assertEqual(len(pins[0]), 1)
            self.assertEqual(*pins)

    def test_handoff_chart_maps_goal_concepts_to_local_ports_and_back(self):
        from workbench.runner import handoff_documents

        with TemporaryDirectory() as tmp:

            def request(action, **params):
                reply = dispatch(tmp, {"action": action, **params}, tmp)
                self.assertNotIn("error", reply, reply)
                return reply["result"]

            system, revision = "urn:toy:identity", "urn:toy:identity:1"
            component = {
                "@context": {"@vocab": N},
                "@id": revision,
                "@graph": [
                    {
                        "@id": system,
                        "@type": "Component",
                        "version": "1",
                        "scope": {"@id": "urn:toy:scope"},
                        "contract": {"@id": "urn:toy:contract"},
                        "entry": {"@id": "urn:toy:check"},
                        "requires": [{"@id": "urn:toy:x"}, {"@id": "urn:toy:y"}],
                        "provides": {"@id": "urn:toy:sum"},
                    },
                    {
                        "@id": "urn:toy:check",
                        "@type": "Check",
                        "guardKey": "second",
                        "equals": 7,
                        "next": {"@id": "urn:toy:end"},
                    },
                    {"@id": "urn:toy:end", "@type": "Final"},
                ],
            }
            request("publish", kind="knowledge", document=component)
            scenario = {
                "handoff": "second",
                "input_concepts": {"first": "urn:toy:x", "second": "urn:toy:y"},
                "materials": {"first": "first.json", "second": "second.json"},
                "output": "urn:toy:sum",
                "output_port": "second",
            }
            base_goal = {
                "@graph": [
                    {
                        "available": [{"@id": "urn:toy:x"}, {"@id": "urn:toy:y"}],
                        "requiresCheck": {"@id": "urn:toy:check"},
                    }
                ]
            }
            wrapper, goal = handoff_documents(
                "toy", scenario, {"component": system, "graph": revision}, base_goal
            )
            request("publish", kind="knowledge", document=wrapper)
            ref = request("publish", kind="goal", document=goal)["graph"]
            plan = request("plan", goal=ref)
            self.assertEqual(plan["status"], "ready", plan)
            execution = {"execution": "urn:toy:run", "plan": plan["plan_graph"]}
            wait = request("run", **execution, inputs={"urn:toy:x": 1})
            self.assertEqual(wait["status"], "waiting")
            result = request("resume", **execution, answer={"request": wait["request"], "value": 7})
            self.assertTrue(result["accepted"])
            self.assertEqual(result["data"]["urn:toy:sum"], 7)
