"""Publication, inspection and local files through the same envelope as CLI clients."""

import base64
import json
import subprocess
import sys

from tests.vocabulary_fixtures import BASE, ProtocolCase, component, document


class LocalProtocolTests(ProtocolCase):
    def test_preview_republish_and_collision_are_atomic(self):
        first = component("probe")
        preview = self.publish(first, preview=True)
        self.assertTrue(preview["preview"])
        self.assertNotIn(preview["graph"], self.result("inspect")["graphs"])
        published = self.publish(first)
        self.assertEqual(published["digest"], preview["digest"])
        exported = self.result("inspect", graph=published["graph"])["document"]
        replay = self.publish(exported)
        self.assertEqual(replay["digest"], published["digest"])
        changed = component("probe", provides=":Another")
        self.assertIn("error", self.request("publish", kind="knowledge", document=changed))
        self.assertTrue(self.ask(published["graph"], ":probe n:provides :Report ."))
        self.assertFalse(self.ask(published["graph"], ":probe n:provides :Another ."))

    def test_rejected_shapes_are_absent_from_inspect_and_discovery(self):
        cases = [
            ("knowledge", ":bad a n:Component ; n:entry :run ; n:provides :Never ."),
            ("goal", ':bad a n:Goal ; n:requires "a label" .'),
            ("ontology", ":bad a owl:Class ."),
        ]
        graph = BASE + "bad"
        for kind, triples in cases:
            with self.subTest(kind=kind):
                reply = self.request("publish", kind=kind, document=document(graph, triples))
                self.assertEqual(reply["error"]["code"], "invalid_request", reply)
                self.assertNotIn(graph, self.result("inspect")["graphs"])
        self.assertEqual(self.result("discover", output=BASE + "Never")["candidates"], [])

    def test_cli_file_paths_resolve_against_the_request_directory(self):
        directory = self.base / "experiment"
        directory.mkdir()
        original = b"\x00\xffold capture\n"
        path = directory / "sample.bin"
        path.write_bytes(original)
        request = directory / "upload.json"
        request.write_text(json.dumps({"file": path.name}), encoding="utf-8")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "kernal",
                "--workspace",
                str(self.workspace),
                "blob",
                "--input",
                str(request),
            ],
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        ref = json.loads(proc.stdout)["result"]["ref"]
        path.write_bytes(b"second capture")
        second = self.result("blob", file="experiment/sample.bin")["ref"]
        self.assertNotEqual(ref, second)
        self.assertEqual(base64.b64decode(self.result("blob", ref=ref)["data_base64"]), original)
