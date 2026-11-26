"""Check planning and retrieval labels using the same public requests as the lab."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from workbench.catalog import port, publish_scenario
from workbench.environment import WORKBENCH_ROOT
from workbench.retrieval import probe
from workbench.runner import Client, read_scenario


class RetrievalProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_renamed_and_misleading_candidates_in_one_snapshot(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary)

            async def send(message):
                return dispatch(path / "library", message, path)

            client = Client(send, path)
            env = path / "environment.json"
            env.write_text(json.dumps({"test": "retrieval only"}))
            source = await client.request(
                "submit", {
                    "file": str(env),
                    "port": port("environment", "urn:noema:type:tool_versions", "out"),
                }
            )
            rows = read_scenario("water")
            root, goal = await publish_scenario(client, "water", rows, {}, source["blob_ref"])
            refs = [
                await client.upload(
                    WORKBENCH_ROOT / "scenarios" / "water" / filename,
                    port(name, rows["inputs"][name], "out"),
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
