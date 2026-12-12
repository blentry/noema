from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema.api import dispatch
from noema.project import shared_workspace


class ProjectContextTests(unittest.TestCase):
    def test_concurrent_open_move_and_independent_task_notes(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            root = directory / "test rig"
            root.mkdir()

            def open_at(path):
                return dispatch(directory / "store", {"action": "open-project", "project_root": str(path)})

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
