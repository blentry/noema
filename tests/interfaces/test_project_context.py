from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema.api import dispatch
from noema.project import shared_workspace
from tests.support.vocabulary import BASE, DECISION, ProtocolCase, component, document


class ProjectIsolationTests(ProtocolCase):
    def test_registration_is_local_and_admission_keeps_the_revision(self):
        peer = self.base / "peer"
        peer.mkdir()
        published = self.result("publish", kind="knowledge", document=component("probe"))
        self.assertEqual(set(published), {"graph", "kind", "digest"})
        graph = published["graph"]
        before = set(self.graph(graph))
        self.assertEqual(self.result("discover", project_root=str(peer))["candidates"], [])
        self.assertEqual(self.result("discover")["candidates"][0]["sources"], ["project"])
        preview = self.result("admit", graph=graph, preview=True)
        self.assertEqual(preview["reuse_candidates"], [])
        self.assertFalse((self.workspace / "library/library.json").exists())
        receipt = self.result("admit", graph=graph, review=preview["review"], decision=DECISION)
        self.assertEqual(receipt["digest"], published["digest"])
        self.assertEqual(set(self.graph(graph)), before)
        (local,) = self.result("discover")["candidates"]
        (remote,) = self.result("discover", project_root=str(peer))["candidates"]
        self.assertEqual(local["sources"], ["project", "library"])
        self.assertEqual(remote["sources"], ["library"])

    def test_every_request_uses_the_project_uuid_even_without_open(self):
        first = self.base / "first"
        second = self.base / "second"
        first.mkdir()
        second.mkdir()
        goal = BASE + "job"
        draft = document(goal, ":job a n:Goal ; n:requires :Report .")
        self.result("publish", project_root=str(first), document=draft, kind="goal")
        path = first / "data.bin"
        path.write_bytes(b"private")
        ref = self.result("blob", project_root=str(first), file=str(path))["ref"]
        self.assertNotIn(goal, self.result("inspect", project_root=str(second))["graphs"])
        self.assertIn("error", self.request("inspect", project_root=str(second), graph=goal))
        self.assertIn("error", self.request("blob", project_root=str(second), ref=ref))
        moved = first.rename(self.base / "moved")
        self.assertIn(goal, self.result("inspect", project_root=str(moved))["graphs"])
        self.assertEqual(self.result("blob", project_root=str(moved), ref=ref)["ref"], ref)
        (moved / ".noema/project.json").write_text("{}")
        self.assertIn("error", self.request("inspect", project_root=str(moved)))

    def test_withdrawal_is_shared_but_a_private_revision_is_not(self):
        peer = self.base / "peer"
        peer.mkdir()
        revision = self.publish(component("probe"))["graph"]
        self.admit(revision)
        event = self.result(
            "disposition",
            graph=revision,
            state="withdrawn",
            request=BASE + "stop",
            reason="calibration error",
        )
        self.assertEqual(self.result("discover", project_root=str(peer))["candidates"], [])
        report = self.result("impact", project_root=str(peer), graph=revision)
        self.assertEqual(report["events"], [event])
        self.assertIn("error", self.request("admit", graph=revision, preview=True))
        resume = self.result(
            "disposition",
            project_root=str(peer),
            graph=revision,
            state="active",
            request=BASE + "resume",
            reason="checked",
        )
        self.assertEqual(self.result("impact", graph=revision)["events"], [event, resume])
        self.assertEqual(self.result("discover")["candidates"][0]["graph"], revision)
        hidden = self.publish(component("private"))["graph"]
        private = self.result(
            "disposition",
            graph=hidden,
            state="unavailable",
            request=BASE + "private",
            reason="testing",
        )
        self.assertNotIn(private["event"], self.result("inspect", project_root=str(peer))["graphs"])

    def test_library_removal_does_not_cancel_an_explicit_local_source(self):
        peer = self.base / "peer"
        peer.mkdir()
        graph = self.publish(component("probe"))["graph"]
        self.admit(graph)
        for root in (self.base, peer):
            self.assertEqual(
                self.result("discover", project_root=str(root))["candidates"][0]["graph"], graph
            )
        (self.workspace / "library/library.json").write_text('{"format":2,"revisions":[]}')
        self.assertEqual(self.result("discover", project_root=str(peer))["candidates"], [])
        self.assertTrue(self.result("impact", project_root=str(peer), graph=graph)["unavailable"])
        self.assertEqual(self.result("discover")["candidates"][0]["sources"], ["project"])
        self.assertFalse(self.result("impact", graph=graph)["unavailable"])

    def test_history_requires_an_explicit_bundle_and_keeps_distinct_executions(self):
        peer = self.base / "peer"
        peer.mkdir()
        ref = self.upload("reading.json", b"29")
        revision = self.publish(
            component(
                "probe",
                properties=":probe n:requiresCheck :verify .",
                states=f""":probe-entry-1 a n:Data ; n:source <urn:noema:blob:{ref}> ;
                n:mediaType "application/json" ; n:resultKey :Report ; n:next :verify .
                :verify a n:Check ; n:guardKey :Report ; n:equals 29 ; n:next :end .
                :end a n:Final .""",
            )
        )["graph"]
        report = BASE + "Report"
        reading = BASE + "reading"
        first, second = BASE + "run-one", BASE + "run-two"
        plan = self.result(
            "check-plan",
            goal=self.goal(),
            candidate=[
                {
                    "component": BASE + "probe",
                    "graph": revision,
                    "outputs": {report: reading},
                }
            ],
        )["plan_graph"]
        for run in (first, second):
            self.assertTrue(self.result("run", plan=plan, execution=run)["accepted"])
        self.result("run", plan=plan, execution=BASE + "pending", max_steps=1)
        history = self.result("discover", output=report)["history"]
        self.assertEqual(
            [(row["execution"], row["key"], row["concept"]) for row in history],
            [(first, reading, report), (second, reading, report)],
        )
        self.assertEqual(self.result("discover", output=BASE + "Other")["history"], [])
        self.assertEqual(
            self.result("discover", project_root=str(peer), output=report)["history"], []
        )

        def followup(name, key):
            draft = self.result(
                "draft-goal",
                goal=BASE + name,
                requires=[report],
                available=[{"concept": report, "execution": first, "key": key}],
            )
            return self.publish(draft["document"], "goal")["graph"]

        self.assertIn(
            "error", self.request("check-plan", goal=followup("wrong", report), candidate=[])
        )
        goal = followup("followup", reading)
        bundle = str(self.base / "history")
        self.result("export-bundle", roots=[goal], directory=bundle)
        self.result("import-bundle", project_root=str(peer), directory=bundle)
        imported = self.result("discover", project_root=str(peer), output=report)
        self.assertEqual(imported["history"], [history[0]])
        self.assertEqual(imported["candidates"][0]["sources"], ["project"])
        self.assertFalse((self.workspace / "library/library.json").exists())
        checked = self.result("check-plan", project_root=str(peer), goal=goal, candidate=[])
        self.assertEqual(checked["status"], "ready", checked)
        follow = self.result(
            "run",
            project_root=str(peer),
            plan=checked["plan_graph"],
            execution=BASE + "followup-run",
        )
        self.assertEqual(follow["data"][report], 29)
        self.result(
            "disposition",
            graph=revision,
            state="withdrawn",
            request=BASE + "withdraw",
            reason="unreliable source",
        )
        self.assertEqual(
            self.result("discover", project_root=str(peer), output=report)["history"], []
        )
        self.assertTrue(self.result("impact", project_root=str(peer), graph=goal)["unavailable"])
        self.assertTrue(
            self.result("impact", project_root=str(peer), graph=checked["plan_graph"])[
                "unavailable"
            ]
        )
        self.assertTrue(self.result("inspect", project_root=str(peer), graph=first)["document"])


