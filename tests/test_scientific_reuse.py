"""Public assessment pins its fixed case, independently of discoverable alternatives."""

import json

from pyoxigraph import RdfFormat

from tests.test_graph_assessment import CaseFixture, ex
from tests.vocabulary_fixtures import ProtocolCase


class ScientificReuseTests(ProtocolCase):
    def test_only_the_published_case_graph_can_supply_evidence(self):
        fixture = CaseFixture()
        fixture.setUp()
        fixture.turtle("""
            :component n:scope :scope ; n:contract :contract ; n:requires :number ; n:provides :number .
            :goal a n:Goal ; n:requires :number . :in a n:Port . :out a n:Port .
        """)
        for ref, raw in fixture.blobs.items():
            self.assertEqual(self.upload(ref[7:], raw), ref)
        published = self.publish(json.loads(fixture.db.dump(format=RdfFormat.JSON_LD)))["graph"]
        case = ex("case").value
        missing = self.request("assess", case=case, graphs=[])
        self.assertIn("error", missing)
        result = self.result("assess", case=case, graphs=[published])
        self.assertEqual(
            (result["status"], result["positive"], result["axis"]), ("passed", True, "verification")
        )
        self.assertTrue(
            self.ask(
                result["assessment_graph"],
                f"""
            <{result["judgment"]}> n:componentGraph <{published}> ; n:scope <{ex("scope").value}> ;
                n:claim <{ex("claim").value}> ; n:evidence ?event .
            ?assessment prov:used <{case}>, <{result["execution"]}> .
        """,
            )
        )
        self.assertEqual(self.result("assess", case=case, graphs=[published]), result)
        self.assertIn("error", self.request("assess", case="urn:test:unknown-case"))
