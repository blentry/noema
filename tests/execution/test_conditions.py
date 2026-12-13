"""Exercise attributed handoffs and dependency-specific execution judgments."""

from tempfile import TemporaryDirectory
import unittest

from pyoxigraph import Literal, NamedNode, RdfFormat, Store

from noema.workflow import WorkflowError, run
from tests.support.workflow import (
    BLOB,
    EXEC,
    KNOWLEDGE,
    N,
    PLAN,
    PREFIX,
    PROV,
    chart,
    digest,
    objects,
)


ASK = """
    :start a n:External ; n:question "Which setting?" ; n:resultKey "setting" ;
        n:respondentRole "author", "ai" ; n:acceptanceBasis "Use the lab log" ;
        n:onUnable "reject" ; n:answerPort :settingPort ; n:next :next .
    :settingPort n:concept :Setting ; n:portName "setting" ; n:valueType "integer" .
"""
END = ':next a n:Check ; n:guardKey "setting" ; n:equals 2 ; n:next :done . :done a n:Final .'


def reply(waiting, **updates):
    return {
        "request": waiting["request"],
        "respondent": "urn:test:person",
        "role": "author",
        "basis": "Lab log entry 2",
        "conditions": [],
        "value": 2,
        **updates,
    }


class HandoffTests(unittest.TestCase):
    def test_invalid_declarations_fail_before_any_request(self):
        for prop in ("question", "respondentRole", "acceptanceBasis", "onUnable", "answerPort"):
            with self.subTest(prop=prop):
                db = chart(ASK.replace("n:" + prop, "n:other") + END)
                with self.assertRaisesRegex(WorkflowError, prop):
                    run(db, PLAN, EXEC)
                self.assertFalse(db.contains_named_graph(NamedNode(EXEC)))

    def test_invalid_metadata_leaves_the_request_intact(self):
        db = chart(ASK.replace(', "ai"', "") + END)
        waiting = run(db, PLAN, EXEC, inputs={"other": 123})
        self.assertEqual(waiting["handoffs"][0]["context"], {})
        for changes in (
            {"role": "ai"},
            {"respondent": "relative"},
            {"basis": "  "},
            {"conditions": "ok"},
            {"conditions": ["a", "a"]},
            {"conditions": [""]},
            {"unable": "No record"},
            {"accepted": True},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                run(db, PLAN, EXEC, answer=reply(waiting, **changes))
        self.assertEqual(run(db, PLAN, EXEC), waiting)

    def test_ai_cannot_certify_itself_and_every_receipt_field_is_pinned(self):
        db = chart(ASK + END)
        waiting = run(db, PLAN, EXEC)
        answer = reply(waiting, role="ai", basis="I verified it")
        result = run(db, PLAN, EXEC, answer=answer)
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["accepted"])
        self.assertIn(waiting["request"], result["output_conditions"]["setting"])
        self.assertEqual(run(db, PLAN, EXEC, answer=answer), result)
        for change in (
            {"respondent": "urn:test:other"},
            {"basis": "new"},
            {"role": "author"},
            {"conditions": ["different"]},
            {"value": 3},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(WorkflowError, "Conflicting"):
                run(db, PLAN, EXEC, answer=answer | change)

    def test_unable_is_an_idempotent_disposition_not_a_fabricated_value(self):
        for policy, status in (("reject", "rejected"), ("retry", "waiting")):
            with self.subTest(policy=policy):
                db = chart(ASK.replace('"reject"', f'"{policy}"') + END)
                first = run(db, PLAN, EXEC)
                answer = reply(first, unable="Log is missing")
                del answer["value"]
                result = run(db, PLAN, EXEC, answer=answer)
                self.assertEqual(result["status"], status)
                self.assertNotIn("setting", result["data"])
                self.assertEqual(run(db, PLAN, EXEC, answer=answer), result)
                with self.assertRaisesRegex(WorkflowError, "Conflicting"):
                    run(db, PLAN, EXEC, answer=reply(first))
                if policy == "retry":
                    self.assertNotEqual(first["request"], result["request"])
                    self.assertEqual(result["actions_used"], 2)
                    self.assertTrue(run(db, PLAN, EXEC, answer=reply(result))["accepted"])
                else:
                    self.assertFalse(result["accepted"])


class DependencyTests(unittest.TestCase):
    def test_renamed_stage_keys_keep_their_own_execution_conditions(self):
        db = chart(
            (ASK + END).replace('"setting"', '"urn:test:setting"'),
            header=":plan n:resultBinding [ n:concept :Setting ; n:dataKey :setting ] .",
        )
        for name in ("left", "right"):
            execution = "urn:test:" + name
            waiting = run(db, PLAN, execution)
            run(db, PLAN, execution, answer=reply(waiting, conditions=[name]))
        db.load(
            input=PREFIX
            + f"""
            :stage {{
                :stage n:entry :combine ; n:usesGraph <{KNOWLEDGE}> ;
                    n:stageInput [ n:dataKey :a ; n:actualConcept :Setting ; n:sourcePort :settingPort ;
                        n:portGraph <{KNOWLEDGE}> ; n:fromExecution :left ; n:fromKey :setting ],
                        [ n:dataKey :b ; n:actualConcept :Setting ; n:sourcePort :settingPort ;
                        n:portGraph <{KNOWLEDGE}> ; n:fromExecution :right ; n:fromKey :setting ] .
                :combine a n:Check ; n:guardKey :a ; n:equals 2 ; n:next :done .
            }}
        """,
            format=RdfFormat.TRIG,
        )
        keys = {"urn:test:a": 2, "urn:test:b": 2}
        result = run(db, "urn:test:stage", EXEC, inputs=keys)
        self.assertEqual(
            result["output_conditions"], {"urn:test:a": ["left"], "urn:test:b": ["right"]}
        )
        self.assertEqual(
            objects(db, EXEC, PROV + "used"),
            {NamedNode("urn:test:left"), NamedNode("urn:test:right")},
        )
        with self.assertRaisesRegex(WorkflowError, "Inherited data differs"):
            run(db, "urn:test:stage", EXEC + "/bad", inputs=keys | {"urn:test:b": 3})

    def test_only_requested_claims_decide_acceptance_without_hiding_other_conditions(self):
        checker = b'def check(d, p): return d["value"] == 2'
        db = chart(
            ASK
            + f"""
            :next a n:Check ; n:claim :provisional ; n:next :verify ;
                n:input [ n:portName "value" ; n:dataKey "setting" ] .
            :verify a n:Check ; n:claim :measured ; n:next :end ;
                n:input [ n:portName "value" ; n:dataKey "standard" ] .
            :provisional n:checker :checker . :measured n:checker :checker .
            :checker n:source <{BLOB + digest(checker)}> . :end a n:Final .
        """,
            header=':plan n:acceptance :measured ; n:resultBinding [ n:concept :R ; n:dataKey "standard" ] .',
        )
        waiting = run(db, PLAN, EXEC, inputs={"standard": 2})
        result = run(db, PLAN, EXEC, answer=reply(waiting, role="ai"), load_blob=lambda _: checker)
        self.assertTrue(result["accepted"], result)
        claims = {r["claim"]: r for r in result["claim_results"]}
        self.assertEqual(claims["urn:test:measured"]["verdict"], "pass")
        self.assertEqual(claims["urn:test:provisional"]["verdict"], "conditional")
        self.assertEqual(claims["urn:test:provisional"]["conditions"], [waiting["request"]])
        self.assertEqual(run(db, PLAN, EXEC), result)

    def test_returning_a_renamed_input_replaces_conditions_even_when_the_value_is_equal(self):
        db = chart(
            ASK
            + """
            :next a n:Invoke ; n:invokes :sub ; n:next :check ;
                n:input [ n:portName "old" ; n:dataKey "setting" ] .
            :sub n:entry :return . :return a n:Final .
            :check a n:Check ; n:guardKey "old" ; n:equals 2 ; n:next :end . :end a n:Final .
        """,
            header=':plan n:resultBinding [ n:concept :Result ; n:dataKey "old" ] .',
        )
        waiting = run(db, PLAN, EXEC, inputs={"old": 2})
        result = run(db, PLAN, EXEC, answer=reply(waiting, conditions=["not verified"]))
        self.assertEqual(result["output_conditions"], {"old": ["not verified"]})
        self.assertIsNone(result["accepted"])

    def test_unknown_action_needs_an_observation_and_preserves_input_conditions(self):
        code = b"def run(d, p): raise OSError('delivery uncertain')"
        db = chart(
            ASK
            + f"""
            :next a n:Bound ; n:source <{BLOB + digest(code)}> ; n:effect "device" ;
                n:input [ n:portName "local" ; n:dataKey "setting" ] ; n:next :check .
            :check a n:Check ; n:guardKey "reading" ; n:equals 8 ; n:next :end . :end a n:Final .
        """
        )
        waiting = run(db, PLAN, EXEC)
        answer = reply(waiting, conditions=["calibration needed"])
        unknown = run(db, PLAN, EXEC, answer=answer, load_blob=lambda _: code)
        self.assertEqual(unknown["reason"], "outcome_unknown")
        with self.assertRaisesRegex(WorkflowError, "request"):
            run(db, PLAN, EXEC, answer=reply(unknown))
        self.assertEqual(run(db, PLAN, EXEC, answer=answer), unknown)
        observed = {"action_key": unknown["action_key"], "outputs": {"reading": 8}}
        result = run(db, PLAN, EXEC, observed_action=observed)
        self.assertIsNone(result["accepted"])
        self.assertEqual(result["output_conditions"]["reading"], answer["conditions"])
        self.assertEqual(result["actions_used"], 2)
        self.assertEqual(run(db, PLAN, EXEC, observed_action=observed), result)

    def test_conditional_choice_of_a_retained_value_is_not_an_independent_delivery(self):
        source = f'n:source <{BLOB + digest(b"9")}> ; n:mediaType "application/json"'
        db = chart(
            ASK
            + f"""
            :next a n:Guard ; n:guardKey "setting" ; n:equals 1 ; n:then :update ; n:else :loop .
            :update a n:Data ; {source} ; n:resultKey "a" ; n:next :loop .
            :loop a n:Loop ; n:guardKey "setting" ; n:equals 1 ; n:maxIterations 1 ;
                n:body :body ; n:next :end .
            :body a n:Data ; {source} ; n:resultKey "b" ; n:next :loop .
            :end a n:Final .
        """
        )
        waiting = run(db, PLAN, EXEC, inputs={"a": 1, "b": 2, "reference": 3})
        result = run(db, PLAN, EXEC, answer=reply(waiting, conditions=["assumption"]))
        self.assertEqual(
            result["output_conditions"], {key: ["assumption"] for key in ("setting", "a", "b")}
        )

    def test_a_second_handoff_inherits_only_its_context_and_cannot_erase_conditions(self):
        db = chart(
            ASK
            + """
            :next a n:External ; n:question "Confirm?" ; n:resultKey "confirmed" ;
                n:input [ n:portName "expected" ; n:dataKey "setting" ] ;
                n:respondentRole "author" ; n:acceptanceBasis "Use the log" ;
                n:onUnable "reject" ; n:answerPort :settingPort ; n:next :done .
            :done a n:Final .
        """
        )
        first = run(db, PLAN, EXEC, inputs={"unrelated": 1})
        answer = reply(first, conditions=["uncertain", "calibration pending"])
        second = run(db, PLAN, EXEC, answer=answer)
        (handoff,) = second["handoffs"]
        self.assertEqual(handoff["context"], {"expected": 2})
        self.assertEqual(handoff["conditions"], sorted(answer["conditions"]))
        self.assertEqual(
            run(db, PLAN, EXEC, answer=answer | {"conditions": handoff["conditions"]}), second
        )
        result = run(db, PLAN, EXEC, answer=reply(second))
        self.assertEqual(result["output_conditions"]["confirmed"], handoff["conditions"])

    def test_scoped_plan_gap_only_reaches_the_affected_call_and_its_consumers(self):
        raw = b"3"
        source = f'n:source <{BLOB + digest(raw)}> ; n:mediaType "application/json"'
        db = chart(
            f"""
            :start a n:Invoke ; n:invokes :left ; n:next :other ;
                n:output [ n:portName "out" ; n:dataKey "estimate" ] .
            :other a n:Invoke ; n:invokes :right ; n:next :done ;
                n:output [ n:portName "out" ; n:dataKey "baseline" ] .
            :left n:entry :x ; n:claim :prediction . :right n:entry :y ; n:claim :reading .
            :x a n:Data ; {source} ; n:resultKey "out" ; n:next :check .
            :y a n:Data ; {source} ; n:resultKey "out" ; n:next :check .
            :check a n:Check ; n:guardKey "out" ; n:equals 3 ; n:next :done . :done a n:Final .
            :requirement n:component :left ; n:componentGraph <{KNOWLEDGE}> ; n:claim :prediction .
        """,
            header=":plan n:unverified :requirement .",
        )
        result = run(db, PLAN, EXEC, load_blob=lambda _: raw)
        self.assertIsNone(result["accepted"])
        self.assertEqual(result["output_conditions"], {"estimate": ["urn:test:requirement"]})
        self.assertEqual(
            result["claim_conditions"], {"urn:test:prediction": ["urn:test:requirement"]}
        )

    def test_nested_fork_check_and_mapped_returns_survive_recovery(self):
        code = b"def run(d, p): return {'z': d['local'] + 1}"
        check = b"def check(d, p): return d['value'] == 3"
        blobs = {digest(b): b for b in (code, check)}
        with TemporaryDirectory() as folder:
            db = chart(
                ASK
                + f"""
                :next a n:Fork ; n:branch :dependent, :independent ; n:join :join .
                :dependent a n:Invoke ; n:invokes :sub ; n:next :join ;
                    n:input [ n:portName "local" ; n:dataKey "setting" ] ;
                    n:output [ n:portName "z" ; n:dataKey "result" ] .
                :sub n:entry :compute .
                :compute a n:Bound ; n:source <{BLOB + digest(code)}> ; n:next :verify .
                :verify a n:Check ; n:claim :estimate ; n:next :return ;
                    n:input [ n:portName "value" ; n:dataKey "z" ] .
                :estimate n:checker :oracle . :oracle n:source <{BLOB + digest(check)}> .
                :return a n:Final .
                :independent a n:Bound ; n:source <{BLOB + digest(code)}> ; n:next :clean ;
                    n:input [ n:portName "local" ; n:dataKey "standard" ] ;
                    n:output [ n:portName "z" ; n:dataKey "reference" ] .
                :clean a n:Check ; n:claim :reference ; n:next :join ;
                    n:input [ n:portName "value" ; n:dataKey "reference" ] .
                :reference n:checker :oracle .
                :join a n:Join ; n:next :end . :end a n:Final .
            """,
                db=Store(folder),
            )
            waiting = run(db, PLAN, EXEC, inputs={"standard": 2, "result": 3})
            answer = reply(waiting, conditions=["log not calibrated"])
            paused = run(db, PLAN, EXEC, answer=answer, max_steps=4, load_blob=blobs.__getitem__)
            self.assertEqual(paused["status"], "limit")
            db.flush()
            del db
            db = Store(folder)
            result = run(db, PLAN, EXEC, load_blob=blobs.__getitem__)
            self.assertIsNone(result["accepted"])
            self.assertEqual(
                result["output_conditions"],
                {
                    "setting": answer["conditions"],
                    "result": answer["conditions"],
                },
            )
            self.assertEqual(
                result["claim_conditions"], {"urn:test:estimate": answer["conditions"]}
            )
            for event in objects(db, result["judgment"], N + "evidence"):
                (claim,) = objects(db, event.value, N + "claim")
                expected = (
                    {Literal("log not calibrated")} if claim.value.endswith("estimate") else set()
                )
                self.assertEqual(objects(db, event.value, N + "condition"), expected)
            db.flush()
            del db

    def test_guard_and_loop_control_stop_at_reconvergence(self):
        raw = b"9"
        source = f'n:source <{BLOB + digest(raw)}> ; n:mediaType "application/json"'
        db = chart(
            ASK
            + f"""
            :next a n:Guard ; n:guardKey "setting" ; n:equals 2 ; n:then :yes ; n:else :loop .
            :yes a n:Data ; {source} ; n:resultKey "chosen" ; n:next :loop .
            :loop a n:Loop ; n:guardKey "setting" ; n:equals 2 ; n:maxIterations 1 ;
                n:body :body ; n:next :after .
            :body a n:Data ; {source} ; n:resultKey "repeated" ; n:next :loop .
            :after a n:Data ; {source} ; n:resultKey "independent" ; n:next :end .
            :end a n:Final .
        """
        )
        answer = reply(run(db, PLAN, EXEC), conditions=["tentative setting"])
        result = run(db, PLAN, EXEC, answer=answer, load_blob=lambda _: raw)
        self.assertEqual(
            result["output_conditions"],
            {key: answer["conditions"] for key in ("setting", "chosen", "repeated")},
        )


class CoverageTests(unittest.TestCase):
    def test_only_consumers_of_a_conditional_internal_delivery_inherit_its_gap(self):
        checker = b"def check(d, p): return True"
        members = "".join(
            f"""
            :m{i} n:component :part{i} ; n:componentGraph <{KNOWLEDGE}> ; n:claim :c{i} .
            :part{i} n:claim :c{i} ; n:outputPort :out{i} ; n:inputPort :in{i} .
            :out{i} n:concept :Value{i} ; n:portName "out{i}" .
            :in{i} n:concept :Value{i - 1} ; n:portName "in{i}" .
            :c{i} n:checker :oracle .
            :check{i} a n:Check ; n:claim :c{i} ; n:next :check{i + 1} ;
                n:input [ n:portName "reference" ; n:dataKey "out4" ] .
        """
            for i in range(1, 5)
        )
        # Public data named in2 must not replace the internal source of that input.
        db = chart(
            ASK.replace('"setting"', '"in2"')
            + members
            + f"""
            :oracle n:source <{BLOB + digest(checker)}> . :check5 a n:Final .
            :fused n:entry :check1 .
            :req n:component :part1 ; n:componentGraph <{KNOWLEDGE}> ; n:claim :c1 .
        """,
            header="""
            :plan n:unverified :req .
            :next a n:Invoke ; n:invokes :fused ; n:coverage :m1, :m2, :m3, :m4 ;
                n:internalBinding [ n:fromCoverage :m1 ; n:sourcePort :out1 ;
                    n:toCoverage :m2 ; n:targetPort :in2 ], [ n:fromCoverage :m2 ;
                    n:sourcePort :out2 ; n:toCoverage :m3 ; n:targetPort :in3 ] ;
                n:output [ n:portName "out3" ; n:dataKey "dependent" ],
                         [ n:portName "out4" ; n:dataKey "other" ] ; n:next :end .
            :end a n:Final .
        """,
        )
        waiting = run(db, PLAN, EXEC, inputs={"out3": 3, "out4": 4})
        result = run(
            db, PLAN, EXEC, answer=reply(waiting, conditions=["other"]), load_blob=lambda _: checker
        )
        self.assertEqual(
            result["output_conditions"], {"dependent": ["urn:test:req"], "in2": ["other"]}
        )
        self.assertEqual(
            result["claim_conditions"], {f"urn:test:c{i}": ["urn:test:req"] for i in (1, 2, 3)}
        )
        verdicts = {item["claim"]: item["verdict"] for item in result["claim_results"]}
        self.assertEqual(
            verdicts, {f"urn:test:c{i}": "conditional" if i < 4 else "pass" for i in range(1, 5)}
        )

    def test_one_check_needs_explicit_coverage_for_shared_claims(self):
        checker = b"def check(d, p): return True"
        for declared, covered in (
            ("", ()),
            ("; n:coverage :a", ("a",)),
            ("; n:coverage :a, :b", ("a", "b")),
        ):
            with self.subTest(declared=declared):
                db = chart(
                    f"""
                    :fused n:entry :fork ; n:coverage :a, :b .
                    :a n:component :first ; n:componentGraph <{KNOWLEDGE}> ; n:claim :shared .
                    :b n:component :second ; n:componentGraph <{KNOWLEDGE}> ; n:claim :shared .
                    :first n:provides :Reading ; n:claim :shared .
                    :second n:provides :Estimate ; n:claim :shared .
                    :fork a n:Fork ; n:branch :verify, :step ; n:join :join .
                    :verify a n:Check ; n:claim :shared ; n:next :join {declared} .
                    :shared n:checker :oracle . :oracle n:source <{BLOB + digest(checker)}> .
                    :step a n:Step ; n:next :join . :join a n:Join ; n:next :end .
                    :end a n:Final .
                """,
                    header=f"""
                    :start a n:Invoke ; n:invokes :fused ; n:coverage :plan-a, :plan-b ; n:next :end ;
                        n:output [ n:portName :Reading ; n:dataKey "observed" ],
                                 [ n:portName :Estimate ; n:dataKey "estimated" ] .
                    :plan-a n:component :first ; n:componentGraph <{KNOWLEDGE}> ; n:claim :shared .
                    :plan-b n:component :second ; n:componentGraph <{KNOWLEDGE}> ; n:claim :shared .
                """,
                )
                paused = run(
                    db,
                    PLAN,
                    EXEC,
                    inputs={"urn:test:Reading": 2, "urn:test:Estimate": 2},
                    load_blob=lambda _: checker,
                    max_steps=3,
                )
                self.assertEqual(paused["status"], "limit")
                result = run(db, PLAN, EXEC, load_blob=lambda _: checker)
                (event,) = objects(db, result["judgment"], N + "evidence")
                self.assertEqual(
                    objects(db, event.value, N + "coverage"),
                    {NamedNode("urn:test:plan-" + key) for key in covered},
                )
                if len(covered) == 2:
                    self.assertTrue(result["accepted"])
                    self.assertNotIn("unverified", result)
                else:
                    self.assertIsNone(result["accepted"])
                    self.assertEqual(result["unverified"], ["urn:test:shared"])
                self.assertEqual(
                    set(result["output_conditions"]),
                    {key for k, key in (("a", "observed"), ("b", "estimated")) if k not in covered},
                )
                records = {
                    item["coverage"]: item for item in result["claim_results"] if "coverage" in item
                }
                self.assertEqual(len(records), 2)
                for key in ("a", "b"):
                    item = records["urn:test:plan-" + key]
                    self.assertEqual(item["verdict"], "pass" if key in covered else "unknown")
