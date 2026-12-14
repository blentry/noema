"""Exercise the public RDF workflow interface through memory and on-disk Stores."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from noema import workflow
from tests.support.workflow import BLOB, EXEC, KNOWLEDGE, N, PLAN, PREFIX, PROV, chart, digest, objects
from noema.workflow import WorkflowError, run


HANDOFF = '''n:question "What is the reading?" ; n:respondentRole "author" ;
    n:acceptanceBasis "Read the instrument log" ; n:onUnable "reject" ;
    n:answerPort [ n:concept :Reading ; n:portName "reading" ]'''


def reply(request, value):
    return {
        "request": request,
        "respondent": "urn:test:operator",
        "role": "author",
        "basis": "Instrument log, line 2",
        "conditions": [],
        "value": value,
    }

class GraphWorkflowTests(unittest.TestCase):
    def test_handoff_reports_question_and_validates_answer_before_consuming_it(self):
        db = chart("""
            :start a n:External ; n:question "Which calibration profile?" ;
                n:respondentRole "author" ; n:acceptanceBasis "Calibration sheet" ;
                n:onUnable "reject" ; n:input [ n:portName "serial" ; n:dataKey "id" ] ;
                n:answerPort :port ; n:resultKey "profile" ; n:next :done .
            :port n:concept :Profile ; n:portName "profile" ; n:valueType "integer" ;
                n:min 0 ; n:max 2 . :done a n:Final .
        """)
        waiting = run(db, PLAN, EXEC, inputs={"id": 12, "other": "unrelated"})
        (handoff,) = waiting["handoffs"]
        self.assertEqual(handoff["concept"], "urn:test:Profile")
        self.assertEqual(handoff["question"], "Which calibration profile?")
        self.assertEqual(handoff["context"], {"serial": 12})
        self.assertEqual(handoff["respondent_roles"], ["author"])
        self.assertEqual(handoff["acceptance_basis"], "Calibration sheet")
        self.assertEqual(handoff["on_unable"], "reject")
        self.assertEqual(handoff["answer_port"]["port"], "urn:test:port")
        self.assertEqual(handoff["answer_port"]["facets"][""], {
            "valueType": "integer", "min": "0", "max": "2",
        })
        answer = reply(handoff["request"], 3)
        with self.assertRaisesRegex(ValueError, "bounds"):
            run(db, PLAN, EXEC, answer=answer)
        self.assertEqual(run(db, PLAN, EXEC)["handoffs"], [handoff])
        self.assertEqual(run(db, PLAN, EXEC, answer=answer | {"value": 2})["status"], "completed")

    def test_data_and_independent_claim_checker_use_the_pinned_bytes(self):
        material = b'{"x": 3}\n'
        checker = b"def verify(data, params): return data['item']['x'] == params['expected']"
        blobs = {digest(v): v for v in (material, checker)}
        db = chart(
            f"""
            :start a n:Data ; n:source <{BLOB + digest(material)}> ; n:mediaType "application/json" ;
                n:resultKey "item" ; n:next :verify .
            :verify a n:Check ; n:claim :claim ; n:evidence :fixture ; n:next :done .
            :claim n:checker :oracle ; n:hasParameter [ n:key "expected"; n:value 3 ] .
            :oracle n:source <{BLOB + digest(checker)}> ; n:function "verify"; n:evidenceKind "test" .
            :done a n:Final .
        """,
            header=":plan n:requiresCheck :verify .",
        )
        result = run(db, PLAN, EXEC, load_blob=blobs.__getitem__)
        self.assertEqual(result["data"], {"item": {"x": 3}})
        self.assertTrue(result["accepted"])
        event = objects(db, result["judgment"], N + "evidence").pop().value
        self.assertEqual(objects(db, event, N + "claim"), {NamedNode("urn:test:claim")})
        self.assertEqual(objects(db, event, N + "evidenceKind"), {Literal("test")})
        self.assertLessEqual(
            {
                NamedNode(BLOB + digest(checker)),
                NamedNode("urn:test:oracle"),
                NamedNode("urn:test:fixture"),
            },
            objects(db, event, PROV + "used"),
        )
        # The published check supplies test evidence. A successful return alone
        # cannot fulfill a claim explicitly requiring a different kind or grade.
        for prop, value in (("evidenceKind", Literal("measurement")), ("minGrade", Literal(3))):
            term = Quad(
                NamedNode("urn:test:claim"), NamedNode(N + prop), value, NamedNode(KNOWLEDGE)
            )
            db.add(term)
            other = EXEC + "/" + prop
            rejected = run(db, PLAN, other, load_blob=blobs.__getitem__)
            self.assertEqual(rejected["status"], "rejected")
            e = objects(db, rejected["judgment"], N + "evidence", other).pop().value
            self.assertEqual(objects(db, e, N + "outcome", other), {Literal("unknown")})
            db.remove(term)

    def test_invoke_resolves_the_named_component_revision(self):
        db = chart(f"""
            :start a n:Invoke ; n:invokes :component ; n:usesGraph :rev2 ; n:next :end .
            :component n:entry :wrong . :wrong a n:External ; {HANDOFF} ; n:resultKey "wrong"; n:next :end .
            :end a n:Final .
        """)
        db.load(
            input=PREFIX + ":component n:entry :ok . :ok a n:Final .",
            format=RdfFormat.TURTLE,
            to_graph=NamedNode("urn:test:rev2"),
        )
        with self.assertRaisesRegex(WorkflowError, "unpinned revision"):
            run(db, PLAN, EXEC)
        db.add(
            Quad(
                NamedNode(PLAN),
                NamedNode(N + "usesGraph"),
                NamedNode("urn:test:rev2"),
                NamedNode(PLAN),
            )
        )
        self.assertEqual(run(db, PLAN, EXEC)["status"], "completed")

    def test_each_invocation_must_supply_its_own_required_evidence(self):
        db = chart("""
            :start a n:Invoke ; n:invokes :sub ; n:next :again ;
                n:input [ n:portName "verify"; n:dataKey "first" ] .
            :again a n:Invoke ; n:invokes :sub ; n:next :done ;
                n:input [ n:portName "verify"; n:dataKey "second" ] .
            :sub n:entry :guard ; n:requiresCheck :check .
            :guard a n:Guard ; n:guardKey "verify"; n:equals true; n:then :check ; n:else :return .
            :check a n:Check ; n:guardKey "verify"; n:equals true; n:next :return .
            :return a n:Final . :done a n:Final .
        """)
        first = run(db, PLAN, EXEC, inputs={"first": True, "second": False}, max_steps=3)
        self.assertEqual(first["status"], "limit")
        second = run(db, PLAN, EXEC)
        self.assertEqual(second["status"], "rejected")
        self.assertEqual(
            objects(db, second["judgment"], N + "missingCheck"), {NamedNode("urn:test:check")}
        )

    def test_nested_call_loop_guard_binding_check_and_lineage(self):
        source = b"""from .arithmetic import add
