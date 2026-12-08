"""Discovery evidence separates a label match from a compatible output concept."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal.api import dispatch
from workbench.retrieval import probe
from workbench.runner import Client, read_scenario


class RetrievalTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_label_different_concept_and_opaque_provider(self):
        with TemporaryDirectory() as tmp:
            site = Path(tmp)

            async def send(message):
                return dispatch(site / "workspace", message, site)

            client = Client(send, site)
            scenario = read_scenario("scale")
            base = "urn:retrieval:"
            for name, concept, label in [
                ("wrong", base + "length", "scale"),
                ("qx17", scenario["output"], "QX-17"),
            ]:
                await client.request(
                    "publish",
                    kind="knowledge",
                    document={
                        "@context": {"@vocab": "https://w3id.org/noema/"},
                        "@id": base + name + ":1",
                        "@graph": [
                            {
                                "@id": base + name,
                                "@type": "Component",
                                "version": "1",
                                "http://www.w3.org/2000/01/rdf-schema#label": label,
                                "scope": {"@id": base + "bench"},
                                "contract": {"@id": base + "contract"},
                                "provides": {"@id": concept},
                            }
                        ],
                    },
                )
            report = await probe(client, "scale")
            typed = {c["component"] for c in report["typed"]["candidates"]}
            text = {
                c["component"]
                for c in (await client.request("discover", query="scale"))["candidates"]
            }
            self.assertIn(scenario["root"], typed)
            self.assertIn(base + "qx17", typed)
            self.assertNotIn(base + "wrong", typed)
            self.assertIn(base + "wrong", text)
            self.assertIsInstance(report["text"]["candidates"], list)
