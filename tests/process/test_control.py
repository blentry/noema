"""Exercise lexical control, typed questions and durable action responsibility."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import api
from noema.ledger import Ledger
from noema.model import FORMAT, references


NUMBER = {"concept": "urn:test:Number", "schema": {"type": "integer"}}


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        api.open_project(str(self.root), workspace=str(self.root))
        (self.root / "ops.py").write_text(
            "def echo(inputs, parameters):\n return inputs['value']\n"
            "def check(inputs, parameters):\n return inputs['value'] >= 0\n"
            "def decrease(inputs, parameters):\n return inputs['value'] - 1\n")

    def component(self, process, outputs, inputs=None):
        return {"format": FORMAT, "id": "urn:test:control", "version": "1",
                "title": "Control", "scope": "Explicit finite control examples",
                "inputs": inputs or {}, "outputs": outputs, "process": process, "claims": []}

    def run_step(self, name, expression, function="echo", effect="pure"):
        return {"id": name, "op": "run", "effect": effect,
                "driver": {"kind": "python", "source": "ops.py", "function": function},
                "inputs": {"value": expression}, "output_contract": (
                    {"schema": {"type": "boolean"}} if function == "check" else deepcopy(NUMBER))}

    def start(self, definition, name="start", **kwargs):
        return api.advance(str(self.root), detail=True, request=name, definition=definition, **kwargs)

    def test_switch_keeps_external_answer_conditions_and_local_scope(self):
        process = [{"id": "quote", "op": "ask", "question": "Supply a quote",
                    "purpose": "evidence", "answer": deepcopy(NUMBER)},
                   {"id": "choose", "op": "switch", "value": {"literal": True},
                    "cases": {"true": [self.run_step("copy", {"step": "quote"})]},
                    "results": {"true": {"step": "copy"}}}]
        definition = self.component(process, {"amount": {**deepcopy(NUMBER), "binding": {"step": "choose"}}})
        first = self.start(definition)
        self.assertEqual(first["status"], "waiting", first)
        question = first["questions"][0]["id"]
        final = api.advance(str(self.root), detail=True, request="answer", action="resume", run=first["run"],
            answers=[{"question": question, "value": 4, "source": "urn:test:quote",
                      "basis": "A local quotation", "conditions": ["The quotation is valid today"]}])
        self.assertEqual(final["status"], "completed", final)
        self.assertEqual(final["outputs"], {"amount": 4})
        self.assertIn("The quotation is valid today", final["conditions"])
        self.assertTrue(any(value.startswith("answer:") for value in final["conditions"]))
        frames = Ledger(self.root).frames(final["run"])
        self.assertNotIn("copy", frames["root"]["steps"])

    def test_selector_conditions_taint_a_literal_branch_result(self):
        definition = self.component([
            {"id": "choose", "op": "switch", "value": {"input": "which"},
             "cases": {"true": [], "false": []},
             "results": {"true": {"literal": 1}, "false": {"literal": 2}}},
        ], {"value": {**deepcopy(NUMBER), "binding": {"step": "choose"}}},
            {"which": {"concept": "urn:test:Choice", "schema": {"type": "boolean"}}})
        result = self.start(definition, inputs={"which": True},
                            sources={"which": {"conditions": ["Operator assumption"]}})
        self.assertEqual(result["outputs"], {"value": 1}, result)
        self.assertIn("Operator assumption", result["conditions"])

    def test_branch_child_findings_reach_root_without_fabricated_wrapper_claim(self):
        child = self.component([self.run_step("check", {"input": "x"}, "check")],
                               {"x": {**deepcopy(NUMBER), "binding": {"input": "x"}}},
                               {"x": deepcopy(NUMBER)})
        child["id"] = "urn:test:child"
        child["claims"] = [{"id": "positive", "checks": ["check"],
                            "arguments": {"x": {"input": "x"}}}]
        root = self.component([
            {"id": "choose", "op": "switch", "value": {"literal": True},
             "cases": {"true": [{"id": "child", "op": "call", "effect": "pure",
                                  "component": "#urn:test:child", "inputs": {"x": {"literal": -1}}}]},
             "results": {"true": {"step": "child", "pointer": "/x"}}},
        ], {"x": {**deepcopy(NUMBER), "binding": {"step": "choose"}}})
        root["components"] = {child["id"]: child}
        result = self.start(root)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["acceptance"]["status"], "violated", result)
        self.assertEqual([item["component"] for item in result["judgments"]], [child["id"]])

    def test_parallel_continues_available_branches_and_resumes_once(self):
        definition = self.component([
            {"id": "both", "op": "parallel", "branches": {
                "waiting": [{"id": "label", "op": "ask", "question": "Which label?",
                              "purpose": "choice", "answer": {"schema": {"type": "string"}}}],
                "ready": [self.run_step("compute", {"literal": 7})]},
             "results": {"waiting": {"step": "label"}, "ready": {"step": "compute"}}},
        ], {"both": {"concept": "urn:test:Pair", "binding": {"step": "both"}}})
        first = self.start(definition)
        self.assertEqual(first["status"], "waiting", first)
        self.assertEqual(len(first["work"]), 1)
        final = api.advance(str(self.root), detail=True, request="answer", action="resume", run=first["run"],
            answers=[{"question": first["questions"][0]["id"], "value": "chosen",
                      "source": "urn:test:person", "basis": "A choice", "conditions": []}])
        self.assertEqual(final["outputs"], {"both": {"waiting": "chosen", "ready": 7}}, final)
        self.assertEqual(final["work"], [])

    def test_repeat_restores_completed_iterations_after_a_budget_pause(self):
        definition = self.component([
            {"id": "loop", "op": "repeat", "items": {"input": "values"}, "max_iterations": 3,
             "body": [self.run_step("copy", {"item": True})], "result": {"step": "copy"}},
        ], {"values": {"concept": "urn:test:Values", "binding": {"step": "loop"}}},
            {"values": {"concept": "urn:test:Values", "schema": {"type": "array"}}})
        first = self.start(definition, inputs={"values": [3, 4, 5]}, limits={"steps": 1})
        self.assertEqual(first["status"], "limit", first)
        resumed = api.advance(str(self.root), detail=True, request="continue", action="resume", run=first["run"],
                              limits={"steps": 5})
        self.assertEqual(resumed["outputs"], {"values": [3, 4, 5]}, resumed)
        self.assertEqual(len(resumed["work"]), 2)

    def test_repeated_items_keep_the_observation_and_index_in_their_source(self):
        definition = self.component([
            {"id": "loop", "op": "repeat", "items": {"input": "values"}, "max_iterations": 2,
             "body": [self.run_step("copy", {"item": True, "pointer": "/n"})],
             "result": {"step": "copy"}},
            self.run_step("verified", {"step": "loop", "pointer": "/0"}, "check"),
        ], {"rows": {"concept": "urn:test:Rows", "binding": {"step": "loop"}}},
            {"values": {"concept": "urn:test:Samples", "schema": {"type": "array"}}})
        definition["claims"] = [{"id": "first", "checks": ["verified"], "arguments": {"rows": {"step": "loop"}}}]
        first = self.start(definition, inputs={"values": [{"n": 4}, {"n": 4}]},
                           sources={"values": {"source": "urn:test:series:A"}})
        self.assertEqual(len(first["work"]), 3, first)
        same = api.advance(str(self.root), detail=True, request="same", action="revise", base=first["run"])
        self.assertEqual([x["event"] for x in same["reused"]], [x["event"] for x in first["work"]])
        other = api.advance(str(self.root), detail=True, request="other", action="revise", base=first["run"],
                            sources={"values": {"source": "urn:test:series:B"}})
        self.assertEqual(other["outputs"]["rows"], [4, 4])
        self.assertEqual(len(other["work"]), 3)
        self.assertFalse(other["reused"])
        review = api.inspect(str(self.root), run=other["run"], current=True)["current"]
        self.assertTrue(review["integrity"]["ok"], review)
        ledger = Ledger(self.root)
        frame = ledger.frames(other["run"])["root/loop/0"]
        frame["sources"]["item"]["pointer"] = "/1"
        ledger.save_frame(other["run"], "root/loop/0", frame)
        review = api.inspect(str(self.root), run=other["run"], current=True)["current"]
        self.assertFalse(review["integrity"]["ok"])
        self.assertEqual(review["now"][0]["verdict"], "unknown")

    def test_bounded_self_recursion_executes_only_selected_branch(self):
        definition = self.component([
            {"id": "positive", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "ops.py", "function": "check"},
             "inputs": {"value": {"input": "n"}}},
            {"id": "branch", "op": "switch", "value": {"step": "positive"},
             "cases": {"true": [self.run_step("decrease", {"input": "n"}, "decrease"),
                 {"id": "recurse", "op": "call", "component": "self", "effect": "pure",
                  "inputs": {"n": {"step": "decrease"}}}], "false": []},
             "results": {"true": {"step": "recurse", "pointer": "/result"}, "false": {"input": "n"}}},
        ], {"result": {**deepcopy(NUMBER), "binding": {"step": "branch"}}}, {"n": deepcopy(NUMBER)})
        result = self.start(definition, inputs={"n": 2}, limits={"depth": 5})
        self.assertEqual(result["outputs"], {"result": -1}, result)

    def test_consumption_ends_a_state_and_simulation_has_a_separate_ledger(self):
        (self.root / "measure.py").write_text("def run(inputs, parameters):\n return 7\n")
        sample = {"concept": "urn:test:Sample", "schema": {"type": "object"},
                  "resource": {"mode": "consumable"}}
        definition = self.component([{
            "id": "measure", "op": "run", "effect": "external", "driver": {
                "kind": "python", "source": "measure.py"}, "inputs": {"sample": {"input": "sample"}},
        }], {"value": {**deepcopy(NUMBER), "binding": {"step": "measure"}}}, {"sample": sample})
        inputs = {"sample": {"object_id": "urn:test:sample", "state": "urn:test:fresh"}}
        first = self.start(definition, inputs=inputs)
        self.assertEqual(first["status"], "completed", first)
        second = self.start(definition, name="again", inputs=inputs)
        self.assertEqual(second["status"], "failed", second)
        self.assertEqual(second["work"], [])
        simulated = self.start(definition, name="simulation", inputs=inputs, simulation=True)
        self.assertEqual(simulated["status"], "completed", simulated)

    def test_uncertain_external_action_keeps_its_reservation_until_observed(self):
        (self.root / "measure.py").write_text(
            "def run(inputs, parameters):\n raise RuntimeError('device disconnected')\n")
        sample = {"concept": "urn:test:Sample", "schema": {"type": "object"},
                  "resource": {"mode": "exclusive"}}
        definition = self.component([{
            "id": "measure", "op": "run", "effect": "external", "driver": {
                "kind": "python", "source": "measure.py"}, "inputs": {"sample": {"input": "sample"}},
        }, self.run_step("valid", {"step": "measure"}, "check")],
            {"value": {**deepcopy(NUMBER), "binding": {"step": "measure"}}}, {"sample": sample})
        definition["claims"] = [{"id": "nonnegative", "checks": ["valid"],
                                 "arguments": {"value": {"step": "measure"}}}]
        inputs = {"sample": {"object_id": "urn:test:instrument", "state": "urn:test:ready"}}
        first = self.start(definition, inputs=inputs)
        self.assertEqual(first["status"], "failed", first)
        another = self.start(definition, name="competing", inputs=inputs)
        self.assertEqual(another["status"], "failed", another)
        waiting = api.advance(str(self.root), detail=True, request="resume", action="resume", run=first["run"])
        self.assertEqual(waiting["status"], "waiting", waiting)
        outcome = api.advance(str(self.root), detail=True, request="observed", action="resume", run=first["run"],
            answers=[{"question": waiting["questions"][0]["id"], "value": 7,
                      "source": "urn:test:device-log", "basis": "Recovered measurement log",
                      "conditions": ["Recovered observation"]}])
        self.assertEqual(outcome["outputs"], {"value": 7}, outcome)
        self.assertEqual([item["step"] for item in outcome["work"]], ["root/valid"])
        self.assertIn("Recovered observation", outcome["conditions"])
        review = api.inspect(str(self.root), run=first["run"], current=True)["current"]
        self.assertTrue(review["integrity"]["ok"], review["integrity"])
        self.assertEqual(review["now"][0]["verdict"], "conditional")
        withdrawn = api.operate(str(self.root), operation="recheck", arguments={
            "run": first["run"], "withdrawn": ["urn:test:device-log"]})
        self.assertEqual(withdrawn["now"][0]["verdict"], "unknown")

    def test_business_field_names_cannot_be_interpreted_as_selectors(self):
        definition = self.component([self.run_step("value", {"literal": 9}),
            {"id": "copy", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "ops.py", "function": "echo"},
             "inputs": {"value": {"object": {"input": {"step": "value"},
                 "environment": {"environment": "value"}, "step": {"literal": "label"}}}}},
        ], {"result": {"concept": "urn:test:Record", "binding": {"step": "copy"}}})
        result = self.start(definition)
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"]["result"]["input"], 9)
        self.assertEqual(result["outputs"]["result"]["step"], "label")
        self.assertEqual(references(definition["process"][1]["inputs"]["value"]), {("step", "value")})

    def test_a_business_file_field_with_other_data_remains_plain_json(self):
        record = {"concept": "urn:test:Record", "schema": {"type": "object"}}
        definition = self.component([{
            "id": "copy", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "ops.py", "function": "echo"},
            "inputs": {"value": {"input": "record"}},
        }], {"record": {**record, "binding": {"step": "copy"}}}, {"record": record})
        value = {"file": "A domain label with no local path", "purpose": "catalog entry"}
        result = self.start(definition, inputs={"record": value})
        self.assertEqual(result["outputs"], {"record": value}, result)


if __name__ == "__main__":
    unittest.main()