def increment(inputs, parameters, *, action_key):
    assert action_key.startswith('urn:noema:workflow:')
    return {'answer': add(inputs['x'], parameters['by'])}
"""
        module = b"def add(x, y): return x + y"
        checker = b"def check(values, params): return values['y'] == 6"
        blobs = {digest(v): v for v in (source, module, checker)}
        db = chart(
            f"""
            :start a n:Invoke ; n:invokes :outer ; n:next :verify ;
                n:input [ n:portName "local"; n:dataKey :Count ] ;
                n:output [ n:portName "local"; n:dataKey :Total ] .
            :outer a n:Component, n:ResearchMethod ; n:entry :outerEntry .
            :outerEntry a n:Invoke ; n:invokes :inner ; n:next :endOuter .
            :inner n:entry :loop .
            :loop a n:Loop ; n:maxIterations 3 ; n:body :add ; n:next :branch .
            :add a n:Bound ; n:source <{BLOB + digest(source)}> ; n:function "increment" ;
                n:module [ n:name "arithmetic"; n:source <{BLOB + digest(module)}> ] ;
                n:parameters '{{"by":2}}'^^<http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON> ;
                n:input [ n:portName "x"; n:dataKey "local" ] ;
                n:output [ n:portName "answer"; n:dataKey "local" ] ; n:next :loop .
            :branch a n:Guard ; n:guardKey "local"; n:equals 6 ; n:then :endInner ; n:else :bad .
            :bad a n:Check ; n:guardKey "local" ; n:equals -1 ; n:next :endInner .
            :endInner a n:Final . :endOuter a n:Final .
            :verify a n:Check ; n:source <{BLOB + digest(checker)}> ;
                n:input [ n:portName "y"; n:dataKey :Total ] ; n:next :done .
            :done a n:Final .
        """,
            header=":plan n:requiresCheck :verify .",
        )
        initial = {"urn:test:Count": 0, "retain": "yes"}
        limited = run(db, PLAN, EXEC, inputs=initial, load_blob=blobs.__getitem__, max_steps=5)
        self.assertEqual((limited["status"], limited["steps"]), ("limit", 5))
        result = run(db, PLAN, EXEC, load_blob=blobs.__getitem__)
        self.assertEqual(result["status"], "completed")
        self.assertIs(result["accepted"], True)
        self.assertEqual(result["data"], {**initial, "urn:test:Total": 6})
        event = next(iter(objects(db, result["judgment"], N + "evidence"))).value
        self.assertIn(NamedNode(BLOB + digest(checker)), objects(db, event, PROV + "used"))
        six = NamedNode(BLOB + digest(b"6"))
        self.assertIn(six, objects(db, event, PROV + "used"))
        steps = [
            q.subject.value
            for q in db.quads_for_pattern(
                None, NamedNode(N + "state"), NamedNode("urn:test:add"), NamedNode(EXEC)
            )
            if objects(db, q.subject.value, N + "actionKey")
        ]
        self.assertEqual(len(steps), 3)
        self.assertIn(six, set.union(*(objects(db, e, PROV + "generated") for e in steps)))
        for e in steps:
            self.assertIn(NamedNode(BLOB + digest(module)), objects(db, e, PROV + "used"))
        size = len(db)
        self.assertEqual(run(db, PLAN, EXEC), result)
        self.assertEqual(len(db), size)

    def test_fork_join_with_simultaneous_handoffs_and_disk_recovery(self):
        with TemporaryDirectory() as folder:
            db = chart(
                f"""
                :start a n:Fork ; n:branch :left, :right ; n:join :join .
                :left a n:External ; {HANDOFF} ; n:resultKey "a"; n:next :join .
                :right a n:Invoke ; n:invokes :sub ; n:next :join .
                :sub n:entry :ask . :ask a n:External ; {HANDOFF} ; n:resultKey "b"; n:next :returned .
                :returned a n:Final . :join a n:Join ; n:next :check .
                :check a n:Check ; n:guardKey "a"; n:equals 2 ; n:next :final .
                :final a n:Final .
            """,
                db=Store(folder),
            )
            waiting = run(db, PLAN, EXEC)
            self.assertEqual(waiting["status"], "waiting")
            self.assertEqual(len(waiting["requests"]), 2)
            before = len(db)
            self.assertEqual(run(db, PLAN, EXEC), waiting)
            self.assertEqual(len(db), before)
            db.flush()
            del db
            db = Store(folder)

            a, b = waiting["requests"]
            second = reply(b, 8)
            resume = run(db, PLAN, EXEC, answer=second)
            self.assertEqual(resume["requests"], [a])
            before = len(db)
            self.assertEqual(run(db, PLAN, EXEC, answer=second), resume)
            self.assertEqual(len(db), before)
            with self.assertRaisesRegex(WorkflowError, "Conflicting"):
                run(db, PLAN, EXEC, answer=reply(b, 9))
            first = reply(a, 2)
            final = run(db, PLAN, EXEC, answer=first)
            self.assertEqual(final["data"], {"a": 2, "b": 8})
            self.assertTrue(final["accepted"])
            self.assertEqual(run(db, PLAN, EXEC, answer=first), final)

    def test_check_rejection_missing_check_and_unchecked_result(self):
        source = b"def check(inputs, params): return None"
        db = chart(
            f"""
            :start a n:Guard ; n:guardKey "test"; n:equals true ; n:then :test ; n:else :done .
            :test a n:Check ; n:source <{BLOB + digest(source)}> ; n:next :done .
            :done a n:Final .
        """,
            header=":plan n:requiresCheck :test .",
        )
        skipped = run(db, PLAN, EXEC, inputs={"test": 1})
        self.assertEqual(skipped["status"], "rejected")
        self.assertFalse(skipped["accepted"])
        self.assertEqual(
            objects(db, skipped["judgment"], N + "missingCheck"), {NamedNode("urn:test:test")}
        )
        unknown = run(db, PLAN, "urn:test:new", inputs={"test": True}, load_blob=lambda ref: source)
        self.assertEqual(unknown["status"], "rejected")
        evidence = objects(db, unknown["judgment"], N + "evidence", "urn:test:new").pop()
        self.assertEqual(
            objects(db, evidence.value, N + "outcome", "urn:test:new"), {Literal("unknown")}
        )
        db = chart(":start a n:Final .")
        self.assertIsNone(run(db, PLAN, EXEC)["accepted"])

    def test_failed_branch_cannot_be_revived_by_answering_another_branch(self):
        db = chart(f"""
            :start a n:Fork ; n:branch :a, :b ; n:join :j .
            :a a n:External ; {HANDOFF} ; n:resultKey "value"; n:next :j .
            :b a n:Check ; n:guardKey "value"; n:equals true ; n:next :j .
            :j a n:Join ; n:next :done . :done a n:Final .
        """)
        limited = run(db, PLAN, EXEC, max_steps=2)
        rejected = run(db, PLAN, EXEC)
        self.assertEqual(rejected["status"], "rejected")
        with self.assertRaisesRegex(WorkflowError, "terminal"):
            run(db, PLAN, EXEC, answer=reply(limited["request"], True))
        self.assertEqual(run(db, PLAN, EXEC), rejected)

    def test_validates_all_scoped_paths_before_first_action(self):
        invalid = [
            (":start a n:Step ; n:next :missing .", "executable type"),
            (":start a n:Final, n:Guard .", "executable type"),
            (":start a n:Step ; n:next :a, :b .", "next"),
            (":start a n:Final ; n:next :else .", "unexpected next"),
            (":start a n:Step ; n:next :start .", "Unbounded"),
            (
                ":start a n:Invoke ; n:invokes :self; n:next :done . :self n:entry :start . "
                ":done a n:Final .",
                "recursive",
            ),
            (":start a n:Loop ; n:body :start; n:next :end ; n:maxIterations true .", "integer"),
            (
                ":start a n:Guard ; n:guardKey 'x'; n:equals true; n:then :done ; n:else :bad . "
                ":done a n:Final . :bad a n:Join; n:next :done .",
                "outside its fork",
            ),
            (
                ":start a n:Fork ; n:branch :end, :b ; n:join :j . :end a n:Final . "
                ":b a n:Step; n:next :j . :j a n:Join; n:next :end .",
                "before required return",
            ),
        ]
        for states, problem in invalid:
            with self.subTest(states=states):
                db = chart(states)
                db.add(
                    Quad(
                        NamedNode("urn:test:missing"),
                        NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
                        NamedNode(N + "Final"),
                        NamedNode("urn:test:unselected"),
                    )
                )
                with self.assertRaisesRegex(WorkflowError, problem):
                    run(db, PLAN, EXEC)
                self.assertFalse(db.contains_named_graph(NamedNode(EXEC)))

    def test_execution_identity_graph_collision_and_immutable_pins(self):
        db = chart(f":start a n:External ; {HANDOFF} ; n:resultKey 'result' ; n:next :done . :done a n:Final .")
        with self.assertRaisesRegex(WorkflowError, "collides"):
            run(db, PLAN, KNOWLEDGE)
        db.add_graph(NamedNode("urn:test:unrelated"))
        with self.assertRaisesRegex(WorkflowError, "already exists"):
            run(db, PLAN, "urn:test:unrelated")
        waiting = run(db, PLAN, EXEC, inputs={"id": "x"})
        with self.assertRaisesRegex(WorkflowError, "initial inputs"):
            run(db, PLAN, EXEC, inputs={"id": "new"})
        db.add(
            Quad(
                NamedNode("urn:test:start"),
                NamedNode(N + "next"),
                NamedNode("urn:test:bad"),
                NamedNode("urn:test:other"),
            )
        )
        self.assertEqual(run(db, PLAN, EXEC), waiting)
        db.add(
            Quad(
                NamedNode("urn:test:done"),
                NamedNode(N + "note"),
                Literal("new revision"),
                NamedNode(KNOWLEDGE),
            )
        )
        with self.assertRaisesRegex(WorkflowError, "different plan revision"):
            run(db, PLAN, EXEC)

    def test_pinned_binary_data_results_and_source_checksum(self):
        source = b"def run(values, params): return {'binary': values['raw'][::-1]}"
        material = bytes([0, 255, 7])
        blobs = {digest(v): v for v in (source, material)}

        def save(value):
            ref = digest(value)
            blobs[ref] = value
            return ref

        db = chart(
            f":start a n:Bound ; n:source <{BLOB + digest(source)}> ; n:next :end . :end a n:Final ."
        )
        inputs = {"raw": {"@id": BLOB + digest(material)}}
        with self.assertRaisesRegex(WorkflowError, "do not match"):
            run(db, PLAN, EXEC, inputs=inputs, load_blob=lambda ref: b"wrong", save_blob=save)
        result = run(db, PLAN, EXEC, load_blob=blobs.__getitem__, save_blob=save)
        self.assertEqual(result["data"]["binary"], {"@id": BLOB + digest(material[::-1])})
        self.assertEqual(blobs[digest(material[::-1])], material[::-1])
        event = next(
            q.subject.value
            for q in db.quads_for_pattern(
                None,
                NamedNode(PROV + "generated"),
                NamedNode(BLOB + digest(material[::-1])),
                NamedNode(EXEC),
            )
        )
        self.assertIn(NamedNode(BLOB + digest(material)), objects(db, event, PROV + "used"))

    def test_bound_runtime_dependency_is_required_and_fingerprinted(self):
        source = b"def run(values, params): return {'done': True}"
        db = chart(f"""
            :start a n:Bound ; n:source <{BLOB + digest(source)}> ; n:next :end ;
                n:environmentFile "NOEMA_WORKFLOW_TEST_CALIBRATION" .
            :end a n:Final .
        """)
        with TemporaryDirectory() as folder:
            path = Path(folder, "calibration")
            with patch.dict(os.environ, NOEMA_WORKFLOW_TEST_CALIBRATION=str(path)):
                with self.assertRaisesRegex(WorkflowError, "dependency is unavailable"):
                    run(db, PLAN, EXEC, load_blob=lambda _: source)
                path.write_bytes(b"calibration-v1")
                self.assertEqual(
                    run(db, PLAN, EXEC, load_blob=lambda _: source)["status"], "completed"
                )
        dep = NamedNode(BLOB + digest(b"calibration-v1"))
        self.assertTrue(
            list(db.quads_for_pattern(None, NamedNode(PROV + "used"), dep, NamedNode(EXEC)))
        )

    def test_crash_window_preserves_action_key_and_concurrent_retry(self):
        # The source logs attempts. An output-store failure simulates interruption
        # after the effect but before the RDF state transition has committed.
        with TemporaryDirectory() as directory:
            log = Path(directory, "attempts")
            source = b"""from pathlib import Path
