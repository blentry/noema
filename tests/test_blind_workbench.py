"""Check the blind evaluator's provenance and trace attribution without running a solver."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from workbench.blind.v1 import score as scorer


class BlindScoringTests(unittest.TestCase):
    def test_scale_score_checks_raw_codes_against_calibration(self):
        from kernal_library.beam_scale.simulate import weigh

        base = Path(__file__).resolve().parents[1] / "library/kernal_library/beam_scale/fixtures"
        files = {p.stem: json.loads(p.read_bytes()) for p in base.glob("*.json")}
        report = weigh(files, {})["scale_report"]
        outputs = {
            "cantilever_response": files["bending"],
            "strain_bridge_response": files["bridge_result"],
            "adc_measurement": files["measurement"],
            "scale_report": report,
        }
        self.assertTrue(scorer._score_scale(files, outputs)["gates"]["adc_units_and_samples"])
        codes = files["measurement"]["adc_code"]
        codes[:] = [0] * len(codes)
        report["adc_codes"] = codes[1::2]
        self.assertFalse(scorer._score_scale(files, outputs)["gates"]["adc_units_and_samples"])

    def test_absence_of_participant_transcript_is_unrun(self):
        with TemporaryDirectory() as where:
            root = Path(where)
            (root / "session.json").write_text('{"actor":"external_ai","model":"model"}')
            (root / "water-loop").mkdir()
            (root / "water-loop/calls.jsonl").touch()
            self.assertIsNone(scorer.score(root)["passed"])
            self.assertEqual(scorer.score(root)["real_ai_evaluation"], "unrun")

    def test_handoff_requires_matching_plan_execution_and_outstanding_request(self):
        def event(action, execution, *, plan="urn:p", **fields):
            request = dict(action=action, execution=execution, plan=plan, **fields)
            result = dict(execution=execution, plan=plan, status="waiting", requests=["urn:q"])
            return {"request": request, "response": {"action": action, "result": result}}

        run = event("run", "urn:e", inputs={"seed": 1})
        answer = {"request": "urn:q", "value": 7}
        calls = [
            run,
            event("resume", "urn:other", answer=answer),
            event("resume", "urn:e", plan="urn:other-plan", answer=answer),
        ]
        self.assertEqual(scorer._jobs(calls)["urn:e"]["answers"], {})
        calls.append(event("resume", "urn:e", answer=answer))
        self.assertEqual(scorer._jobs(calls)["urn:e"]["answers"], {"urn:q": 7})

    def test_scoring_follows_typed_artifact_and_answer_in_native_execution_graph(self):
        from hashlib import sha256
        from pyoxigraph import NamedNode, RdfFormat, Store
        from kernal.workflow import run

        db = Store()
        code = b"def run(v,p): return {'reading': v['sample'] + 1}"
        ref = "sha256:" + sha256(code).hexdigest()
        db.load(
            input=f"""
          @prefix n: <https://w3id.org/noema/> . @prefix : <urn:t:> .
          :plan {{ :plan n:entry :ask ; n:usesGraph :knowledge ; n:requiresCheck :check . }}
          :knowledge {{
              :component a n:Component ; n:entry :ask ;
                  n:outputPort [ n:portName "reading"; n:concept <urn:noema:type:adc_measurement> ] .
              :ask a n:External ; n:resultKey "sample" ; n:next :produce .
              :produce a n:Bound ; n:source <urn:noema:blob:{ref}> ; n:next :check .
              :check a n:Check ; n:guardKey "reading" ; n:equals 3 ; n:next :end .
              :end a n:Final .
          }}
        """,
            format=RdfFormat.TRIG,
        )

        def export(iri):
            result = Store()
            result.extend(db.quads_for_pattern(None, None, None, NamedNode(iri)))
            return result

        for number, sample in enumerate((2, 5)):
            execution = f"urn:t:run{number}"
            start = run(db, "urn:t:plan", execution, inputs={"seed": 1})
            req = start["request"]
            run(
                db,
                "urn:t:plan",
                execution,
                answer={"request": req, "value": sample},
                load_blob=lambda digest: code,
            )
            job = {"plan": "urn:t:plan", "inputs": {"seed": 1}, "answers": {req: sample}}
            trace = scorer._trace(export, execution, job)
            self.assertEqual(trace["outputs"], {"adc_measurement": sample + 1})
            self.assertEqual(trace["inputs"], {"seed": 1, "sample": sample})
            self.assertEqual(trace["handoffs"], {"sample"})
            self.assertEqual(trace["used_graphs"], {"urn:t:knowledge"})
            self.assertEqual(trace["failed_outputs"], set() if sample == 2 else {"adc_measurement"})
            with self.assertRaises(scorer.ScoreError):
                scorer._trace(export, execution, dict(job, answers={req: -1}))
