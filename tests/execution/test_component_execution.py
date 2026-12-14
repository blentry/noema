"""Published code, bytes, and checker evidence survive the native public pipeline."""

from base64 import b64decode
from hashlib import sha256

from tests.support.vocabulary import BASE, ProtocolCase, component


class ComponentExecutionTests(ProtocolCase):
    def test_execution_uses_pinned_source_and_records_checked_binary_outputs(self):
        original = (
            b"def run(inputs, parameters):\n    return {'sample': b'\\xff\\x00' + inputs['raw']}\n"
        )
        source = self.upload("implementation.py", original)
        payload = self.upload("capture.bin", b"observation")
        check = self.upload(
            "check.py",
            b"def check(inputs, parameters):\n    return inputs['sample'] == b'\\xff\\x00observation'\n",
        )
        graph = self.publish(
            component(
                "measure",
                properties=""":measure n:requiresCheck :check ; n:requires :Capture ;
                    n:inputPort [ a n:Port ; n:portName "raw" ; n:concept :Capture ] ;
                    n:outputPort [ a n:Port ; n:portName "sample" ; n:concept :Report ] .""",
                states=f""":measure-entry-1 a n:Bound ; n:source <urn:noema:blob:{source}> ; n:next :check .
            :check a n:Check ; n:source <urn:noema:blob:{check}> ; n:next :done . :done a n:Final .""",
            )
        )["graph"]
        plan = self.checked(
            goal=self.goal("n:requires :Report ; n:available :Capture ; n:requiresCheck :check"),
        )["plan_graph"]
        self.upload("implementation.py", b"raise ValueError('changed implementation')")
        job = {
            "plan": plan,
            "execution": BASE + "run",
            "inputs": {BASE + "Capture": {"@id": "urn:noema:blob:" + payload}},
        }
        result = self.result("run", **job)
        self.assertEqual((result["status"], result["accepted"]), ("completed", True))
        raw = b"\xff\x00observation"
        ref = "sha256:" + sha256(raw).hexdigest()
        self.assertEqual(result["data"][BASE + "Report"], {"@id": "urn:noema:blob:" + ref})
        self.assertEqual(b64decode(self.result("blob", ref="urn:noema:blob:" + ref)["data_base64"]), raw)
        self.assertTrue(
            self.ask(
                job["execution"],
                f"""?run n:executesPlan <{plan}> ; n:usesGraph <{graph}> ;
            n:judgment [ n:accepted true ; n:evidence [ a n:CheckEvidence ; n:passed true ] ] .
            ?event prov:used <urn:noema:blob:{source}> ; prov:generated <urn:noema:blob:{ref}> .""",
            )
        )
        self.assertEqual(self.result("run", **job), result)
        rejected = self.result(
            "run",
            **{
                **job,
                "execution": BASE + "negative",
                "inputs": {
                    BASE + "Capture": {
                        "@id": "urn:noema:blob:" + self.upload("different.bin", b"bad")
                    }
                },
            },
        )
        self.assertEqual((rejected["status"], rejected["accepted"]), ("rejected", False))
        self.assertNotEqual(rejected["judgment"], result["judgment"])

    def test_missing_pinned_source_can_be_supplied_before_publication(self):
        raw = b"def run(inputs, parameters):\n    return {'report': 4}\n"
        ref = "sha256:" + sha256(raw).hexdigest()
        draft = component(
            "late",
            properties=':late n:outputPort [ a n:Port ; n:portName "report" ; n:concept :Report ] .',
            states=f""":late-entry-1 a n:Bound ; n:source <urn:noema:blob:{ref}> ;
                n:next :done . :done a n:Final .""",
        )
        def preview():
            return self.request("publish", document=draft, kind="knowledge")

        self.assertIn(ref[7:], preview()["error"]["message"])
        self.assertNotEqual(self.upload("repair.py", raw + b"# other revision\n"), ref)
        self.assertIn("error", preview())
        self.assertEqual(self.upload("repair.py", raw), ref)
        self.publish(draft)
        plan = self.checked(goal=self.goal())["plan_graph"]
        job = {"plan": plan, "execution": BASE + "late-run"}
        self.assertEqual(self.result("run", **job, max_steps=1)["status"], "limit")
        completed = self.result("resume", **job)
        self.assertEqual(
            (completed["status"], completed["data"][BASE + "Report"]), ("completed", 4)
        )
