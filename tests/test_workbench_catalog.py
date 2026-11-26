"""The two actual publication flows reuse a single measurement component."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from kernal.store import digest
from workbench.catalog import publish_scenario
from workbench.runner import Client, read_scenario


class WorkbenchCatalogTests(unittest.TestCase):
    def test_publications_share_a_pinned_child(self):
        async def check(site):
            async def send(request):
                return dispatch(site / "workspace", request)

            client = Client(send, site)
            file = site / "environment.json"
            file.write_text('{"kind":"test"}')
            env = await client.request(
                "submit",
                {
                    "file": str(file),
                    "port": {"name": "env", "type": "urn:noema:type:tool_versions", "direction": "out"},
                },
            )
            registry, refs = {}, []
            for name in ("water", "scale"):
                root, goal = await publish_scenario(
                    client, name, read_scenario(name), registry, env["blob_ref"]
                )
                pins = root["realizations"][0]["children"]
                refs.append(next(p["digest"] for p in pins if p["call_id"] == "instrument"))
                found = await client.request(
                    "discover", {"output_type": goal["outputs"][0]["type"]}, mode="search"
                )
                self.assertIn(digest(root), [c["ref"] for c in found["cards"]])
            self.assertEqual(refs[0], refs[1])

        with TemporaryDirectory() as temp:
            asyncio.run(check(Path(temp)))
