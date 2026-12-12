"""Engineering port compatibility through public planning and model interchange."""

import json
from hashlib import sha256
from uuid import UUID

from tests.support.vocabulary import BASE, ProtocolCase, component


class SemanticAdapterTests(ProtocolCase):
    def test_a_difference_cannot_feed_an_absolute_temperature_port(self):
        self.publish(
            component(
                "point",
                provides=":Temperature",
                properties="""
            :point n:outputPort [ a n:Port ; n:portName "temperature" ; n:concept :Temperature ;
                n:unitCode "K" ; n:role "point" ; n:subjectInstance :probeA ] .
        """,
            )
        )
        self.publish(
            component(
                "difference",
                provides=":Temperature",
                properties="""
            :difference n:outputPort [ a n:Port ; n:portName "temperature" ; n:concept :Temperature ;
                n:unitCode "K" ; n:role "difference" ; n:subjectInstance :probeA ] .
        """,
            )
        )
        self.publish(
            component(
                "readout",
                properties="""
            :readout n:requires :Temperature ; n:inputPort [ a n:Port ; n:portName "reading" ;
                n:concept :Temperature ; n:unitCode "K" ; n:role "point" ; n:subjectInstance :probeA ] .
        """,
            )
        )
        result = self.result("propose", goal=self.goal())
        chains = [[s["component"] for s in route["steps"]] for route in result["candidates"]]
        self.assertEqual(chains, [[BASE + "point", BASE + "readout"]], result["status"])

    def test_model_report_and_original_interchange_bytes_can_be_inspected(self):
        model = BASE + "model"
        identity = str(UUID(int=12))
        raw = json.dumps(
            [
                {
                    "@id": identity,
                    "@type": "PartDefinition",
                    "declaredName": "fixture",
                    "vendorField": 1,
                }
            ]
        ).encode()
        (self.base / "model.json").write_bytes(raw)
        result = self.result("import-model", file=str(self.base / "model.json"), model=model)
        self.assertEqual(result["report"]["element_count"], 1)
        self.assertIn("vendorField", json.dumps(result["report"]["unmapped_properties"]))
        blob = "urn:noema:blob:sha256:" + sha256(raw).hexdigest()
        self.assertTrue(
            self.ask(
                model,
                f"<{model}> prov:wasDerivedFrom <{blob}> ; n:mappingReport ?report . "
                f"<urn:uuid:{identity}> rdfs:label 'fixture' .",
            )
        )
        self.assertEqual(
            self.result("import-model", file=str(self.base / "model.json"), model=model)["digest"], result["digest"]
        )
