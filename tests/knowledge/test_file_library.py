"""File library acceptance through the same dispatch entry point as MCP."""

from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
from threading import Barrier
from unittest.mock import patch

from noema.api import dispatch
from tests.support.vocabulary import BASE, DECISION, ProtocolCase, component, document


EMPTY = {"format": 2, "revisions": []}
MANIFEST = "library.json"


def git(directory, *args):
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=directory,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout


class FileLibraryTests(ProtocolCase):
    def setUp(self):
        super().setUp()
        self.library = self.base / "components"
        self.library.mkdir()
        (self.library / MANIFEST).write_text(json.dumps(EMPTY), encoding="utf-8")
        self.project = self.base / "project"
        self.project.mkdir()

    def request(self, action, *, workspace=None, library=None, **parameters):
        return dispatch(
            self.workspace if workspace is None else workspace,
            {"project_root": str(self.project), "action": action, **parameters},
            library=self.library if library is None else library,
        )

    def preview(self, *, workspace=None, **draft):
        revision = self.result("publish", workspace=workspace, kind="knowledge", **draft)
        preview = self.result("admit", workspace=workspace, graph=revision["graph"], preview=True)
        self.assertEqual(preview["digest"], revision["digest"])
        paths = preview["library_files"]
        self.assertIsInstance(paths, list)
        self.assertTrue(paths, preview)
        for entry in paths:
            self.assertIsInstance(entry, str)
            path = Path(entry)
            self.assertFalse(path.is_absolute(), entry)
            self.assertNotIn("..", path.parts)
            self.assertTrue(path.parts, entry)
        return preview

    def accept(self, preview, *, workspace=None):
        result = self.result(
            "admit",
            workspace=workspace,
            graph=preview["graph"],
            review=preview["review"],
            decision=DECISION,
        )
        self.assertFalse(result.get("preview"), result)
        for relative in preview["library_files"]:
            self.assertTrue((self.library / relative).is_file(), relative)
        return result

    def plan_for(self, goal, name):
        (card,) = self.result("discover", query=name)["candidates"]
        call = {"component": card["component"], "graph": card["graph"]}
        plan = self.result("check-plan", goal=goal, candidate=[call])
        self.assertEqual(plan["status"], "ready", plan)
        return plan["plan_graph"]

    def switch_to_fresh_clone(self):
        clone = self.base / "clone"
        git(self.base, "clone", "-q", "--no-local", str(self.library), str(clone))
        for directory in (self.library, self.workspace, self.project):
            shutil.rmtree(directory)
        self.library = clone
        self.workspace = self.base / "recipient"
        self.project = self.base / "recipient-project"
        self.project.mkdir()

    def test_clone_recovers_two_same_named_sources_in_a_new_workspace(self):
        git(self.library, "init", "-q", "-b", "published")
        graph_ids = set()
        files = {MANIFEST}
        for name, value in (("left", 17), ("right", 29)):
            folder = self.project / name
            folder.mkdir()
            material = folder / "reading.json"
            material.write_text(str(value), encoding="utf-8")
            ref = self.result("blob", file=str(material))["ref"]
            graph = component(
                name,
                states=f"""
                :{name}-entry-1 a n:Data ; n:source <urn:noema:blob:{ref}> ;
                    n:mediaType "application/json" ; n:resultKey :Report ; n:next :end .
                :end a n:Final .
            """,
            )
            source = folder / "component.jsonld"
            source.write_text(json.dumps(graph), encoding="utf-8")
            preview = self.preview(file=str(source))
            files.update(preview["library_files"])
            graph_ids.add(self.accept(preview)["graph"])

        git(self.library, "add", "--", *sorted(files))
        git(self.library, "commit", "-qm", "Publish both readings")
        self.switch_to_fresh_clone()
        cards = self.result("discover", output=BASE + "Report")["candidates"]
        self.assertEqual({c["graph"] for c in cards}, graph_ids)
        goal = self.goal()
        for name, value in (("left", 17), ("right", 29)):
            with self.subTest(name=name):
                plan = self.plan_for(goal, name)
                run = self.result("run", plan=plan, execution=BASE + "run-" + name)
                self.assertEqual(
                    (run["status"], run["data"][BASE + "Report"]), ("completed", value)
                )

    def test_removed_revision_or_other_branch_blocks_run_and_resume_but_keeps_history(self):
        manifest = self.library / MANIFEST
        git(self.library, "init", "-q", "-b", "empty")
        git(self.library, "add", "--", MANIFEST)
        git(self.library, "commit", "-qm", "Empty library")
        git(self.library, "switch", "-qc", "with-meter")
        draft = self.constant_component("meter", 37)
        preview = self.preview(document=draft)
        revision = self.accept(preview)["graph"]
        git(self.library, "add", "--", MANIFEST, *preview["library_files"])
        git(self.library, "commit", "-qm", "Publish meter")
        self.workspace = self.base / "library-reader"
        plan = self.plan_for(self.goal(), "meter")
        historical = BASE + "completed-before-removal"
        self.assertEqual(
            self.result("run", plan=plan, execution=historical)["data"][BASE + "Report"], 37
        )

        for change in ("remove-entry", "switch-branch"):
            with self.subTest(change=change):
                pending = {"plan": plan, "execution": BASE + change + "-pending"}
                fresh = {"plan": plan, "execution": BASE + change + "-fresh"}
                pause = self.result("run", **pending, max_steps=1)
                self.assertEqual((pause["status"], pause["steps"]), ("limit", 1))
                if change == "remove-entry":
                    # Leave all revision files in place. Only the catalog entry disappears.
                    manifest.write_text(json.dumps(EMPTY), encoding="utf-8")
                else:
                    git(self.library, "switch", "-q", "empty")
                self.assertEqual(self.result("discover")["candidates"], [])
                for action, job in (("run", fresh), ("resume", pending)):
                    reply = self.request(action, **job)
                    if "error" not in reply:
                        stopped = reply["result"]
                        self.assertEqual(stopped["status"], "recheck_required", reply)
                        if action == "resume":
                            self.assertEqual(stopped["steps"], pause["steps"])
                self.assertTrue(self.ask(revision, ":meter n:version '1' ."))
                self.assertTrue(self.ask(plan, f"?p n:usesGraph <{revision}> ."))
                self.assertTrue(
                    self.ask(historical, f"?e n:executesPlan <{plan}> ; n:status 'completed' .")
                )
                if change == "remove-entry":
                    git(self.library, "restore", "--", MANIFEST)
                else:
                    git(self.library, "switch", "-q", "with-meter")
                self.assertEqual(
                    [c["graph"] for c in self.result("discover")["candidates"]], [revision]
                )
                for action, job in (("run", fresh), ("resume", pending)):
                    done = self.result(action, **job)
                    self.assertEqual(
                        (done["status"], done["data"][BASE + "Report"]), ("completed", 37)
                    )

    def test_preview_and_repeated_publication_leave_one_identical_revision(self):
        draft = self.constant_component("repeatable", 51)
        preview = self.preview(document=draft)
        self.assertEqual(json.loads((self.library / MANIFEST).read_text()), EMPTY)
        self.assertEqual(self.result("discover")["candidates"][0]["sources"], ["project"])
        first = self.accept(preview)
        paths = {self.library / path for path in [MANIFEST, *preview["library_files"]]}
        original = {path: path.read_bytes() for path in paths}
        second = self.accept(preview)
        self.assertEqual((first["graph"], first["digest"]), (second["graph"], second["digest"]))
        self.assertEqual({path: path.read_bytes() for path in paths}, original)
        self.assertEqual(len(json.loads((self.library / MANIFEST).read_text())["revisions"]), 1)
        cards = self.result("discover", workspace=self.base / "fresh")["candidates"]
        self.assertEqual([c["graph"] for c in cards], [first["graph"]])

    def test_old_manifest_and_missing_or_changed_author_decision_are_not_accepted(self):
        self.accept(self.preview(document=component("meter")))
        manifest = self.library / MANIFEST
        original = manifest.read_bytes()
        for case in ("old", "remove", "decision", "review", "digest", "candidates"):
            with self.subTest(case=case):
                data = json.loads(original)
                entry = data["revisions"][0]
                if case == "old":
                    data["format"] = 1
                elif case == "remove":
                    del entry["admission"]
                elif case == "decision":
                    entry["admission"]["decision"]["reason"] = "changed"
                elif case == "candidates":
                    entry["admission"]["reuse_candidates"].append({"graph": BASE + "other"})
                else:
                    entry["admission"][case] = "sha256:" + "0" * 64
                manifest.write_text(json.dumps(data))
                self.assertIn("error", self.request("discover"))
                self.assertIn("error", self.request("discover", workspace=self.base / "fresh"))

    def test_comparison_is_not_a_dependency_but_a_used_revision_requires_admission(self):
        comparison = self.publish(component("other"))["graph"]
        dependency = self.publish(component("part", provides=":Part"))["graph"]
        parent = self.publish(
            component("parent", properties=f":parent n:usesGraph <{dependency}> .")
        )["graph"]
        self.assertIn("error", self.request("admit", graph=parent, preview=True))
        self.admit(dependency)
        release = self.admit(parent)
        self.assertEqual([r["graph"] for r in release["reuse_candidates"]], [comparison])
        manifest = json.loads((self.library / MANIFEST).read_bytes())
        expected = {parent, dependency}
        self.assertEqual({r["graph"] for r in manifest["revisions"]}, expected)
        bundle = self.base / "delivery"
        self.result("export-bundle", roots=[parent], directory=str(bundle))
        rows = json.loads((bundle / "manifest.json").read_bytes())["graphs"]
        self.assertEqual({r["graph"] for r in rows}, expected)
        for source, blocked in ((comparison, False), (dependency, True)):
            self.result(
                "disposition",
                graph=source,
                request=source + "/stop",
                state="withdrawn",
                reason="changed",
            )
            self.assertEqual(self.result("impact", graph=parent)["unavailable"], blocked)

    def test_failed_manifest_replace_preserves_prior_publication_and_allows_retry(self):
        prior = self.accept(self.preview(document=self.constant_component("prior", 19)))["graph"]
        draft = self.constant_component("next-reading", 73)
        preview = self.preview(document=draft)
        revision = preview["graph"]
        manifest = self.library / MANIFEST
        replace = os.replace

        def library_files():
            return {p: p.read_bytes() for p in self.library.rglob("*") if p.is_file()}

        before = library_files()

        def fail_new_manifest(source, target):
            if target == manifest and Path(source).read_bytes() != before[manifest]:
                raise OSError("injected manifest replacement failure")
            return replace(source, target)

        with patch("noema.file_library.os.replace", new=fail_new_manifest):
            reply = self.request(
                "admit",
                graph=revision,
                review=preview["review"],
                decision=DECISION,
            )
        self.assertIn("injected manifest replacement failure", reply["error"]["message"])
        self.assertEqual(library_files(), before)
        self.assertIn(revision, self.result("inspect")["graphs"])
        reader = self.base / "reader"
        cards = self.result("discover", workspace=reader)["candidates"]
        self.assertEqual([card["graph"] for card in cards], [prior])

        published = self.accept(preview)
        after = library_files()
        replay = self.accept(preview)
        self.assertEqual((replay["graph"], replay["digest"]), (revision, published["digest"]))
        self.assertEqual(library_files(), after)
        entries = json.loads(manifest.read_bytes())["revisions"]
        self.assertCountEqual([entry["graph"] for entry in entries], [prior, revision])
        self.workspace = reader
        plan = self.plan_for(self.goal(), "next-reading")
        run = self.result("run", plan=plan, execution=BASE + "after-retry")
        self.assertEqual((run["status"], run["data"][BASE + "Report"]), ("completed", 73))

    def test_clone_supplies_pinned_knowledge_graph_and_its_source_blob(self):
        git(self.library, "init", "-q", "-b", "published")
        payload = b'{"reading": 47}\n'
        source = self.project / "reading.json"
        source.write_bytes(payload)
        ref = self.result("blob", file=str(source))["ref"]
        dependency = BASE + "data-step/v1"
        step = document(
            dependency,
            f"""
            :reader-entry-1 a n:Data ; n:source <urn:noema:blob:{ref}> ;
                n:mediaType "application/json" ; n:resultKey :Report ; n:next :finished .
            :finished a n:Final .
        """,
        )
        self.publish(step)
        self.assertEqual(json.loads((self.library / MANIFEST).read_bytes()), EMPTY)
        draft = component("reader", properties=f":reader n:usesGraph <{dependency}> .", states="")
        preview = self.preview(document=draft)
        revision = self.accept(preview)["graph"]
        git(self.library, "add", "--", *preview["library_files"])
        git(self.library, "commit", "-qm", "Reader with pinned data step")
        self.switch_to_fresh_clone()
        self.assertTrue(self.ask(revision, f":reader n:usesGraph <{dependency}> ."))
        self.assertTrue(self.ask(dependency, f":reader-entry-1 n:source <urn:noema:blob:{ref}> ."))
        self.assertEqual(
            b64decode(self.result("blob", ref=ref)["data_base64"], validate=True), payload
        )
        plan = self.plan_for(self.goal(), "reader")
        run = self.result("run", plan=plan, execution=BASE + "clone-run")
        self.assertEqual(
            (run["status"], run["data"][BASE + "Report"]), ("completed", {"reading": 47})
        )

    def test_publish_refuses_an_unavailable_source_blob(self):
        ref = "sha256:" + "7" * 64
        draft = component(
            "missing",
            states=f"""
            :missing-entry-1 a n:Data ; n:source <urn:noema:blob:{ref}> ;
                n:mediaType "application/json" ; n:resultKey :Report ; n:next :end .
            :end a n:Final .
        """,
        )
        params = {"kind": "knowledge", "document": draft}
        reply = self.request("publish", **params)
        self.assertIn("error", reply)
        self.assertEqual(json.loads((self.library / MANIFEST).read_text()), EMPTY)
        self.assertEqual(self.result("discover")["candidates"], [])

    def test_missing_or_modified_checkout_blob_cannot_be_masked_by_cached_bytes(self):
        draft = self.constant_component("sample", 78713)
        preview = self.preview(document=draft)
        self.accept(preview)
        payloads = [self.library / entry for entry in preview["library_files"]]
        (material,) = [path for path in payloads if path.read_bytes() == b"78713"]
        self.workspace = self.base / "consumer"
        plan = self.plan_for(self.goal(), "sample")
        warm = self.result("run", plan=plan, execution=BASE + "warm")
        self.assertEqual(warm["data"][BASE + "Report"], 78713)
        for damage in ("missing", "changed"):
            with self.subTest(damage=damage):
                if damage == "missing":
                    material.unlink()
                else:
                    material.write_bytes(b"78714")
                job = {"plan": plan, "execution": BASE + damage}
                reply = self.request("run", **job)
                if "error" not in reply:
                    self.assertEqual(reply["result"]["status"], "recheck_required", reply)
                material.write_bytes(b"78713")
                restored = self.result("run", **job)
                self.assertEqual(
                    (restored["status"], restored["data"][BASE + "Report"]), ("completed", 78713)
                )

    def test_tampered_revision_is_not_discovered_or_executed(self):
        draft = self.constant_component("meter", 11)
        preview = self.preview(document=draft)
        revision = self.accept(preview)["graph"]
        plan = self.plan_for(self.goal(), "meter")
        claim = b"Deliver the specified output for meter"
        for entry in preview["library_files"]:
            path = self.library / entry
            if entry != MANIFEST and claim in path.read_bytes():
                original = path.read_bytes()
                path.write_bytes(original.replace(claim, b"A different claim about the meter"))
                break
        else:
            self.fail("Published revision files did not contain the component's claim")
        response = self.request("discover", workspace=self.base / "new-reader")
        if "error" not in response:
            self.assertNotIn(revision, [c["graph"] for c in response["result"]["candidates"]])
        job = {"plan": plan, "execution": BASE + "tampered-graph"}
        response = self.request("run", **job)
        if "error" not in response:
            self.assertEqual(response["result"]["status"], "recheck_required", response)
        path.write_bytes(original)
        self.assertEqual(self.result("run", **job)["data"][BASE + "Report"], 11)

    def test_simultaneous_publications_from_separate_workspaces_both_survive(self):
        drafts = {}
        for name in ("alpha", "beta"):
            workspace = self.base / ("writer-" + name)
            doc = component(name, provides=":" + name + "-output")
            preview = self.preview(document=doc, workspace=workspace)
            drafts[name] = (preview, workspace)
        start = Barrier(2)

        def publish(name):
            preview, workspace = drafts[name]
            start.wait(timeout=15)
            return self.accept(preview, workspace=workspace)["graph"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            published = list(pool.map(publish, drafts))
        expected = {BASE + "alpha/v1", BASE + "beta/v1"}
        self.assertEqual(set(published), expected)
        entries = json.loads((self.library / MANIFEST).read_text())["revisions"]
        self.assertEqual(len(entries), 2)
        cards = self.result("discover", workspace=self.base / "observer")["candidates"]
        self.assertCountEqual([c["graph"] for c in cards], expected)

    def test_nonempty_unrelated_directory_is_preserved(self):
        unrelated = self.base / "existing-project"
        unrelated.mkdir()
        marker = unrelated / "notes.txt"
        marker.write_bytes(b"Keep my notes.\n")
        draft = component("probe")
        preview = self.preview(document=draft)
        for action, params in (
            ("discover", {}),
            ("admit", {"graph": preview["graph"], "preview": True}),
            (
                "admit",
                {
                    "graph": preview["graph"],
                    "review": preview["review"],
                    "decision": DECISION,
                },
            ),
        ):
            with self.subTest(action=action, preview=params.get("preview", False)):
                reply = self.request(action, library=unrelated, **params)
                self.assertEqual(list(unrelated.iterdir()), [marker])
                self.assertEqual(marker.read_bytes(), b"Keep my notes.\n")
                self.assertIn("error", reply)
