"""Offline assessment delivery through the local MCP dispatcher."""

from base64 import b64decode
from hashlib import sha256
import json
from shutil import copytree
from unittest.mock import patch

from pyoxigraph import (
    CanonicalizationAlgorithm,
    Dataset,
    Literal,
    NamedNode,
    Quad,
    RdfFormat,
    serialize,
)

from noema import bundle, graph_workspace as ws, ontology
from noema.knowledge import n
from tests.support.assessment import CaseFixture, ex
from tests.support.vocabulary import BASE, ProtocolCase, component, document


BLOB_IRI = "urn:noema:blob:"
EXECUTES_PLAN = "https://w3id.org/noema/executesPlan"


class KnowledgeBundleTests(ProtocolCase):
    def setUp(self):
        super().setUp()
        fixture = CaseFixture()
        fixture.setUp()
        self.revision = fixture.graph.value
        program = ex("workflow-revision")
        self.program = program.value
        fixture.turtle(
            ":component n:scope :scope ; n:claim :claim ; n:provides :number ; "
            "n:usesGraph :workflow-revision ."
        )
        for state in (ex("target"), ex("end")):
            for quad in list(fixture.db.quads_for_pattern(state, None, None, fixture.graph)):
                fixture.db.remove(quad)
                fixture.db.add(Quad(quad.subject, quad.predicate, quad.object, program))
        for index, (ref, raw) in enumerate(fixture.blobs.items()):
            self.assertEqual(self.upload(f"evaluation-input-{index}", raw), ref)
        for graph in (program, fixture.graph):
            rows = fixture.db.quads_for_pattern(None, None, None, graph)
            self.publish(json.loads(serialize(rows, format=RdfFormat.JSON_LD)))
        self.assessment = self.result(
            "assess", case=ex("case").value, graphs=[self.revision, self.program]
        )
        self.assertEqual(
            (self.assessment["status"], self.assessment["verdict"], self.assessment["positive"]),
            ("passed", "pass", True),
            self.assessment,
        )
        self.expected_bytes = dict(fixture.blobs)
        self.input_ref = fixture.input_ref
        self.assertTrue(self.expected_bytes)
        self.bundle = self.base / "delivery"

    def _export_bundle(self):
        self.result(
            "export-bundle", roots=[self.assessment["assessment_graph"]], directory=str(self.base / self.bundle.name)
        )

    def _snapshot(self, graphs):
        snapshot = {}
        for graph in sorted(graphs):
            data = Dataset(self.graph(graph))
            data.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
            snapshot[graph] = set(data)
        return snapshot

    def _read_blob(self, ref):
        return b64decode(self.result("blob", ref=BLOB_IRI + ref)["data_base64"])

    def test_import_preserves_assessment_and_dependencies_and_is_idempotent(self):
        assessment = self.assessment["assessment_graph"]
        execution = self.assessment["execution"]
        (plan,) = {
            quad.object.value
            for quad in self.graph(execution)
            if quad.subject.value == execution and quad.predicate.value == EXECUTES_PLAN
        }
        source = self._snapshot({assessment, execution, plan, self.revision, self.program})
        references = {
            term.value.removeprefix(BLOB_IRI)
            for graph in source.values()
            for quad in graph
            for term in (quad.subject, quad.object)
            if isinstance(term, NamedNode) and term.value.startswith(BLOB_IRI)
        }
        self.assertTrue(self.expected_bytes.keys() <= references)
        for ref in references - self.expected_bytes.keys():
            self.expected_bytes[ref] = self._read_blob(ref)
        unrelated = self.goal(name="unrelated-goal")
        unrelated_blob = self.upload("unrelated.txt", b"not part of the assessment")
        self._export_bundle()

        self.workspace.rename(self.base / "offline-source")
        recipient = self.base / "recipient"
        recipient.mkdir()
        self.bundle = self.bundle.rename(recipient / self.bundle.name)
        self.base = recipient
        self.workspace = recipient / "workspace"
        baseline = set(self.result("inspect")["graphs"])
        self.result("import-bundle", directory=str(self.base / self.bundle.name))
        imported = set(self.result("inspect")["graphs"])
        self.assertTrue(source.keys() <= imported, source.keys() - imported)
        self.assertNotIn(unrelated, imported)
        self.assertIn("error", self.request("blob", ref=BLOB_IRI + unrelated_blob))
        self.assertEqual(self._snapshot(source), source)
        self.assertIn(assessment, self.result("impact", graph=self.revision)["assessments"])

        judgment = self.assessment["judgment"]
        self.assertTrue(
            self.ask(
                assessment,
                f"""
            <{assessment}> n:caseJudgment <{judgment}> .
            <{judgment}> n:verdict "pass" ; n:positive true ; n:axis "verification" ;
                n:scope <{ex("scope").value}> ; n:scopeVersion "1" .
        """,
            )
        )
        self.assertTrue(
            self.ask(
                self.revision,
                f"""
            {ex("scope")} a n:FixedMaterialScope ; n:material {ex("input")} .
            {ex("input")} n:source <{BLOB_IRI}{self.input_ref}> .
        """,
            )
        )
        (candidate,) = self.result("discover", output=ex("number").value)["candidates"]
        self.assertEqual(candidate["graph"], self.revision)
        for ref, expected in self.expected_bytes.items():
            with self.subTest(ref=ref):
                self.assertEqual(self._read_blob(ref), expected)

        self.assertEqual(self.result("assess", case=ex("case").value), self.assessment)
        first_import = self._snapshot(imported - baseline)
        self.result("import-bundle", directory=str(self.base / self.bundle.name))
        self.assertEqual(set(self.result("inspect")["graphs"]), imported)
        self.assertEqual(self._snapshot(first_import), first_import)
        for ref, expected in self.expected_bytes.items():
            self.assertEqual(self._read_blob(ref), expected, ref)

    def test_damaged_or_missing_payload_leaves_recipient_empty(self):
        self._export_bundle()
        manifest = json.loads((self.bundle / "manifest.json").read_bytes())
        for section in ("graphs", "blobs"):
            entries = manifest[section]
            if isinstance(entries, dict):
                entries = entries.values()
            entries = list(entries)
            self.assertTrue(entries)
            self.assertTrue(all(isinstance(entry.get("path"), str) for entry in entries))
            for failure in ("corrupt", "missing"):
                with self.subTest(section=section, failure=failure):
                    damaged = self.base / f"{section}-{failure}"
                    copytree(self.bundle, damaged)
                    paths = [damaged / entry["path"] for entry in entries]
                    self.assertGreaterEqual(len(paths), 2)
                    payload = paths[-1]
                    if failure == "missing":
                        payload.unlink()
                    elif section == "graphs":
                        payload.write_bytes(paths[0].read_bytes())
                    else:
                        payload.write_bytes(payload.read_bytes() + b"\x00")

                    self.workspace = self.base / f"recipient-{damaged.name}"
                    baseline = self.result("inspect")["graphs"]
                    reply = self.request("import-bundle", directory=str(damaged))
                    self.assertEqual(reply["action"], "import-bundle", reply)
                    self.assertIn("error", reply, reply)
                    self.assertEqual(self.result("inspect")["graphs"], baseline)
                    self.assertEqual(
                        self.result("discover", output=ex("number").value)["candidates"], []
                    )
                    for ref in self.expected_bytes:
                        self.assertIn("error", self.request("blob", ref=BLOB_IRI + ref), ref)

    def test_registry_is_required_and_terminal_pointer_must_be_unique(self):
        self._export_bundle()
        path = self.bundle / "manifest.json"
        original = path.read_bytes()
        self.workspace = self.base / "recipient"
        for graph, predicate in (
            (self.revision, ws.KIND),
            (self.revision, ws.DIGEST),
            (self.assessment["assessment_graph"], n("terminalAssessment")),
            (self.assessment["assessment_graph"], ws.DIGEST),
        ):
            with self.subTest(graph=graph, predicate=predicate):
                manifest = json.loads(original)
                entry = next(row for row in manifest["graphs"] if row["graph"] == graph)
                registry = entry["registry"]
                entry["registry"] = [r for r in registry if r[1] != predicate.value]
                self.assertLess(len(entry["registry"]), len(registry))
                del manifest["digest"]
                manifest["digest"] = bundle._manifest_digest(manifest)
                path.write_text(json.dumps(manifest))
                self.assertIn(
                    "error",
                    self.request("import-bundle", directory=str(self.base / self.bundle.name)),
                )
                self.assertFalse((self.project_workspace / "objects").exists())
        path.write_bytes(original)
        result = NamedNode(self.assessment["assessment_graph"])
        base = NamedNode(result.value.split("/result/")[0])
        wrong = Quad(base, n("terminalAssessment"), ex("other-outcome"), ws.REGISTRY)
        with ws.open_workspace(self.project_workspace) as db:
            db.add(wrong)
        del db
        self.assertIn(
            "error", self.request("import-bundle", directory=str(self.base / self.bundle.name))
        )
        with ws.open_workspace(self.project_workspace) as db:
            self.assertFalse(db.contains_named_graph(result))
            self.assertIn(wrong, db)

    def test_reimport_preserves_project_materials_without_admitting_them(self):
        self._export_bundle()
        self.workspace = self.base / "recipient"
        for _ in range(2):
            result = self.result("import-bundle", directory=str(self.bundle))
            self.assertEqual(result["roots"], [self.assessment["assessment_graph"]])
            self.assertFalse((self.workspace / "library").exists())
            (card,) = self.result("discover", output=ex("number").value)["candidates"]
            self.assertEqual(card["sources"], ["project"])
            for ref, raw in self.expected_bytes.items():
                self.assertEqual(ws.read_blob(self.project_workspace, ref), raw)

    def test_failed_commit_preserves_existing_material(self):
        self._export_bundle()
        recipient = self.base / "recipient"
        existing = self.expected_bytes[self.input_ref]
        ws.write_blob(recipient, existing)
        with ws.open_workspace(recipient) as db:
            baseline = set(db.named_graphs())

            def fail_commit(*args):
                for ref, raw in self.expected_bytes.items():
                    self.assertEqual(ws.read_blob(recipient, ref), raw)
                raise OSError("RDF commit failed")

            with patch.object(bundle, "_commit_graphs", side_effect=fail_commit):
                with self.assertRaisesRegex(OSError, "RDF commit failed"):
                    bundle.import_bundle(db, recipient, self.bundle)
            self.assertEqual(set(db.named_graphs()), baseline)
            self.assertEqual(
                {p.name for p in (recipient / "objects").iterdir()}, {self.input_ref[7:]}
            )
            self.assertEqual(ws.read_blob(recipient, self.input_ref), existing)

            # The bundle itself must be valid even with a matching local blob.
            (self.bundle / "objects" / self.input_ref[7:]).write_bytes(b"damaged")
            with patch.object(bundle, "_commit_graphs") as commit:
                with self.assertRaisesRegex(ValueError, "Blob checksum"):
                    bundle.import_bundle(db, recipient, self.bundle)
                commit.assert_not_called()

    def test_export_refuses_an_assessment_with_a_missing_dependency_digest(self):
        graph = NamedNode(self.assessment["assessment_graph"])
        with ws.open_workspace(self.project_workspace) as db:
            pin = next(db.quads_for_pattern(NamedNode(self.program), ws.DIGEST, None, graph))
            db.remove(pin)
            db.remove(next(db.quads_for_pattern(graph, ws.DIGEST, None, ws.REGISTRY)))
            digest = ws.fingerprint(db.quads_for_pattern(None, None, None, graph))
            db.add(Quad(graph, ws.DIGEST, Literal(digest), ws.REGISTRY))
        del db
        reply = self.request(
            "export-bundle", roots=[graph.value], directory=str(self.base / self.bundle.name)
        )
        self.assertIn("error", reply)
        self.assertFalse(self.bundle.exists())


