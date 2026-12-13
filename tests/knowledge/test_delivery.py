"""A delivery contains just the requested implementation and its pinned dependencies."""

import json

from tests.support.vocabulary import BASE, ProtocolCase, component, document


class DeliveryTests(ProtocolCase):
    def setUp(self):
        super().setUp()
        self.destination = self.base / "recipient"
        self.code = self.upload("run.py", b"def run(): return 42\n")
        self.license = self.upload("COPYING", b"For testing only.\n")
        self.resource = self.upload("coefficients", b"42")

    def revision(self, key, *, extra="", files="", entry=None):
        entry = entry or f"{key}/run.py"
        return self.publish(
            component(
                key,
                properties=f"""
            :{key} n:delivery :{key}-material .
            :{key}-material a n:ImplementationMaterial ; n:entryFile "{entry}" ;
                n:function "run" ; n:licenseFile "{key}/COPYING" ;
                n:environment '{{"python":"3.12"}}'^^rdf:JSON ;
                n:resource [ n:name "{key}/run.py" ; n:source <urn:noema:blob:{self.code}> ],
                    [ n:name "{key}/COPYING" ; n:source <urn:noema:blob:{self.license}> ]
                    {files} .
            {extra}
        """,
            )
        )["graph"]

    def deliver(self, key="client"):
        return self.request(
            "deliver",
            graph=BASE + key + "/v1",
            implementation=BASE + key + "-material",
            directory=str(self.destination),
        )

    def test_corrupt_dependency_never_leaves_a_partial_tree(self):
        child = self.revision(
            "solver",
            files=f""",
            [ n:name "solver/constants" ; n:source <urn:noema:blob:{self.resource}> ]""",
        )
        self.revision(
            "client",
            extra=f"""
            :client-material n:dependency [ n:usesGraph <{child}> ; n:delivery :solver-material ] .
        """,
        )
        receipt = self.deliver()["result"]
        self.assertEqual(json.loads((self.destination / "manifest.json").read_bytes()), receipt)
        self.assertEqual((self.destination / "solver/constants").read_bytes(), b"42")
        self.assertEqual(receipt["files"]["solver/constants"], self.resource)
        self.assertEqual(receipt["implementation"], BASE + "client-material")
        self.assertEqual(receipt["dependencies"][0]["graph"], child)
        self.assertEqual(receipt["environment"], {"python": "3.12"})
        self.assertEqual(receipt["entry"], "client/run.py")
        self.assertEqual(receipt["license"], "client/COPYING")
        self.assertEqual(self.deliver()["result"], receipt)
        self.destination.rename(self.base / "saved")
        (self.project_workspace / "objects" / self.resource[7:]).write_bytes(b"changed")
        self.assertIn("error", self.deliver())
        self.assertFalse(self.destination.exists())

    def test_cannot_select_another_revision_or_silently_repair_changed_bytes(self):
        self.revision("client")
        graph = self.revision("other")
        mismatch = self.request(
            "deliver",
            graph=graph,
            implementation=BASE + "client-material",
            directory=str(self.destination),
        )
        self.assertIn("error", mismatch)
        self.assertFalse(self.destination.exists())
        response = self.deliver()
        self.assertNotIn("error", response, response)
        path = self.destination / "client/run.py"
        path.write_bytes(b"local adaptation")
        self.assertIn("error", self.deliver())
        self.assertEqual(path.read_bytes(), b"local adaptation")

    def test_unavailable_dependency_blocks_new_delivery(self):
        child = self.revision("solver")
        self.revision(
            "client",
            extra=f"""
            :client-material n:dependency [ n:usesGraph <{child}> ; n:delivery :solver-material ] .
        """,
        )
        self.result(
            "disposition",
            graph=child,
            state="withdrawn",
            reason="bad coefficient",
            request=BASE + "withdraw",
        )
        self.assertIn("error", self.deliver())
        self.assertFalse(self.destination.exists())

    def test_detached_implementation_delivery_is_discoverable_and_excludes_other_materials(self):
        graph = self.revision("solver")
        self.publish(
            document(
                BASE + "client/v1",
                f"""
            :impl a n:Implementation ; n:implements :solver ; n:componentGraph <{graph}> ;
                n:version "1" ; n:entry :end ; n:delivery :client-material .
            :end a n:Final .
            :client-material a n:ImplementationMaterial ; n:entryFile "run.py" ;
                n:function "run" ; n:licenseFile "COPYING" ;
                n:environment '{{"python":"3.12"}}'^^rdf:JSON ;
                n:resource [ n:name "run.py" ; n:source <urn:noema:blob:{self.code}> ],
                    [ n:name "COPYING" ; n:source <urn:noema:blob:{self.license}> ] .
            :unrelated n:source <urn:noema:blob:{self.resource}> .
        """,
            )
        )
        (candidate,) = self.result("discover", output=BASE + "Report")["candidates"]
        (offer,) = candidate["implementations"][0]["delivery"]
        receipt = self.result(
            "deliver",
            graph=offer["graph"],
            implementation=offer["implementation"],
            directory=str(self.destination),
        )
        self.assertEqual(receipt["files"], {"run.py": self.code, "COPYING": self.license})
        self.assertEqual(receipt["component"], BASE + "solver")
        self.assertEqual(receipt["owner"], BASE + "impl")
        self.assertEqual(receipt["component_graph"], graph)

    def test_missing_entry_conflicting_files_and_cycles_are_not_deliverable(self):
        self.revision("missing", entry="not-supplied.py")
        self.revision(
            "traversal",
            files=f""",
            [ n:name "../escape" ; n:source <urn:noema:blob:{self.resource}> ]""",
        )
        child = self.revision("solver")
        self.revision(
            "conflict",
            extra=f"""
            :conflict-material n:dependency [ n:usesGraph <{child}> ; n:delivery :solver-material ] .
        """,
            files=f""", [ n:name "solver/run.py" ; n:source <urn:noema:blob:{self.resource}> ]""",
        )
        self.revision(
            "cycle",
            extra=f"""
            :cycle-material n:dependency [ n:usesGraph <{BASE}cycle/v1> ; n:delivery :cycle-material ] .
        """,
        )
        for key in ("missing", "traversal", "conflict", "cycle"):
            with self.subTest(key=key):
                self.assertIn("error", self.deliver(key))
                self.assertFalse(self.destination.exists())
        self.assertFalse((self.base / "escape").exists())