def run(data, params, *, action_key):
    with Path(data['path']).open('a') as stream:
        print(action_key, file=stream)
    return {'ok': True}
"""
            db = chart(f"""
                :start a n:Step ; n:next :write .
                :write a n:Bound; n:source <{BLOB + digest(source)}>; n:next :end . :end a n:Final .
            """)
            with self.assertRaises(OSError):
                run(
                    db,
                    PLAN,
                    EXEC,
                    inputs={"path": str(log)},
                    load_blob=lambda _: source,
                    save_blob=unavailable_blob_store,
                )
            self.assertEqual(run(db, PLAN, EXEC, max_steps=1)["status"], "limit")
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [
                    pool.submit(run, db, PLAN, EXEC, load_blob=lambda _: source) for _ in range(2)
                ]
                first, second = (f.result() for f in futures)
            self.assertEqual(first, second)
            attempts = log.read_text().splitlines()
            self.assertEqual(len(attempts), 2)
            self.assertEqual(len(set(attempts)), 1)


def unavailable_blob_store(raw):
    raise OSError("disk unavailable")


class ExternalEffectTests(unittest.TestCase):
    def test_process_exit_after_effect_requires_an_observation_for_the_exact_intent(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            store_path = path / "dataset"
            log = path / "writes"
            source_path = path / "source"
            source = b"""import os
