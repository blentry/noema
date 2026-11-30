"""Engineering definitions and pinned cases are available before running any tool."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from kernal.store import Store, digest
from workbench.runner import Client, discover_system, read_scenario


class WorkbenchCatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_category_revision_is_searchable_without_rebinding_existing_assemblies(self):
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"

            async def send(message):
                return dispatch(workspace, message)

            client = Client(send, Path(tmp))
            roots = []
            for name in ("water", "scale"):
                root, _, _ = await discover_system(client, read_scenario(name))
                roots.append(root)
            original = next(
                pin["digest"]
                for pin in roots[0]["realizations"][0]["children"]
                if pin["call_id"] == "instrument"
            )
            doc = (await client.request("discover", {"ref": original}, mode="describe"))[
                "component"
            ]
            draft = dict(
                doc,
                status="draft",
                version="1.1.0",
                categories=[*doc["categories"], "urn:noema:category:systems"],
            )
            approved = (await client.request("check", {"component": draft}, mode="validate"))[
                "component"
            ]
            revision = (
                await client.request("register", {"component": approved}, mode="component")
            )["component_ref"]
            page = await client.request(
                "discover",
                {
                    "query": doc["title"],
                    "category": "urn:noema:category:systems",
                    "output_type": doc["interface"]["outputs"][0]["type"],
                },
                mode="search",
            )
            self.assertIn(revision, [card["ref"] for card in page["cards"]])
            self.assertNotIn(original, [card["ref"] for card in page["cards"]])
            for root in roots:
                published = (
                    await client.request("discover", {"ref": digest(root)}, mode="describe")
                )["component"]
                instrument = next(
                    pin
                    for pin in published["realizations"][0]["children"]
                    if pin["call_id"] == "instrument"
                )
                self.assertEqual(instrument["digest"], original)

    async def test_discovered_systems_share_a_pinned_child_without_running_qualifications(self):
        with TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "workspace"

            async def send(request):
                return dispatch(workspace, request)

            client = Client(send, Path(tmp))
            refs = []
            for name, case_count in (("water", 7), ("scale", 9)):
                root, goal, package_ref = await discover_system(client, read_scenario(name))
                pins = root["realizations"][0]["children"]
                refs.append(next(p["digest"] for p in pins if p["call_id"] == "instrument"))
                store = Store(workspace)
                try:
                    package = store.get(package_ref)
                    self.assertEqual(len(package["cases"]), case_count)
                    for case in package["cases"]:
                        store.read(case["checker_ref"].removeprefix("urn:noema:check:"))
                        for ref in [case["oracle_ref"], *case["material_refs"]]:
                            store.read(store.get(ref)["blob_ref"])
                    self.assertEqual(
                        store.db.execute("SELECT COUNT(*) FROM qualification_runs").fetchone()[0], 0
                    )
                    self.assertEqual(goal["outputs"], root["interface"]["outputs"])
                finally:
                    store.close()
            self.assertEqual(refs[0], refs[1])
