"""Acceptance tests for two authors reviewing the same local library."""

import json
import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import sys

from noema.graph_workspace import REGISTRY
from tests.support.vocabulary import BASE, ProtocolCase, component, document


FIRST_DECISION = {
    "author": BASE + "author-one",
    "choice": "create",
    "reason": "Record the bench calibration procedure.",
    "boundary": "One bench probe at room temperature.",
    "evidence_limits": "The procedure has no independent measurement evidence.",
}
SECOND_DECISION = {
    "author": BASE + "author-two",
    "choice": "create",
    "reason": "Record a procedure for a different probe mounting.",
    "boundary": "One probe mounted in a clamp.",
    "evidence_limits": "The fixture does not establish accuracy on other mounts.",
}


def draft(name, claim, label, *, label_property="prefLabel", subject="probe calibration", extra=""):
    return {
        "kind": "knowledge",
        "document": document(
            BASE + name + "/v1",
            f'''
            :{name} a n:Component ; n:version "1" ; n:scope :bench ; n:claim :{claim} ;
                skos:{label_property} "{label}" .
            :{claim} a n:Claim ; n:scope :bench ;
                n:statement "Specify the procedure for {subject}" ;
                n:verificationMethod "Compare against a traceable reference" .
            '''
            + extra,
        ),
    }