def run(data, parameters):
    with open(data['path'], 'a') as out:
        print('effect', file=out)
    os._exit(71)
"""
            source_path.write_bytes(source)
            db = chart(
                f"""
                :start a n:Invoke ; n:invokes :instrument ; n:next :end .
                :instrument a n:Component ; n:effect "device" ; n:entry :fork .
                :fork a n:Fork ; n:branch :apply, :other ; n:join :join .
                :apply a n:Bound ; n:replay "idempotent" ; n:source <{BLOB + digest(source)}> ;
                    n:output [ n:portName "observed" ; n:dataKey "actual" ]; n:next :join .
                :other a n:Step ; n:next :join . :join a n:Join ; n:next :return . :return a n:Final .
                :end a n:Check ; n:guardKey "actual"; n:equals 13; n:next :done . :done a n:Final .
            """,
                db=Store(store_path),
            )
            db.flush()
            del db
            worker = """
from noema.workflow import run
from pyoxigraph import Store
from pathlib import Path
import sys
store, log, source, plan, execution = sys.argv[1:]
run(Store(store), plan, execution, inputs={'path':log}, load_blob=lambda ref: Path(source).read_bytes(),
    max_actions=1)
"""
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    worker,
                    str(store_path),
                    str(log),
                    str(source_path),
                    PLAN,
                    EXEC,
                ],
                capture_output=True,
                env={**os.environ, "TMPDIR": directory},
                timeout=20,
            )
            self.assertEqual(result.returncode, 71, result.stderr)
            db = Store(store_path)
            waiting = run(db, PLAN, EXEC)
            self.assertEqual(
                (waiting["status"], waiting["reason"], waiting["actions_used"]),
                ("waiting", "outcome_unknown", 1),
            )
            action = waiting["action_key"]
            self.assertEqual(action, waiting["request"])
            self.assertIn(NamedNode(N + "ActionIntent"), objects(db, action, workflow.TYPE.value))
            self.assertFalse(objects(db, action, N + "keyedReplay"))
            size = len(db)
            self.assertEqual(run(db, PLAN, EXEC), waiting)
            with self.assertRaisesRegex(WorkflowError, "pending action"):
                run(
                    db,
                    PLAN,
                    EXEC,
                    observed_action={"action_key": "urn:another", "outputs": {"observed": 13}},
                )
            with self.assertRaisesRegex(WorkflowError, "Missing mapped output"):
                run(db, PLAN, EXEC, observed_action={"action_key": action, "outputs": {"bad": 13}})
            self.assertEqual(len(db), size)
            observation = {"action_key": action, "outputs": {"observed": 13}}
            final = run(db, PLAN, EXEC, observed_action=observation)
            self.assertEqual(final["status"], "completed")
            self.assertIs(final["accepted"], True)
            self.assertEqual(final["data"]["actual"], 13)
            self.assertEqual(final["actions_used"], 1)
            (receipt,) = objects(db, action, N + "receipt")
            self.assertEqual(objects(db, receipt.value, N + "observed"), {Literal(True)})
            self.assertEqual(final, run(db, PLAN, EXEC, observed_action=observation))
            with self.assertRaisesRegex(WorkflowError, "Conflicting observation"):
                run(
                    db,
                    PLAN,
                    EXEC,
                    observed_action={"action_key": action, "outputs": {"observed": 23}},
                )
            self.assertEqual(log.read_text(), "effect\n")

    def test_keyed_retries_reuse_identity_and_each_attempt_is_charged(self):
        with TemporaryDirectory() as directory:
            source = b"""from pathlib import Path
