"""Claim-specific judgments through the ordinary execution and recovery API."""

import unittest

from pyoxigraph import Literal

from noema.workflow import run
from tests.execution.test_conditions import ASK, reply
from tests.support.workflow import BLOB, EXEC, N, PLAN, chart, digest, objects


class ClaimTests(unittest.TestCase):
    def test_an_independent_comparison_does_not_discharge_a_separate_premise(self):
        check = b'def check(d,p): return d["sample"] == d.get("reference", 2)'
        blobs = {digest(raw): raw for raw in (check, b"2")}
        db = chart(
            ASK
            + f"""
            :next a n:Data ; n:source <{BLOB + digest(b"2")}> ; n:mediaType "application/json" ;
                n:resultKey "fixed" ; n:next :compare .
            :compare a n:Check ; n:claim :estimate ; n:independent true ; n:next :premise ;
                n:input [ n:portName "sample" ; n:dataKey "setting" ],
                        [ n:portName "reference" ; n:dataKey "fixed" ] .
            :premise a n:Check ; n:claim :calibrated ; n:next :end ;
                n:input [ n:portName "sample" ; n:dataKey "setting" ] .
            :estimate n:checker :oracle ; n:portName "sample" ; n:premise :calibrated .
            :calibrated n:checker :oracle ; n:portName "sample" .
            :oracle n:source <{BLOB + digest(check)}> . :end a n:Final .
        """,
            header=":plan n:acceptance :estimate .",
        )
        waiting = run(db, PLAN, EXEC)
        result = run(db, PLAN, EXEC, answer=reply(waiting, role="ai"), load_blob=blobs.__getitem__)
        self.assertIsNone(result["accepted"])
        items = {item["claim"]: item for item in result["claim_results"]}
        self.assertEqual(items["urn:test:estimate"]["conditions"], [waiting["request"]])
        self.assertEqual(len(items["urn:test:estimate"]["evidence"]), 2)

    def test_a_reference_chosen_using_the_subject_cannot_prove_it_independently(self):
        checker = b'def check(d,p): return d["sample"] == d["reference"]'
        db = chart(
            ASK
            + f"""
            :next a n:Guard ; n:guardKey "setting" ; n:equals 2 ; n:then :load ; n:else :other .
            :load a n:Data ; n:source <{BLOB + digest(b"2")}> ; n:resultKey "fixed" ;
                n:mediaType "application/json" ; n:next :compare .
            :other a n:Data ; n:source <{BLOB + digest(b"3")}> ; n:resultKey "fixed" ;
                n:mediaType "application/json" ; n:next :compare .
            :compare a n:Check ; n:claim :valid ; n:independent true ; n:next :end ;
                n:input [ n:portName "sample" ; n:dataKey "setting" ],
                        [ n:portName "reference" ; n:dataKey "fixed" ] .
            :valid n:checker :oracle ; n:portName "sample" .
            :oracle n:source <{BLOB + digest(checker)}> . :end a n:Final .
        """,
            header=":plan n:acceptance :valid .",
        )
        blobs = {digest(raw): raw for raw in (checker, b"2", b"3")}
        waiting = run(db, PLAN, EXEC)
        result = run(db, PLAN, EXEC, answer=reply(waiting, role="ai"), load_blob=blobs.__getitem__)
        self.assertIsNone(result["accepted"])
        (item,) = result["claim_results"]
        self.assertEqual(item["conditions"], [waiting["request"]])

    def test_same_claim_on_an_unchecked_invocation_stays_unknown(self):
        checker = b'def check(d, p): return d["value"] == 2'
        db = chart(
            f"""
            :start a n:Invoke ; n:invokes :one ; n:next :second .
            :one n:entry :test ; n:claim :valid .
            :test a n:Check ; n:claim :valid ; n:next :end .
            :valid n:checker :oracle ; n:portName "value" .
            :oracle n:source <{BLOB + digest(checker)}> .
            :second a n:Invoke ; n:invokes :two ; n:next :end .
            :two n:entry :end ; n:claim :valid . :end a n:Final .
        """,
            header=":plan n:acceptance :valid .",
        )
        result = run(db, PLAN, EXEC, inputs={"value": 2}, load_blob=lambda _: checker)
        self.assertIsNone(result["accepted"])
        by_component = {c["component"]: c for c in result["claim_results"]}
        self.assertEqual(by_component["urn:test:one"]["verdict"], "pass")
        self.assertEqual(by_component["urn:test:two"]["verdict"], "unknown")
        self.assertNotEqual(
            by_component["urn:test:one"]["invocation"], by_component["urn:test:two"]["invocation"]
        )

    def test_overwriting_a_verified_key_even_with_equal_data_needs_new_evidence(self):
        checker = b'def check(d, p): return d["value"] == 2'
        db = chart(
            f"""
            :start a n:Check ; n:claim :valid ; n:next :replace .
            :valid n:checker :oracle ; n:portName "value" .
            :oracle n:source <{BLOB + digest(checker)}> .
            :replace a n:Data ; n:resultKey "value" ; n:source <{BLOB + digest(b"2")}> ;
                n:mediaType "application/json" ; n:next :end .
            :end a n:Final .
        """,
            header=':plan n:acceptance :valid ; n:resultBinding [n:concept :V ; n:dataKey "value"] .',
        )
        blobs = {digest(raw): raw for raw in (checker, b"2")}
        result = run(db, PLAN, EXEC, inputs={"value": 2}, load_blob=blobs.__getitem__)
        self.assertIsNone(result["accepted"])
        self.assertIn("urn:test:valid", result["unverified"])
        self.assertEqual({c["verdict"] for c in result["claim_results"]}, {"pass", "unknown"})

    def test_conflicting_checks_are_not_overwritten_by_the_last_result(self):
        yes = b'def check(d, p): return d["value"] == 2'
        no = b'def check(d, p): return d["value"] == 3'
        db = chart(
            f"""
            :start a n:Check ; n:claim :valid ; n:next :again .
            :again a n:Check ; n:claim :valid ; n:checker :second ; n:next :end .
            :valid n:checker :first ; n:portName "value" .
            :first n:source <{BLOB + digest(yes)}> . :second n:source <{BLOB + digest(no)}> .
            :end a n:Final .
        """,
            header=":plan n:acceptance :valid .",
        )
        blobs = {digest(raw): raw for raw in (yes, no)}
        result = run(db, PLAN, EXEC, inputs={"value": 2}, load_blob=blobs.__getitem__)
        self.assertFalse(result["accepted"])
        (item,) = result["claim_results"]
        self.assertEqual(item["verdict"], "conflict")
        self.assertEqual(len(item["evidence"]), 2)
        self.assertEqual(run(db, PLAN, EXEC), result)

    def test_independent_proof_keeps_the_original_answer_and_its_other_limits(self):
        check = b'def check(d,p): return d["sample"] == d.get("reference", 2)'
        blobs = {digest(raw): raw for raw in (check, b"2")}
        for reference, verdict in (("fixed", "pass"), ("setting", "conditional")):
            with self.subTest(reference=reference):
                db = chart(
                    ASK
                    + f"""
                    :next a n:Check ; n:claim :estimate ; n:next :load ;
                        n:input [ n:portName "sample" ; n:dataKey "setting" ] .
                    :load a n:Data ; n:source <{BLOB + digest(b"2")}> ;
                        n:mediaType "application/json" ; n:resultKey "fixed" ; n:next :prove .
                    :prove a n:Check ; n:claim :estimate ; n:independent true ; n:next :other ;
                        n:input [ n:portName "sample" ; n:dataKey "setting" ],
                                [ n:portName "reference" ; n:dataKey "{reference}" ] .
                    :other a n:Check ; n:claim :calibrated ; n:next :done ;
                        n:input [ n:portName "sample" ; n:dataKey "setting" ] .
                    :estimate n:checker :checker ; n:portName "sample" ; n:scope :bench .
                    :calibrated n:checker :checker . :checker n:source <{BLOB + digest(check)}> .
                    :done a n:Final .
                """,
                    header=":plan n:acceptance :estimate .",
                )
                waiting = run(db, PLAN, EXEC)
                paused = run(
                    db,
                    PLAN,
                    EXEC,
                    answer=reply(waiting, role="ai"),
                    load_blob=blobs.__getitem__,
                    max_steps=4,
                )
                self.assertEqual(paused["status"], "limit")
                result = run(db, PLAN, EXEC, load_blob=blobs.__getitem__)
                self.assertEqual(result["output_conditions"], {"setting": [waiting["request"]]})
                self.assertEqual(len(result["claim_results"]), 2)
                items = {c["claim"]: c for c in result["claim_results"]}
                claim = items["urn:test:estimate"]
                self.assertEqual(claim["verdict"], verdict)
                self.assertEqual(len(claim["proofs"]), 2)
                self.assertEqual(claim["scope"], "urn:test:bench")
                if verdict == "pass":
                    self.assertNotIn("urn:test:estimate", result["claim_conditions"])
                self.assertEqual(items["urn:test:calibrated"]["conditions"], [waiting["request"]])
                self.assertIs(result["accepted"], True if verdict == "pass" else None)
                for event in objects(db, result["judgment"], N + "evidence"):
                    self.assertEqual(
                        objects(db, event.value, N + "condition"), {Literal(waiting["request"])}
                    )
                self.assertEqual(run(db, PLAN, EXEC), result)
