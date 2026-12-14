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

from noema import catalog, graph_workspace as ws
from noema.api import dispatch
from noema.file_library import locked_library
from noema.project import project_id, project_workspace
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
                :{name}-entry-1 a n:Data ; n:source <{ref}> ;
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
            :reader-entry-1 a n:Data ; n:source <{ref}> ;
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
        self.assertTrue(self.ask(dependency, f":reader-entry-1 n:source <{ref}> ."))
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

    def test_snapshot_is_validated_once_and_only_changes_are_projected(self):
        for name in ("left", "right"):
            self.accept(self.preview(document=self.constant_component(name, name)))
        reader = self.base / "other-workspace"
        self.result("discover", query="unrelated", workspace=reader)
        first = catalog.metrics()
        self.assertEqual(first["synced_graphs"], 2)
        self.assertEqual(first["material_reads"], 2)
        objects = project_workspace(reader, project_id(self.project)) / "objects"
        self.assertFalse(objects.exists() and any(objects.iterdir()))
        self.result("discover", query="unrelated", workspace=reader)
        hot = catalog.metrics()
        self.assertEqual(hot["synced_graphs"], 0)
        self.assertEqual(hot["source_bytes"], 0)
        self.assertEqual(hot["manifest_reads"], 0)

        self.accept(self.preview(document=self.constant_component("next", 9)))
        self.result("discover", query="unrelated", workspace=reader)
        delta = catalog.metrics()
        self.assertEqual(delta["synced_graphs"], 1)
        self.assertEqual(delta["graph_reads"], 1)
        self.assertEqual(delta["material_reads"], 1)

    def test_warm_discovery_checks_only_selected_source_and_full_audit_checks_all(self):
        for name in ("western", "eastern"):
            self.accept(self.preview(document=self.constant_component(name, name)))
        reader = self.base / "recipient"
        directory = project_workspace(reader, project_id(self.project))
        self.result("discover", workspace=reader, query="western")
        manifest = json.loads((self.library / MANIFEST).read_bytes())
        west = next(e for e in manifest["revisions"] if "western" in e["graph"])
        for file in (west["path"], west["materials"][0]["path"]):
            target = self.library / file
            original = target.read_bytes()
            target.write_bytes(b"x" * len(original))
            try:
                (card,) = self.result("discover", workspace=reader, query="eastern")["candidates"]
                self.assertEqual(card["component"], BASE + "eastern")
                self.assertEqual(catalog.metrics()["graph_reads"], 1)
                self.assertEqual(catalog.metrics()["material_reads"], 1)
                self.assertIn("error", self.request("discover", workspace=reader, query="western"))
                with ws.open_workspace(directory, lock_root=reader) as store, locked_library(
                    self.library, writing=False
                ) as library, self.assertRaisesRegex(ValueError, "checksum"):
                    library.synchronize(store, directory, audit=True)
                del store
            finally:
                target.write_bytes(original)
        self.assertEqual(len(self.result("discover", workspace=reader)["candidates"]), 2)

    def test_missing_search_cache_rebuilds_from_rdf_after_reopening(self):
        self.accept(self.preview(document=component("before")))
        reader = self.base / "reader"
        self.result("discover", workspace=reader, query="before")
        database = project_workspace(reader, project_id(self.project)) / "catalog.sqlite3"
        database.unlink()
        (card,) = self.result("discover", workspace=reader, query="before")["candidates"]
        self.assertEqual(card["component"], BASE + "before")
        self.assertEqual(catalog.metrics()["synced_graphs"], 0)
        self.assertGreater(catalog.metrics()["indexed_graphs"], 0)
        self.assertEqual(catalog.metrics()["graph_reads"], 1)
        self.assertTrue(database.exists())
        database.write_bytes(b"invalid index")
        with ws.open_workspace(database.parent, lock_root=reader) as store:
            catalog.refresh(store)
        del store
        self.assertEqual(self.result("discover", workspace=reader, query="before")["candidates"], [card])

    def test_direct_material_read_rechecks_origin_after_caching(self):
        self.accept(self.preview(document=self.constant_component("origin", 23)))
        reader = self.base / "reader"
        (entry,) = json.loads((self.library / MANIFEST).read_bytes())["revisions"]
        (blob,) = entry["materials"]
        material = self.library / blob["path"]
        args = {"ref": "urn:noema:blob:" + blob["digest"], "workspace": reader}
        self.result("blob", **args)
        material.write_bytes(b"24")
        self.assertIn("error", self.request("blob", **args))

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
