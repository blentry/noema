"""Run the same local CWL workflow through cwltool and the RDF execution journal."""

from hashlib import sha1
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from pyoxigraph import Literal, NamedNode, RdfFormat, Store

from kernal import route, workflow
from tests.test_graph_workflow import BLOB, EXEC, N, PLAN, PROV, chart, digest, objects

MAIN = b"""cwlVersion: v1.2
class: Workflow
inputs: {raw: File}
outputs:
  report: {type: File, outputSource: second/report}
steps:
  first:
    run: tools/filter.cwl
    in: {raw: raw}
    out: [report]
  second:
    run: tools/filter.cwl
    in: {raw: first/report}
    out: [report]
"""
TOOL = b"""cwlVersion: v1.2
class: CommandLineTool
baseCommand: sort
arguments: [-r]
inputs:
  raw: {type: File, inputBinding: {position: 1}}
stdout: sorted.txt
outputs:
  report: stdout
"""


class CwlTests(unittest.TestCase):
    def setUp(self):
        self.blobs = {}
        self.raw = b"apple\ncherry\nbanana\n"

    def save(self, raw):
        self.blobs[digest(raw)] = raw
        return digest(raw)

    def chart(self, main=MAIN, tool=TOOL, *, store=None, extra=""):
        return chart(
            f"""
            :start a n:Bound ; n:runtime n:CWL12 ; n:source <{BLOB + self.save(main)}> ;
                n:resource [n:name "tools/filter.cwl" ; n:source <{BLOB + self.save(tool)}>] ;
                n:next :done {extra} . :done a n:Final .
        """,
            db=store,
        )

    def run_cwl(self, db, **kwargs):
        return workflow.run(
            db, PLAN, EXEC, load_blob=self.blobs.__getitem__, save_blob=self.save, **kwargs
        )

    def test_offline_two_step_files_match_native_cli_and_receipt_identities(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "tools").mkdir()
            (directory / "tools/filter.cwl").write_bytes(TOOL)
            (directory / "main.cwl").write_bytes(MAIN)
            (directory / "raw.txt").write_bytes(self.raw)
            (directory / "job.json").write_text(
                json.dumps({"raw": {"class": "File", "path": "raw.txt"}})
            )
            native = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "cwltool",
                    "--no-container",
                    "--outdir",
                    str(directory / "native"),
                    "main.cwl",
                    "job.json",
                ],
                cwd=directory,
                capture_output=True,
                check=True,
                timeout=60,
            )
            reference = json.loads(native.stdout)["report"]
            native_bytes = Path(unquote(urlsplit(reference["location"]).path)).read_bytes()
            store_path = directory / "store"
            db = self.chart(store=Store(store_path), extra='; n:executable "sort"')
            raw_iri = BLOB + self.save(self.raw)
            with patch("requests.sessions.Session.request", side_effect=AssertionError("network")):
                result = self.run_cwl(
                    db,
                    inputs={"raw": {"class": "File", "location": raw_iri, "basename": "raw.txt"}},
                )
            self.assertEqual(result["status"], "completed", result)
            report = result["data"]["report"]
            self.assertEqual((result["actions_used"], result["accepted"]), (1, None))
            self.assertEqual(self.blobs[report["location"][len(BLOB) :]], native_bytes)
            self.assertEqual(native_bytes, b"cherry\nbanana\napple\n")
            for key in ("basename", "size", "checksum", "class"):
                self.assertEqual(report[key], reference[key])
            self.assertEqual(report["checksum"], "sha1$" + sha1(native_bytes).hexdigest())
            (action,) = objects(db, EXEC, N + "actionAttempt")
            (event,) = objects(db, action.value, N + "action")
            (receipt,) = objects(db, event.value, N + "receipt")
            self.assertEqual(objects(db, receipt.value, N + "nativeStatus"), {Literal("success")})
            self.assertEqual(objects(db, event.value, N + "runtime"), {NamedNode(N + "CWL12")})
            used = objects(db, event.value, PROV + "used")
            self.assertLessEqual(
                {
                    NamedNode(BLOB + digest(MAIN)),
                    NamedNode(BLOB + digest(TOOL)),
                    NamedNode(raw_iri),
                },
                used,
            )
            self.assertTrue(
                any(
                    objects(db, item.value, N + "version") == {Literal(version("cwltool"))}
                    for item in used
                )
            )
            self.assertIn(
                NamedNode(report["location"]), objects(db, event.value, PROV + "generated")
            )
            del db
            self.assertEqual(workflow.run(Store(store_path), PLAN, EXEC), result)

    def test_native_failure_is_terminal_and_never_retried(self):
        main = b'cwlVersion: v1.2\nclass: CommandLineTool\nbaseCommand: [sh, -c, "exit 23"]\ninputs: []\noutputs: []\ntemporaryFailCodes: [23]\n'
        db = self.chart(main, extra='; n:replay "idempotent"')
        result = self.run_cwl(db)
        self.assertEqual(
            (result["status"], result["native_status"], result["actions_used"]),
            ("rejected", "temporaryFail", 1),
        )
        self.assertEqual(result, workflow.run(db, PLAN, EXEC))

    def test_interruption_before_receipt_requires_the_observed_outcome(self):
        db = self.chart(extra='; n:replay "idempotent"')
        with (
            patch.object(workflow.Actions, "record", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_cwl(db, inputs={"raw": {"@id": BLOB + self.save(self.raw)}})
        pending = self.run_cwl(db)
        self.assertEqual((pending["actions_used"], pending["reason"]), (1, "outcome_unknown"))
        observed = {
            "report": {
                "class": "File",
                "basename": "observed.txt",
                "location": BLOB + self.save(b"observed"),
            }
        }
        request = {"action_key": pending["action_key"], "outputs": observed}
        stopped = self.run_cwl(db, observed_action=request, revoked=True)
        self.assertEqual(stopped["status"], "recheck_required")
        self.assertEqual(stopped["data"]["report"], observed["report"])
        self.assertEqual(self.run_cwl(db), stopped)
        self.assertEqual(self.run_cwl(db, revoked=False)["actions_used"], 1)

    def test_pins_and_language_are_verified_before_any_attempt(self):
        for main, tool, pattern in [
            (MAIN.replace(b"v1.2", b"v1.1"), TOOL, "v1.2"),
            (
                MAIN.replace(b"tools/filter.cwl", b"https://example.invalid/a.cwl"),
                TOOL,
                "CWL|reference|valid|resolv",
            ),
            (MAIN, TOOL + b"\n", "bytes do not match"),
        ]:
            with self.subTest(pattern=pattern):
                db = self.chart(main, tool)
                if tool != TOOL:
                    self.blobs[digest(tool)] = TOOL
                with self.assertRaisesRegex(Exception, pattern):
                    self.run_cwl(db)
                self.assertFalse(objects(db, EXEC, N + "actionAttempt"))

    def test_detached_python_and_cwl_implementations_share_one_contract(self):
        python_source = b"def run(inputs, parameters): return {'result': inputs['value'] * 2}"
        cwl_source = b"""cwlVersion: v1.2
class: ExpressionTool
requirements:
  InlineJavascriptRequirement: {}
inputs: {value: int}
outputs: {result: int}
expression: "${ return {result: inputs.value * 2}; }"
"""
        python_ref = self.save(python_source)
        cwl_ref = self.save(cwl_source)
        db = Store()
        documents = {
            "urn:test:goal": """
                :goal a n:Goal ; n:available :seed ; n:requires :report ;
                    n:availablePort :input ; n:requiredPort :output .
                :input n:concept :seed ; n:portName "given" ; n:valueType "integer" ;
                    n:min 1 ; n:max 5 .
                :output n:concept :report ; n:portName "requested" ; n:valueType "integer" ;
                    n:min 0 ; n:max 10 .
            """,
            "urn:test:contract": """
                :component a n:Component ; n:version "1" ; n:effect "write" ;
                    n:requires :seed ; n:provides :report ; n:requiresCheck :checked ;
                    n:inputPort :componentInput ; n:outputPort :componentOutput .
                :componentInput n:concept :seed ; n:portName "value" ;
                    n:valueType "integer" ; n:min 0 ; n:max 5 .
                :componentOutput n:concept :report ; n:portName "result" ;
                    n:valueType "integer" ; n:min 0 ; n:max 10 .
                :checked a n:Check ; n:guardKey "result" ; n:equals 6 ; n:next :done .
                :done a n:Final .
            """,
            "urn:test:python": f"""
                :python a n:Implementation ; n:implements :component ;
                    n:componentGraph <urn:test:contract> ; n:version "python-1" ;
                    n:entry :pythonRun .
                :pythonRun a n:Bound ; n:source <{BLOB + python_ref}> ; n:next :checked .
            """,
            "urn:test:cwl": f"""
                :cwl a n:Implementation ; n:implements :component ;
                    n:componentGraph <urn:test:contract> ; n:version "cwl-1" ;
                    n:entry :cwlRun .
                :cwlRun a n:Bound ; n:runtime n:CWL12 ; n:source <{BLOB + cwl_ref}> ;
                    n:next :checked .
            """,
        }
        for graph, document in documents.items():
            db.load(
                input=f"@prefix n: <{N}> . @prefix : <urn:contract:> . " + document,
                format=RdfFormat.TURTLE,
                to_graph=NamedNode(graph),
            )
        snapshots = []
        plans = set()
        for language, source_ref in (("python", python_ref), ("cwl", cwl_ref)):
            implementation_graph = "urn:test:" + language
            execution = implementation_graph + "-run"
            graph, plan = route.check_plan(
                db,
                "urn:test:goal",
                ["urn:test:contract", "urn:test:python", "urn:test:cwl"],
                candidate=[
                    {
                        "component": "urn:contract:component",
                        "graph": "urn:test:contract",
                        "implementation": "urn:contract:" + language,
                        "implementation_graph": implementation_graph,
                    }
                ],
            )
            self.assertEqual(plan["status"], "ready", plan)
            plans.add(plan["plan_graph"])
            db.extend(graph)
            pinned = objects(db, plan["plan_graph"], N + "usesGraph", plan["plan_graph"])
            self.assertEqual(
                pinned,
                {
                    NamedNode(g)
                    for g in ("urn:test:goal", "urn:test:contract", implementation_graph)
                },
            )
            self.assertEqual(
                plan["candidates"][0]["steps"][0]["implementation_graph"], implementation_graph
            )
            options = {"load_blob": self.blobs.__getitem__, "save_blob": self.save}
            with patch("requests.sessions.Session.request", side_effect=AssertionError("network")):
                result = workflow.run(
                    db, plan["plan_graph"], execution, inputs={"urn:contract:seed": 3}, **options
                )
            self.assertEqual(
                (result["status"], result["accepted"], result["actions_used"]),
                ("completed", True, 1),
            )
            self.assertEqual(result["data"], {"urn:contract:seed": 3, "urn:contract:report": 6})
            snapshot = workflow.completed_outputs(db, execution, plan["plan_graph"])
            self.assertEqual(set(snapshot), {"urn:contract:report"})
            delivery = snapshot["urn:contract:report"]
            self.assertEqual(
                (delivery["value"], delivery["data_key"], delivery["required_concept"]),
                (6, "urn:contract:report", "urn:contract:report"),
            )
            self.assertEqual(
                delivery["source_port"].node, NamedNode("urn:contract:componentOutput")
            )
            snapshots.append(snapshot)
            (attempt,) = objects(db, execution, N + "actionAttempt", execution)
            (event,) = objects(db, attempt.value, N + "action", execution)
            (receipt,) = objects(db, event.value, N + "receipt", execution)
            self.assertEqual(
                objects(db, event.value, N + "actionKey", execution), {Literal(event.value)}
            )
            self.assertEqual(
                objects(db, receipt.value, N + "observed", execution), {Literal(False)}
            )
            self.assertEqual(
                json.loads(next(iter(objects(db, receipt.value, N + "value", execution))).value),
                {"result": 6},
            )
            self.assertIn(
                NamedNode(BLOB + source_ref), objects(db, event.value, PROV + "used", execution)
            )
            self.assertTrue(objects(db, event.value, PROV + "generated", execution))
            count = len(db)
            self.assertEqual(workflow.run(db, plan["plan_graph"], execution), result)
            self.assertEqual(len(db), count)
            invalid = workflow.run(
                db,
                plan["plan_graph"],
                execution + "-invalid",
                inputs={"urn:contract:seed": 0},
                load_blob=self.blobs.__getitem__,
                save_blob=self.save,
            )
            self.assertEqual(
                (invalid["status"], invalid["steps"], invalid["actions_used"]), ("rejected", 0, 0)
            )
            self.assertIn("outside", invalid["material_mismatch"])
        self.assertEqual(len(plans), 2)
        self.assertEqual(snapshots[0], snapshots[1])