class AuthorReviewTests(ProtocolCase):
    def mcp_admit(self, *, error=False, **parameters):
        async def admit():
            server = StdioServerParameters(
                command=sys.executable,
                args=["-m", "noema.mcp_server", "--workspace", str(self.workspace)],
            )
            async with stdio_client(server) as streams, ClientSession(*streams) as session:
                await session.initialize()
                response = await session.call_tool(
                    "admit", {"project_root": str(self.base), **parameters}
                )
                self.assertEqual(response.isError, error, response.content)
                return response.structuredContent

        reply = asyncio.run(asyncio.wait_for(admit(), timeout=60))
        self.assertEqual(reply["action"], "admit", reply)
        if error:
            self.assertEqual(reply["error"]["code"], "invalid_request", reply)
            return reply["error"]
        return reply["result"]

    def assert_decision(self, publication, component, review, decision, *, compared=()):
        graph = publication["graph"]
        manifest = json.loads((self.workspace / "library/library.json").read_bytes())
        self.assertEqual(manifest["format"], 2)
        entry = next(e for e in manifest["revisions"] if e["graph"] == graph)
        self.assertEqual(entry["digest"], publication["digest"])
        record = entry["admission"]
        self.assertEqual(record, publication["admission"])
        self.assertEqual(record["review"], review)
        self.assertEqual(record["decision"], decision)
        self.assertEqual(record["reuse_candidates"], publication["reuse_candidates"])
        self.assertEqual({row["graph"] for row in record["reuse_candidates"]}, set(compared))
        self.assertFalse(
            self.ask(graph, f":{component} n:authorDecision|n:provides|n:entry ?value .")
        )

    def assert_stale_review(self, first, second, *, matched_facet=None, matched_label=None):
        self.assertEqual(self.result("discover")["candidates"], [])
        peer = self.base / "peer"
        peer.mkdir()
        first = {
            "graph": self.result("publish", project_root=str(peer), **first)["graph"],
            "project_root": str(peer),
        }
        second = {"graph": self.result("publish", **second)["graph"]}
        initial_graphs = self.result("inspect")["graphs"]
        first_read = self.result("admit", **first, preview=True)
        second_read = self.mcp_admit(**second, preview=True)
        for preview in (first_read, second_read):
            self.assertTrue(preview["preview"])
            self.assertTrue(preview["review"])
            self.assertEqual(preview["reuse_candidates"], [])
        self.assertEqual(self.result("inspect")["graphs"], initial_graphs)

        first_request = {**first, "review": first_read["review"], "decision": FIRST_DECISION}
        first_release = self.result("admit", **first_request)
        after_first = self.result("inspect")["graphs"]
        registry_after_first = set(self.graph(REGISTRY.value))

        second_request = {**second, "review": second_read["review"], "decision": SECOND_DECISION}
        changed = self.mcp_admit(**second_request)
        self.assertEqual(changed["status"], "review_changed", changed)
        self.assertNotEqual(changed["review"], second_read["review"])
        (candidate,) = changed["reuse_candidates"]
        self.assertEqual(candidate["component"], BASE + "first")
        self.assertEqual(candidate["graph"], first_release["graph"])
        self.assertEqual(candidate["provides"], [])
        if matched_facet:
            self.assertIn(matched_facet, candidate["matched_facets"])
        if matched_label:
            self.assertIn(matched_label, candidate["matched_labels"])
        self.assertEqual(self.result("inspect")["graphs"], after_first)
        self.assertEqual(set(self.graph(REGISTRY.value)), registry_after_first)

        revised_decision = {
            **SECOND_DECISION,
            "reason": "The existing procedure covers the bench fixture. This one covers a clamp.",
        }
        second_request.update(review=changed["review"], decision=revised_decision)
        second_release = self.mcp_admit(**second_request)
        self.assert_decision(first_release, "first", first_read["review"], FIRST_DECISION)
        self.assert_decision(
            second_release,
            "second",
            changed["review"],
            revised_decision,
            compared=(first_release["graph"],),
        )

        self.result("inspect")
        inspected = (REGISTRY.value, first_release["graph"], second_release["graph"])
        before_retry = {graph: set(self.graph(graph)) for graph in inspected}
        graph_names = self.result("inspect")["graphs"]
        for release, retry in (
            (first_release, self.result("admit", **first_request)),
            (second_release, self.mcp_admit(**second_request)),
        ):
            self.assertEqual(retry, release)
        self.assertEqual(self.mcp_admit(**second, preview=True), {**changed, "status": "preview"})
        self.assertEqual(self.result("inspect")["graphs"], graph_names)
        self.assertEqual({graph: set(self.graph(graph)) for graph in inspected}, before_retry)

    def test_new_declarative_candidate_with_same_claim_iri_changes_review(self):
        self.assert_stale_review(
            draft("first", "shared-claim", "Bench probe calibration"),
            draft("second", "shared-claim", "Clamped probe procedure"),
            matched_facet="claim",
        )

    def test_new_declarative_candidate_with_matching_skos_name_changes_review(self):
        self.assert_stale_review(
            draft("first", "first-claim", "Probe calibration"),
            draft(
                "second",
                "second-claim",
                "probe calibration",
                label_property="altLabel",
                subject="mount calibration",
            ),
            matched_label="Probe calibration",
        )

    def test_same_claim_text_under_distinct_iris_is_discoverable_and_changes_review(self):
        self.assert_stale_review(
            draft("first", "first-claim", "Bench probe calibration"),
            draft("second", "second-claim", "Clamped probe procedure"),
            matched_facet="claim_statement",
            matched_label="Specify the procedure for probe calibration",
        )
        cards = self.result("discover", query="procedure for probe calibration")["candidates"]
        self.assertEqual(
            {tuple(card["claim"]) for card in cards},
            {(BASE + "first-claim",), (BASE + "second-claim",)},
        )
        for card in cards:
            self.assertEqual(card["provides"], [])
            self.assertEqual(card["witnesses"], [])

    def test_input_port_only_suggests_existing_revision_with_directional_witness(self):
        hierarchy = BASE + "capture-types"
        self.publish(
            document(
                hierarchy,
                """
            :terms a owl:Ontology . :ClampedCapture rdfs:subClassOf :Capture .
        """,
            ),
            "ontology",
        )
        broad = draft(
            "broad",
            "first-claim",
            "Regular fixture",
            extra="""
            :broad n:inputPort [ a n:Port ; n:portName "calibration sample" ; n:concept :Capture ] .
        """,
        )
        narrow = draft(
            "narrow",
            "second-claim",
            "Clamp fixture",
            subject="mount calibration",
            extra="""
            :narrow n:inputPort [ a n:Port ; n:portName "clamp sample" ; n:concept :ClampedCapture ] .
        """,
        )
        broad_release = self.publish(broad["document"])
        (by_name,) = self.result("discover", query="calibration sample")["candidates"]
        self.assertEqual(by_name["graph"], broad_release["graph"])
        (by_concept,) = self.result("discover", query=BASE + "Capture")["candidates"]
        self.assertEqual(by_concept["graph"], broad_release["graph"])

        narrow = {"graph": self.result("publish", **narrow)["graph"]}
        preview = self.mcp_admit(**narrow, preview=True)
        (candidate,) = preview["reuse_candidates"]
        self.assertEqual(candidate["graph"], broad_release["graph"])
        self.assertIn("inputPort", candidate["matched_facets"])
        (comparison,) = candidate["interface_comparisons"]
        (input_port,) = comparison["inputs"]
        witness = input_port["concept"]["witness"]
        self.assertEqual(input_port["status"], "coverage")
        self.assertEqual(
            (witness["actual"], witness["required"]), (BASE + "ClampedCapture", BASE + "Capture")
        )
        self.assertEqual(witness["path"][0][-1], hierarchy)

        narrow_release = self.mcp_admit(
            **narrow, review=preview["review"], decision=SECOND_DECISION
        )
        wider_proposal = draft(
            "wider",
            "third-claim",
            "Other fixture",
            subject="fixture intake",
            extra="""
            :wider n:inputPort [ a n:Port ; n:portName "any capture" ; n:concept :Capture ] .
        """,
        )
        graph = self.result("publish", **wider_proposal)["graph"]
        candidates = self.mcp_admit(graph=graph, preview=True)["reuse_candidates"]
        reverse = next(row for row in candidates if row["graph"] == narrow_release["graph"])
        (comparison,) = reverse["interface_comparisons"]
        (input_port,) = comparison["inputs"]
        self.assertEqual(input_port["status"], "difference")

    def test_unrelated_publication_preserves_review(self):
        first = draft(
            "first", "first-claim", "Electrical shielding", subject="electrical shielding"
        )
        second = draft("second", "second-claim", "Probe calibration")
        first = {"graph": self.result("publish", **first)["graph"]}
        first_read = self.result("admit", **first, preview=True)
        second = {"graph": self.result("publish", **second)["graph"]}
        second_read = self.mcp_admit(**second, preview=True)
        self.assertEqual(first_read["reuse_candidates"], [])
        self.assertEqual(second_read["reuse_candidates"], [])

        self.result("admit", **first, review=first_read["review"], decision=FIRST_DECISION)
        published = self.mcp_admit(**second, review=second_read["review"], decision=SECOND_DECISION)
        self.assertEqual(published["review"], second_read["review"])
        self.assertEqual(published["reuse_candidates"], [])
        self.assert_decision(published, "second", second_read["review"], SECOND_DECISION)

    def test_replay_requires_original_review_and_decision_even_for_exported_rdf(self):
        first = draft("first", "first-claim", "Probe calibration")
        graph = self.result("publish", **first)["graph"]
        preview = self.mcp_admit(graph=graph, preview=True)
        review = preview["review"]
        credentials = {"review": review, "decision": FIRST_DECISION}
        published = self.result("admit", graph=graph, **credentials)
        self.result("inspect")
        exported = self.result("inspect", graph=graph)["document"]
        state = {iri: set(self.graph(iri)) for iri in (graph, REGISTRY.value)}

        for document_kind, payload in (
            ("draft", first),
            ("published RDF", {**first, "document": exported}),
        ):
            self.assertEqual(self.result("publish", **payload)["digest"], published["digest"])
            rejected = {
                "missing review": {"decision": FIRST_DECISION},
                "wrong review": {**credentials, "review": "sha256:" + "0" * 64},
                "missing decision": {"review": review},
                "changed decision": {
                    **credentials,
                    "decision": {**FIRST_DECISION, "reason": "New reason"},
                },
            }
            for case, invalid in rejected.items():
                with self.subTest(document=document_kind, case=case):
                    reply = self.request("admit", graph=graph, **invalid)
                    self.assertEqual(reply.get("error", {}).get("code"), "invalid_request", reply)
            self.assertEqual(self.mcp_admit(graph=graph, **credentials), published)
        self.assertEqual({iri: set(self.graph(iri)) for iri in state}, state)

    def test_preview_is_stable_across_mcp_processes_with_anonymous_ports_and_fields(self):
        self.publish(
            component(
                "old",
                provides=":Report, :Audit",
                properties="""
            :old n:outputPort
                [ a n:Port ; n:portName "reading" ; n:concept :Report ],
                [ a n:Port ; n:portName "log" ; n:concept :Audit ] .
        """,
            )
        )
        proposal = {
            "kind": "knowledge",
            "document": component(
                "new",
                provides=":Report, :Audit",
                properties="""
                :new n:outputPort
                    [ a n:Port ; n:portName "log" ; n:concept :Audit ],
                    [ a n:Port ; n:portName "reading" ; n:concept :Report ;
                      n:field [ n:pointer "/a" ; n:valueType "number" ],
                              [ n:pointer "/b" ; n:valueType "number" ] ] .
            """,
            ),
        }
        proposal = {"graph": self.result("publish", **proposal)["graph"]}
        first = self.result("admit", **proposal, preview=True)
        for _ in range(3):
            self.assertEqual(self.mcp_admit(**proposal, preview=True), first)
        (candidate,) = first["reuse_candidates"]
        (comparison,) = candidate["interface_comparisons"]
        self.assertEqual(comparison["status"], "difference")
        fields = [row["facets"].get("reason") for row in comparison["outputs"] if "facets" in row]
        self.assertIn("missing field /a", fields)
        published = self.mcp_admit(**proposal, review=first["review"], decision=SECOND_DECISION)
        self.assertEqual(published["review"], first["review"])
        self.assertEqual(published["reuse_candidates"], first["reuse_candidates"])
        self.assertEqual(self.mcp_admit(**proposal, preview=True), first)

    def test_incomplete_or_invalid_review_leaves_library_empty(self):
        first = draft("first", "first-claim", "Probe calibration")
        first = {"graph": self.result("publish", **first)["graph"]}
        before = self.result("inspect")["graphs"]
        preview = self.result("admit", **first, preview=True)
        review = preview["review"]
        self.assertTrue(review)
        self.assertEqual(self.result("inspect")["graphs"], before)

        missing_review = self.request("admit", **first, decision=FIRST_DECISION)
        self.assertEqual(missing_review["error"]["code"], "invalid_request", missing_review)
        self.mcp_admit(**first, review=review, error=True)
        for field in FIRST_DECISION:
            with self.subTest(missing_field=field):
                incomplete = {key: value for key, value in FIRST_DECISION.items() if key != field}
                reply = self.request("admit", **first, review=review, decision=incomplete)
                self.assertEqual(reply["error"]["code"], "invalid_request", reply)
        for invalid in ({"author": "relative-author"}, {"choice": "unknown"}):
            with self.subTest(invalid=invalid):
                reply = self.request(
                    "admit",
                    **first,
                    review=review,
                    decision={**FIRST_DECISION, **invalid},
                )
                self.assertEqual(reply["error"]["code"], "invalid_request", reply)
        self.assertEqual(self.result("inspect")["graphs"], before)
        self.assertFalse((self.workspace / "library/library.json").exists())
        self.assertEqual(self.result("discover")["candidates"][0]["sources"], ["project"])
