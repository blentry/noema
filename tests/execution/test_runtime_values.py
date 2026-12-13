"""Published qualification and runtime evidence tests."""

import unittest

from pyoxigraph import NamedNode, RdfFormat

from noema.workflow import TYPE, n, run
from tests.support.assessment import CaseFixture, ex


class RuntimeValueTests(CaseFixture, unittest.TestCase):
    def load_goal(self, triples):
        graph = ex("goal-graph")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix n: <https://w3id.org/noema/> . " + triples
            ),
            format=RdfFormat.TURTLE,
            to_graph=graph,
        )
        return graph

    def ready(self, goal):
        from noema.route import check_plan, propose

        _, proposal = propose(self.db, goal, [self.graph])
        candidate = proposal["candidates"][0]["calls"]
        graph, report = check_plan(
            self.db, goal, [self.graph], candidate=candidate
        )
        self.assertEqual(report["status"], "ready", report["near_matches"])
        self.db.extend(graph)
        return report["plan_graph"]

    def test_invalid_fixed_case_output_rejected_before_oracle(self):
        self.turtle(":out n:min 1 ; n:max 5 .")
        result = self.result()  # Both implementation and reference deliver 6.
        self.assertEqual(
            (result["status"], result["stage"], result["code"]),
            ("failed", "run", "interface_mismatch"),
        )
        events = self.db.quads_for_pattern(
            None, TYPE, n("CheckEvidence"), NamedNode(result["execution"])
        )
        self.assertEqual(list(events), [])

    def test_imported_goal_input_checked_before_call_and_rejection_replays(self):
        self.turtle(
            ":component n:requires :number ; n:provides :result . "
            ':inputPort n:concept :number ; n:portName "sample" ; '
            'n:field [ n:pointer "/items/0/a~1b~0c" ; n:valueType "number" ; n:min 1 ; n:max 2 ] .'
        )
        self.replace("out", "concept", ex("result"))
        self.source("target", b'def run(values, p): return {"y": values["x"]["items"][0]["a/b~c"]}')
        goal = self.load_goal(
            ":goal a n:Goal ; n:usesGraph :revision ; n:available :number ; "
            "n:availablePort :inputPort ; n:requires :result ."
        )
        ready = self.ready(goal)
        invalid = (
            {"items": [{"a/b~c": 2.001}]},
            {"items": []},
            {"items": [{"a/b~c": True}]},
            {"items": [{"a/b~c": "2"}]},
        )
        for i, value in enumerate(invalid):
            with self.subTest(value=value):
                execution = ex(f"bad-{i}")
                outcome = run(
                    self.db,
                    ready,
                    execution,
                    inputs={ex("number").value: value},
                    load_blob=lambda _: self.fail("Invalid input reached the binding"),
                )
                self.assertEqual(
                    (outcome["status"], outcome["accepted"], outcome["steps"]),
                    ("rejected", False, 0),
                )
                self.assertIn("/items/0/a~1b~0c", outcome["material_mismatch"])
                self.assertEqual(run(self.db, ready, execution), outcome)
        for boundary in (1, 2.0):
            outcome = run(
                self.db,
                ready,
                ex(f"ok-{boundary}"),
                inputs={ex("number").value: {"items": [{"a/b~c": boundary}]}},
                load_blob=self.blobs.__getitem__,
            )
            self.assertEqual(outcome["data"][ex("result").value], boundary)
            self.assertEqual(outcome["status"], "completed")

    def test_pass_through_required_port_uses_selected_subtype_key(self):
        self.turtle(":sub <http://www.w3.org/2000/01/rdf-schema#subClassOf> :super .")
        goal = self.load_goal(
            ":goal a n:Goal ; n:available :sub ; n:requires :super ; "
            'n:availablePort [ n:concept :sub ; n:portName "raw" ; n:min 1 ] ; '
            'n:requiredPort [ n:concept :super ; n:portName "delivered" ; n:min 0 ] .'
        )
        self.assertEqual(
            run(self.db, self.ready(goal), ex("direct"), inputs={ex("sub").value: 1})["status"],
            "completed",
        )

    def test_goal_output_checked_after_resume_at_selected_key(self):
        self.load_goal(
            ":goal a n:Goal ; n:requiredPort :output ; "
            'n:requires :number . :output n:portName "reading" ; '
            'n:concept :number ; n:field [ n:pointer "/v" ; n:max 2 ] .'
        )
        self.turtle(
            ":chart a n:Plan ; n:goal :goal ; n:goalGraph :goal-graph ; "
            "n:usesGraph :goal-graph ; n:entry :ask ; "
            "n:resultBinding [ n:concept :number ; n:dataKey :specific ] . "
            ':ask a n:External ; n:resultKey :specific ; n:next :end ; '
            'n:question "What was measured?" ; n:respondentRole "author" ; '
            'n:acceptanceBasis "Recorded reading" ; n:onUnable "reject" ; '
            'n:answerPort [ n:concept :number ; n:portName "reading" ; n:valueType "object" ] .'
        )
        for i, value in enumerate(({"v": 3}, {}, {"v": 2})):
            execution = ex(f"answer-{i}")
            pending = run(self.db, ex("chart"), execution, inputs={ex("number").value: {"v": 1}})
            result = run(
                self.db,
                ex("chart"),
                execution,
                answer={
                    "request": pending["request"], "value": value, "role": "author",
                    "respondent": ex("operator").value, "basis": "Log entry 1", "conditions": [],
                },
            )
            self.assertEqual(result["status"], "completed" if value == {"v": 2} else "rejected")

    def test_python_binding_materializes_nested_pinned_parameter_blobs(self):
        from noema.workflow import BLOB, USED
        asset = b"reference bytes for an offline model"
        asset_ref = self.save(asset)
        source = (
            b"def run(inputs, parameters):\n"
            b"    asset = parameters['model']['asset']\n"
            b"    return {'length': len(asset), 'digest': __import__('hashlib').sha256(asset).hexdigest()}\n"
        )
        code_ref = self.save(source)
        self.turtle(
            "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> . "
            +
            f':start a n:Bound ; n:source <{BLOB + code_ref}> ; '
            f'n:parameters \'{{"model":{{"asset":{{"@id":"{BLOB + asset_ref}"}}}}}}\'^^rdf:JSON ; '
            'n:next :check . :check a n:Check ; n:guardKey "length" ; '
            f'n:equals {len(asset)} ; n:next :done . :done a n:Final .'
        )
        plan_graph = ex("plan")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix n: <https://w3id.org/noema/> . "
                f'<{plan_graph.value}> n:entry :start ; n:usesGraph <{self.graph.value}> .'
            ),
            format=RdfFormat.TURTLE,
            to_graph=plan_graph,
        )
        outcome = run(
            self.db,
            plan_graph,
            ex("parameter-resource"),
            load_blob=self.blobs.__getitem__,
        )
        self.assertEqual(outcome["status"], "completed")
        event = next(
            q.subject.value
            for q in self.db.quads_for_pattern(
                None, n("state"), NamedNode("urn:test:assessment:start"), ex("parameter-resource")
            )
        )
        self.assertIn(NamedNode(BLOB + asset_ref), {
            q.object for q in self.db.quads_for_pattern(NamedNode(event), USED, None, ex("parameter-resource"))
        })

    def test_python_binding_rejects_unavailable_parameter_blob(self):
        from noema.workflow import BLOB

        source = b"def run(inputs, parameters): return {'length': len(parameters['asset'])}"
        code_ref = self.save(source)
        missing = "sha256:" + "0" * 64
        self.turtle(
            "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> . "
            +
            f':start a n:Bound ; n:source <{BLOB + code_ref}> ; '
            f'n:parameters \'{{"asset":{{"@id":"{BLOB + missing}"}}}}\'^^rdf:JSON ; '
            'n:next :done . :done a n:Final .'
        )
        plan_graph = ex("missing-plan")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix n: <https://w3id.org/noema/> . "
                f'<{plan_graph.value}> n:entry :start ; n:usesGraph <{self.graph.value}> .'
            ),
            format=RdfFormat.TURTLE,
            to_graph=plan_graph,
        )
        with self.assertRaisesRegex(ValueError, "Missing pinned blob"):
            run(self.db, plan_graph, ex("missing-parameter-resource"), load_blob=self.blobs.__getitem__)
        self.assertFalse(
            list(self.db.quads_for_pattern(None, n("actionAttempt"), None, ex("missing-parameter-resource")))
        )

    def test_python_binding_stages_pinned_local_resources(self):
        from noema.workflow import BLOB, USED

        resource = b"fixed geometry and boundary data"
        resource_ref = self.save(resource)
        source = (
            b"from pathlib import Path\n"
            b"def run(inputs, parameters):\n"
            b"    asset = (Path(__file__).parent / 'resources' / 'geometry.bin').read_bytes()\n"
            b"    return {'length': len(asset)}\n"
        )
        source_ref = self.save(source)
        self.turtle(
            f':start a n:Bound ; n:source <{BLOB + source_ref}> ; '
            f'n:resource [n:name "resources/geometry.bin"; n:source <{BLOB + resource_ref}>] ; '
            'n:next :check . :check a n:Check ; n:guardKey "length" ; '
            f'n:equals {len(resource)} ; n:next :done . :done a n:Final .'
        )
        plan_graph = ex("resource-plan")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix n: <https://w3id.org/noema/> . "
                f'<{plan_graph.value}> n:entry :start ; n:usesGraph <{self.graph.value}> .'
            ),
            format=RdfFormat.TURTLE,
            to_graph=plan_graph,
        )
        execution = ex("resource-run")
        outcome = run(self.db, plan_graph, execution, load_blob=self.blobs.__getitem__)
        self.assertEqual(outcome["status"], "completed")
        bound = next(
            q.subject
            for q in self.db.quads_for_pattern(None, n("state"), ex("start"), execution)
        )
        self.assertIn(
            NamedNode(BLOB + resource_ref),
            {q.object for q in self.db.quads_for_pattern(bound, USED, None, execution)},
        )

    def test_local_resource_cannot_replace_the_pinned_entry(self):
        from noema.workflow import BLOB

        body = self.save(b"def run(v,p): return {}")
        other = self.save(b"def run(v,p): return {'replaced': True}")
        self.turtle(
            f':start a n:Bound ; n:source <{BLOB + body}> ; n:next :done ; '
            f'n:resource [n:name "./__entry__.py"; n:source <{BLOB + other}>] . '
            ':done a n:Final .'
        )
        self.load_goal(":chart n:entry :start ; n:usesGraph :revision .")
        with self.assertRaisesRegex(ValueError, "resource path"):
            run(self.db, ex("chart"), ex("collision"), load_blob=self.blobs.__getitem__)

    def test_invoke_uses_selected_revision_for_actual_values(self):
        self.turtle(":in n:max 2 .")
        other = ex("another-revision")
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . @prefix n: <https://w3id.org/noema/> . "
                ":component n:entry :other-entry ; n:inputPort :in . "
                ':in n:portName "x" ; n:concept :number ; n:max 100 . '
                ":other-entry a n:Final ."
            ),
            format=RdfFormat.TURTLE,
            to_graph=other,
        )
        self.load_goal(
            ":chart n:usesGraph :revision, :another-revision ; n:entry :call . "
            ":call a n:Invoke ; n:usesGraph :revision ; n:invokes :component ; "
            'n:input [ n:portName "x" ; n:dataKey :sample ] ; n:next :done . '
            ":done a n:Final ."
        )
        outcome = run(
            self.db,
            ex("chart"),
            ex("wrong"),
            inputs={ex("sample").value: 3},
            load_blob=lambda _: self.fail("Out-of-range input reached the binding"),
        )
        self.assertEqual((outcome["status"], outcome["accepted"]), ("rejected", False))
        self.assertTrue(
            list(self.db.quads_for_pattern(None, n("portGraph"), self.graph, ex("wrong")))
        )
        ok = run(
            self.db,
            ex("chart"),
            ex("right"),
            inputs={ex("sample").value: 2},
            load_blob=self.blobs.__getitem__,
        )
        self.assertEqual(ok["status"], "completed")
