"""Check planning and retrieval labels using the same public requests as the lab."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from workbench.environment import WORKBENCH_ROOT
from workbench.retrieval import probe
from workbench.runner import Client, discover_system, read_scenario


class RetrievalProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_renamed_and_misleading_candidates_in_one_snapshot(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary)

            async def send(message):
                return dispatch(path / "library", message, path)

            client = Client(send, path)
            rows = read_scenario("water")
            root, goal, _ = await discover_system(client, rows)
            inputs = {p["name"]: dict(p, direction="out") for p in root["interface"]["inputs"]}
            refs = [
                await client.upload(
                    WORKBENCH_ROOT / "scenarios" / "water" / filename,
                    inputs[name],
                )
                for name, filename in rows["materials"].items()
            ]
            result = await probe(client, "water", root, goal, refs)
            self.assertTrue(result["passed"])
            self.assertEqual(result["real_ai_evaluation"], "unrun")
            self.assertEqual(
                result["plans"]["automatic"]["selected_ref"], result["component_refs"]["original"]
            )
            self.assertEqual(result["plans"]["wrong_unit"]["gap_kinds"], ["interface_mismatch"])
            self.assertEqual(result["missing_control"]["scope"]["search_state"], "complete")
            for label in ("renamed", "wrong_subject", "wrong_unit"):
                details = await client.request(
                    "discover", {"ref": result["component_refs"][label]}, mode="describe"
                )
                self.assertEqual(details["lifecycle"], "withdrawn")