class ProjectContextTests(unittest.TestCase):
    def test_concurrent_open_move_and_independent_task_notes(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            root = directory / "test rig"
            root.mkdir()

            def open_at(path):
                return dispatch(
                    directory / "store", {"action": "open-project", "project_root": str(path)}
                )

            with ThreadPoolExecutor(max_workers=8) as workers:
                results = list(workers.map(open_at, [root] * 16))
            self.assertTrue(all(reply == results[0] for reply in results))
            project = results[0]["result"]
            self.assertEqual(project["tasks"], [])
            notes = Path(project["tasks_dir"])
            (notes / "vibration.md").write_text("Baseline 4 mm. Acceptance threshold pending.")
            root = root.rename(directory / "renamed")
            moved = open_at(root)["result"]
            self.assertEqual(moved["project_id"], project["project_id"])
            (Path(moved["tasks_dir"]) / "power.md").write_text("Collect current measurements.")
            self.assertEqual(open_at(root)["result"]["tasks"], ["power.md", "vibration.md"])
            self.assertIn("pending", (root / ".noema/tasks/vibration.md").read_text())
            marker = root / ".noema/project.json"
            marker.write_text("{}")
            self.assertIn("error", open_at(root))
            self.assertEqual(marker.read_text(), "{}")

    def test_default_store_is_independent_of_project_and_process_cwd(self):
        with patch.dict("os.environ", {"XDG_DATA_HOME": "/tmp/noema-user-data"}):
            self.assertEqual(shared_workspace(), Path("/tmp/noema-user-data/noema/workspace"))
        with patch.dict("os.environ", {"XDG_DATA_HOME": ""}):
            self.assertEqual(shared_workspace(), Path.home() / ".local/share/noema/workspace")