def run(inputs, params, *, action_key):
    path = Path(inputs['log'])
    with path.open('a') as out:
        print(action_key, file=out)
    if len(path.read_text().splitlines()) == 1:
        raise OSError('response lost')
    return {'finished': True}
"""
            db = chart(f""":start a n:Bound; n:source <{BLOB + digest(source)}>;
                       n:effect n:write ; n:replay "idempotent"; n:next :end . :end a n:Final .""")
            for cap in (1, 2):
                execution = EXEC + str(cap)
                path = Path(directory, str(cap))

                def invoke(**kw):
                    return run(db, PLAN, execution, load_blob=lambda _: source, **kw)

                first = invoke(inputs={"log": str(path)}, max_actions=cap)
                self.assertEqual(first["reason"], "outcome_unknown")
                retry = invoke()
                if cap == 1:
                    self.assertEqual((retry["status"], retry["reason"]), ("limit", "max_actions"))
                    self.assertEqual(retry["action_key"], first["action_key"])
                    self.assertEqual(invoke(), retry)
                    retry = invoke(
                        observed_action={
                            "action_key": first["action_key"],
                            "outputs": {"finished": True},
                        }
                    )
                self.assertEqual(retry["status"], "completed")
                self.assertEqual(retry["actions_used"], cap)
                self.assertEqual(path.read_text().splitlines(), [first["action_key"]] * cap)
                self.assertEqual(invoke(), retry)
                self.assertEqual(len(objects(db, execution, N + "actionAttempt", execution)), cap)

    def test_saved_receipt_survives_a_crash_before_applying_its_outputs(self):
        source = b"""def run(data, params):
    with open(data['path'], 'a') as log:
        print('call', file=log)
    return {'actual': 9}