class PublicGraphBundleTests(ProtocolCase):
    def test_plan_bundle_keeps_selected_pins_but_not_comparison_only_graphs(self):
        plan = BASE + "plan"
        revision = self.publish(component("chosen"))["graph"]
        unrelated = self.publish(component("unused"))["graph"]
        rows = ws.jsonld(
            document(
                plan,
                f"""
            :plan a n:Plan ; n:status n:ready ; n:entry :end ; n:selected :used ;
                n:candidate :used, :alternative ; n:partialCandidate :partial .
            :used n:usesGraph <{revision}> .
            :alternative n:usesGraph <{unrelated}> ; n:connection :wire .
            :wire n:usesGraph <{unrelated}> .
            :partial n:componentGraph <{unrelated}> .
            :end a n:Final .
        """,
            )
        )
        with ws.open_workspace(self.project_workspace) as db:
            db.extend([*rows, Quad(NamedNode(plan), ws.KIND, Literal("plan"), ws.REGISTRY)])
        del db
        delivery = self.base / "delivery"
        self.result("export-bundle", roots=[plan], directory=str(delivery))
        manifest = json.loads((delivery / "manifest.json").read_bytes())
        self.assertEqual({g["graph"] for g in manifest["graphs"]}, {plan, revision})
        self.workspace = self.base / "recipient"
        self.result("import-bundle", directory=str(delivery))
        self.assertNotIn(unrelated, self.result("inspect")["graphs"])
        self.assertTrue(self.ask(plan, f":alternative n:usesGraph <{unrelated}> ."))
        self.assertEqual(self.result("impact", graph=revision)["plans"], [plan])

    def test_real_checked_execution_delivers_inline_input_and_semantic_proof(self):
        raw = b'def run(inputs, parameters): return {"value": inputs["number"] + 1}'
        source = self.upload("increment.py", raw)
        revision = self.publish(
            component(
                "increment",
                properties="""
                :increment n:requires :number ; n:inputPort :in ; n:outputPort :out .
                :in n:portName "number" ; n:concept :number .
                :out n:portName "value" ; n:concept :Report .
            """,
                states=f""":increment-entry-1 a n:Bound ; n:source <{BLOB_IRI}{source}> ;
                n:next :end . :end a n:Final .""",
            )
        )["graph"]
        goal = self.goal("n:available :number ; n:requires :Report")
        checked = self.checked(goal=goal)
        plan = checked["plan_graph"]
        execution = BASE + "execution"
        inputs = {BASE + "number": 7}
        result = self.result("run", plan=plan, execution=execution, inputs=inputs)
        self.assertEqual(result["status"], "completed")
        ref = "sha256:" + sha256(b"7").hexdigest()
        self.assertFalse((self.project_workspace / "objects" / ref[7:]).exists())

        self.result("export-bundle", roots=[execution], directory=str(self.base / "delivery"))
        self.workspace = self.base / "recipient"
        self.result("import-bundle", directory=str(self.base / "delivery"))
        proof = checked["semantic_check"]
        self.assertTrue(
            {
                revision,
                goal,
                plan,
                execution,
                proof["result_ref"],
                proof["reasoning_graph"],
                proof["evidence_graph"],
            }
            <= set(self.result("inspect")["graphs"])
        )
        self.assertEqual(b64decode(self.result("blob", ref=BLOB_IRI + ref)["data_base64"]), b"7")
        self.assertEqual(self.result("run", plan=plan, execution=execution), result)

    def test_transitive_pinned_modules_and_graph_names_used_as_plain_values(self):
        unrelated = self.goal()
        modules = {m["id"]: m["graph"] for m in ontology.modules()}
        engineering = modules["noema-engineering"]
        imported = self.publish(
            document(
                BASE + "domain",
                f"""
            :extension a owl:Ontology ; owl:versionIRI :edition ;
                owl:imports <{engineering}> .
        """,
            ),
            "ontology",
        )["graph"]
        root = self.publish(
            document(
                BASE + "model",
                f"""
            :model owl:imports :edition ; :example <{unrelated}> .
        """,
            ),
            "model",
        )["graph"]
        self.result("export-bundle", roots=[root], directory=str(self.base / "delivery"))
        manifest = json.loads((self.base / "delivery/manifest.json").read_bytes())
        self.assertEqual(set(manifest["modules"]), set(ontology.import_closure([engineering])))
        self.assertEqual({g["graph"] for g in manifest["graphs"]}, {root, imported})
        self.workspace = self.base / "recipient"
        self.result("import-bundle", directory=str(self.base / "delivery"))
        self.assertNotIn(unrelated, self.result("inspect")["graphs"])

    def test_failed_object_write_and_preexisting_damage_leave_no_partial_delivery(self):
        refs = sorted(self.upload(str(i), str(i).encode()) for i in range(3))
        root = self.publish(
            document(
                BASE + "root",
                ":root n:source " + ", ".join(f"<{BLOB_IRI}{ref}>" for ref in refs) + " .",
            )
        )["graph"]
        self.result("export-bundle", roots=[root], directory=str(self.base / "delivery"))
        self.workspace = self.base / "recipient"
        objects = self.project_workspace / "objects"
        objects.mkdir(parents=True)
        existing = objects / refs[-1][7:]
        existing.write_bytes(b"damaged")
        self.assertIn("error", self.request("import-bundle", directory=str(self.base / "delivery")))
        self.assertEqual(list(objects.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"damaged")
        existing.unlink()

        write = ws.write_blob

        def fail_after_install(directory, raw):
            ref = write(directory, raw)
            if ref == refs[1]:
                raise OSError("interrupted blob install")
            return ref

        with patch.object(bundle.ws, "write_blob", side_effect=fail_after_install):
            self.assertIn("error", self.request("import-bundle", directory=str(self.base / "delivery")))
        self.assertEqual(list(objects.iterdir()), [])
        self.assertNotIn(root, self.result("inspect")["graphs"])
        self.result("import-bundle", directory=str(self.base / "delivery"))
        self.assertEqual({p.name for p in objects.iterdir()}, {r[7:] for r in refs})