"""
        with TemporaryDirectory() as directory:
            path = Path(directory, "real-calls")
            db = chart(
                f""":start a n:Bound ; n:effect "irreversible"; n:source <{BLOB + digest(source)}>;
                       n:next :end . :end a n:Final .""",
                db=Store(Path(directory, "db")),
            )
            original = workflow.Journal.commit

            def interrupted(journal, tokens, steps, status, *args):
                if tokens["root"].state == "urn:test:end":
                    raise KeyboardInterrupt
                return original(journal, tokens, steps, status, *args)

            with (
                patch.object(workflow.Journal, "commit", interrupted),
                self.assertRaises(KeyboardInterrupt),
            ):
                run(
                    db,
                    PLAN,
                    EXEC,
                    inputs={"path": str(path)},
                    load_blob=lambda _: source,
                    max_actions=1,
                )
            db.flush()
            del db
            db = Store(Path(directory, "db"))
            result = run(db, PLAN, EXEC)
            del db
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["actions_used"], 1)
            self.assertEqual(result["data"]["actual"], 9)
            self.assertEqual(path.read_text(), "call\n")

    def test_handoff_budget_and_absolute_deadline_persist_on_reopen(self):
        with TemporaryDirectory() as directory:
            db = chart(
                f""":start a n:External; {HANDOFF} ; n:resultKey "first"; n:next :second .
                       :second a n:External; {HANDOFF} ; n:resultKey "second"; n:next :end . :end a n:Final .""",
                db=Store(directory),
            )
            deadline = "2000-01-01T00:00:02Z"
            with patch.object(workflow, "datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime(2000, 1, 1, tzinfo=timezone.utc)
                first = run(db, PLAN, EXEC, max_actions=5, deadline=deadline)
            self.assertEqual(first["status"], "waiting")
            self.assertEqual(first["actions_used"], 1)
            db.flush()
            del db
            db = Store(directory)
            with self.assertRaisesRegex(WorkflowError, "fixed"):
                run(db, PLAN, EXEC, max_actions=6)
            with self.assertRaisesRegex(WorkflowError, "fixed"):
                run(db, PLAN, EXEC, deadline="2100-01-01T00:00:00Z")
            with patch.object(workflow, "datetime", wraps=datetime) as clock:
                clock.now.return_value = datetime(2000, 1, 1, 0, 0, 2, tzinfo=timezone.utc)
                limited = run(
                    db,
                    PLAN,
                    EXEC,
                    deadline="1999-12-31T19:00:02-05:00",
                    answer=reply(first["request"], 4),
                )
                self.assertEqual(limited["status"], "limit")
                self.assertEqual(limited["reason"], "deadline")
                self.assertEqual(limited["data"]["first"], 4)
                self.assertEqual(limited["actions_used"], 1)
                self.assertEqual(run(db, PLAN, EXEC), limited)
            blocked = run(db, PLAN, EXEC + "0", max_actions=0)
            self.assertEqual((blocked["reason"], blocked["actions_used"]), ("max_actions", 0))

    def test_budget_validation_and_zero_budget_for_pure_binding(self):
        source = b"def run(values, params): return {'ok': True}"
        db = chart(f""":start a n:Bound ; n:source <{BLOB + digest(source)}> ; n:next :end .
                       :end a n:Final . :component n:effect "pure"; n:entry :start .""")
        for kwargs in [
            {"max_actions": -1},
            {"max_actions": True},
            {"deadline": "tomorrow"},
            {"deadline": "2033-05-02T00:00:00"},
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(WorkflowError):
                run(db, PLAN, EXEC, **kwargs)
            self.assertFalse(db.contains_named_graph(NamedNode(EXEC)))
        result = run(db, PLAN, EXEC, max_actions=0, load_blob=lambda _: source)
        self.assertEqual(result["data"], {"ok": True})
        self.assertEqual(result["actions_used"], 0)

    def test_observed_result_still_passes_through_the_callee_material_contract(self):
        source = b"def run(values, params): raise OSError('acknowledgement lost')"
        db = chart(f"""
            :start a n:Invoke; n:invokes :device; n:next :done .
            :device a n:Component; n:effect "write"; n:entry :send; n:outputPort :port .
            :port a n:Port; n:concept :Reading; n:portName "reading"; n:valueType "integer";
                n:min 1; n:max 5 .
            :send a n:Bound; n:source <{BLOB + digest(source)}>; n:next :return .
            :return a n:Final . :done a n:Final .
        """)
        uncertain = run(db, PLAN, EXEC, load_blob=lambda _: source)
        self.assertEqual(uncertain["reason"], "outcome_unknown")
        rejected = run(
            db,
            PLAN,
            EXEC,
            observed_action={
                "action_key": uncertain["action_key"],
                "outputs": {"reading": 11},
            },
        )
        self.assertEqual(rejected["status"], "rejected")
        self.assertIn("outside", rejected["material_mismatch"])
        self.assertEqual(rejected["actions_used"], 1)


class StageResumeTests(unittest.TestCase):
    def test_revoked_answer_is_durable_before_the_next_handoff(self):
        with TemporaryDirectory() as directory:
            db = chart(
                f""":start a n:External; {HANDOFF} ; n:resultKey "x"; n:next :second .
                :second a n:External; {HANDOFF} ; n:resultKey "y"; n:next :end . :end a n:Final .""",
                db=Store(directory),
            )
            waiting = run(db, PLAN, EXEC)
            answer = reply(waiting["request"], 3)
            paused = run(db, PLAN, EXEC, answer=answer, revoked=lambda: True)
            self.assertEqual(
                (paused["status"], paused["reason"], paused["actions_used"]),
                ("recheck_required", "recheck_required", 1),
            )
            self.assertEqual(paused["data"], {"x": 3})
            self.assertNotIn("request", paused)
            db.flush()
            del db
            db = Store(directory)
            size = len(db)
            self.assertEqual(run(db, PLAN, EXEC, answer=answer), paused)
            self.assertEqual(len(db), size)
            with self.assertRaisesRegex(WorkflowError, "Conflicting"):
                run(db, PLAN, EXEC, answer=answer | {"value": 2}, revoked=True)
            second = run(db, PLAN, EXEC, revoked=lambda: False)
            self.assertEqual((second["status"], second["actions_used"]), ("waiting", 2))
            self.assertNotEqual(second["request"], waiting["request"])

    def test_overlap_checks_both_ports_with_one_actual_key(self):
        key = "urn:test:temperature"
        states = """
            :start a n:Check; n:guardKey :temperature; n:equals 2; n:next :end . :end a n:Final .
            :goal n:availablePort [n:concept :temperature; n:portName "requested";
                n:valueType "number"; n:min 0] ."""
        header = f"""
            :plan n:goal :goal; n:goalGraph <{KNOWLEDGE}>; n:stageInput :fromStage .
            :fromStage n:dataKey :temperature; n:portGraph :plan;
                n:sourcePort [n:concept :temperature; n:portName "delivered";
                    n:valueType "integer"; n:min 1] ."""
        db = chart(states, header=header)
        with patch.object(
            workflow.material_values, "point_port", wraps=workflow.material_values.point_port
        ) as checked:
            result = run(db, PLAN, EXEC, inputs={key: 2})
            self.assertTrue(result["accepted"])
            self.assertCountEqual(
                [call.args[0].name for call in checked.call_args_list], ["delivered", "requested"]
            )
        bad = run(db, PLAN, EXEC + "/bad", inputs={key: 0})
        self.assertEqual((bad["status"], bad["steps"]), ("rejected", 0))
        cases = [
            (header.replace("n:min 1", "n:min -1"), "Inherited port mismatch"),
            (header.replace("n:portGraph :plan", "n:portGraph :stray"), "unpinned"),
            (
                header
                + ':plan n:stageInput [n:dataKey :temperature; n:sourcePort :copy; n:portGraph :plan] . :copy n:concept :temperature; n:portName "copy"; n:valueType "integer"; n:min 1 .',
                "Duplicate",
            ),
        ]
        for changed, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(WorkflowError, error):
                run(chart(states, header=changed), PLAN, EXEC, inputs={key: 2})

    def test_completed_outputs_keep_binary_subtype_and_anonymous_port(self):
        key = "urn:test:specific"
        binary = b"\x00\xff"
        ref = {"@id": BLOB + digest(binary)}
        db = chart(
            """:start a n:Check; n:guardKey "ok"; n:equals true; n:next :end .
                         :end a n:Final .""",
            header="""
            :plan n:resultBinding [n:concept :general; n:dataKey :specific;
                n:resource "exclusive"; n:material :specimen; n:portGraph :plan;
                n:sourcePort [n:portName "measured"; n:concept :specific; n:encoding "bytes"]] .""",
        )
        run(db, PLAN, EXEC, inputs={key: ref, "ok": True})
        outputs = workflow.completed_outputs(db, EXEC, PLAN, load_blob=lambda _: binary)
        self.assertEqual(set(outputs), {key})
        delivery = outputs[key]
        self.assertEqual(
            (delivery["value"], delivery["data_key"], delivery["required_concept"]),
            (ref, key, "urn:test:general"),
        )
        self.assertEqual(
            (delivery["resource"], delivery["material"]), ("exclusive", "urn:test:specimen")
        )
        self.assertIsInstance(delivery["source_port"], workflow.knowledge.Port)
        self.assertEqual(delivery["source_port"].name, "measured")
        with self.assertRaisesRegex(WorkflowError, "bytes do not match"):
            workflow.completed_outputs(db, EXEC, PLAN, load_blob=lambda _: b"incorrect")
        with self.assertRaisesRegex(WorkflowError, "different plan"):
            workflow.completed_outputs(db, EXEC, "urn:test:another-plan")
        run(db, PLAN, EXEC + "/rejected", inputs={key: ref, "ok": False})
        with self.assertRaisesRegex(WorkflowError, "completed"):
            workflow.completed_outputs(db, EXEC + "/rejected", PLAN)
        unchecked = chart(":start a n:Final .")
        run(unchecked, PLAN, EXEC)
        with self.assertRaisesRegex(WorkflowError, "accepted judgment"):
            workflow.completed_outputs(unchecked, EXEC, PLAN)
