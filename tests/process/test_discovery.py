"""Literal multilingual discovery over bounded metadata pages."""

from copy import deepcopy
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from noema import components, knowledge_index
from noema.model import ContractError, FORMAT, canonical


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.library = self.root / "library"

    def definition(self, identity="urn:test:controller", **updates):
        return {"format": FORMAT, "id": identity, "version": "1", "title": "Motion control",
                "scope": "Finite position samples", "promise": "Score a selected controller",
                "metadata": {"aliases": ["运动控制", "commande du mouvement", "Straße"]},
                "inputs": {"request": {"concept": "urn:test:MotionRequest",
                                        "schema": {"type": "object"}}},
                "outputs": {"report": {"concept": "urn:test:MotionReport",
                                         "schema": {"type": "object"}}},
                "claims": [{"id": "valid", "relation": "urn:test:within-limits",
                            "scope": "urn:test:samples", "required": True, "checks": ["check"]}],
                "process": [], **updates}

    def publish(self, definition, library=None):
        component = components.freeze(definition, self.source)
        components.publish(component, library or self.library)
        return component

    def ids(self, **arguments):
        return [item["id"] for item in components.discover([self.library], **arguments)["items"]]

    def test_multilingual_aliases_casefold_width_and_separators(self):
        definition = self.definition(scope="Finite samples; regulación de posición")
        self.publish(definition)
        for query in ("MOTION CONTROL", "ＭＯＴＩＯＮ＿ＣＯＮＴＲＯＬ", "motion-control",
                      "motion_control", "motion\tcontrol", "运动控制", "commande du mouvement",
                      "STRASSE", "regulación posición", "samples finite"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query=query), [definition["id"]])
        for query in ("motionless", "运动", "Bewegungsregelung", "regulacion"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query=query), [])

    def test_phrases_rank_before_distributed_tokens_and_ties_use_identity(self):
        self.publish(self.definition("a", title="Motion measurements", scope="Control samples",
                                     promise="Evaluate", metadata={}))
        self.publish(self.definition("z", title="Bench", scope="Finite samples", promise="Evaluate",
                                     metadata={"aliases": ["motion-control"]}))
        self.publish(self.definition("b", title="Full motion control bench", metadata={}))
        self.assertEqual(self.ids(query="motion control"), ["b", "z", "a"])
        self.assertEqual(self.ids(query="control motion"), ["a", "b", "z"])

    def test_match_explains_normalized_text_fields_and_preserves_exact_filters(self):
        component = self.publish(self.definition())
        arguments = {"query": "运动控制", "concept": "urn:test:MotionReport",
                     "relation": "urn:test:within-limits"}
        item = components.discover([self.library], **arguments)["items"][0]
        self.assertEqual((item["id"], item["revision"]), (component.id, component.revision))
        self.assertEqual(item["match"], {
            "query": "运动控制", "fields": ["aliases", "concept", "relation"], "rank": 0,
            "concept": arguments["concept"], "relation": arguments["relation"]})
        match = components.discover([self.library], query="ＭＯＴＩＯＮ＿ＣＯＮＴＲＯＬ")["items"][0]["match"]
        self.assertEqual(match, {"query": "motion control", "fields": ["title"], "rank": 0})
        query = "controller motion 运动控制 finite score MotionRequest within"
        match = components.discover([self.library], query=query)["items"][0]["match"]
        self.assertEqual(match, {"query": query.casefold(), "rank": 1,
                                "fields": ["id", "title", "aliases", "scope", "promise",
                                           "concept", "relation"]})
        match = components.discover([self.library])["items"][0]["match"]
        self.assertEqual(match, {"query": None, "fields": [], "rank": 0})
        match = components.discover([self.library], concept=arguments["concept"])["items"][0]["match"]
        self.assertEqual(match, {"query": None, "fields": ["concept"], "rank": 0,
                                "concept": arguments["concept"]})

    def test_exact_concept_and_relation_filters_are_conjoined_with_text(self):
        definition = self.definition()
        self.publish(definition)
        arguments = {"query": "运动控制", "concept": "urn:test:MotionReport",
                     "relation": "urn:test:within-limits"}
        self.assertEqual(self.ids(**arguments), [definition["id"]])
        for update in ({"query": "missing"}, {"concept": "urn:test:motionreport"},
                       {"relation": "urn:test:within"}, {"concept": "urn:test:ParentReport"},
                       {"relation": "urn:test:WITHIN-LIMITS"}):
            with self.subTest(update=update):
                self.assertEqual(self.ids(**{**arguments, **update}), [])

    def test_only_approved_descriptor_fields_are_searchable(self):
        definition = self.definition(version="versionsecret", sources=["sourcesecret"])
        definition["inputs"]["request"]["schema"]["description"] = "schemasecret"
        definition["inputs"]["request"]["schema"]["type"] = "integer"
        definition["inputs"]["request"]["semantics"] = {"unitCode": "unitsecret"}
        definition["inputs"]["portsecret"] = {"concept": "urn:test:Extra"}
        definition["claims"][0].update(id="claimsecret", checks=["checksecret"],
                                        arguments={"literal": "argumentsecret"})
        definition["metadata"]["notes"] = "notessecret"
        definition["materials"] = {"file": "assetsecret.txt"}
        (self.source / "assetsecret.txt").write_text("contentsecret")
        self.publish(definition)
        for query in ("versionsecret", "sourcesecret", "schemasecret", "integer", "unitsecret",
                      "portsecret", "claimsecret", "checksecret", "argumentsecret", "notessecret",
                      "assetsecret", "contentsecret"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query=query), [])
        self.assertEqual(self.ids(query="MotionRequest"), [definition["id"]])
        self.assertEqual(self.ids(query="urn:test:MotionRequest"), [definition["id"]])
        self.assertEqual(self.ids(query="within limits"), [definition["id"]])

    def test_manifest_preserves_descriptors_but_discovery_returns_compact_ports_and_claims(self):
        definition = self.definition(title="Motion control / 运动控制", promise="Score / 核验")
        definition["inputs"]["request"]["schema"]["description"] = "A full contract"
        definition["claims"][0]["arguments"] = {"request": {"input": "request"}}
        component = self.publish(definition)
        entry = components._library(self.library)[1]["entries"][0]
        self.assertEqual(entry["metadata"], definition["metadata"])
        for key in ("title", "scope", "promise"):
            self.assertEqual(entry[key], definition[key])
        item = components.discover([self.library])["items"][0]
        self.assertEqual(set(item), {"id", "revision", "version", "title", "scope", "promise",
                                     "aliases", "inputs", "outputs", "claims", "match"})
        self.assertEqual(item["inputs"], {"request": {"concept": "urn:test:MotionRequest"}})
        self.assertEqual(item["outputs"], {"report": {"concept": "urn:test:MotionReport"}})
        self.assertNotIn("arguments", item["claims"][0])
        self.assertEqual(item["revision"], component.revision)

    def test_alias_metadata_is_validated_and_changes_the_component_revision(self):
        baseline = components.freeze(self.definition(metadata={}), self.source)
        aliased = components.freeze(self.definition(), self.source)
        self.assertNotEqual(baseline.revision, aliased.revision)
        for metadata in (None, [], {"aliases": "运动控制"}, {"aliases": [1]}, {"aliases": [""]},
                         {"aliases": ["  "]}, {"aliases": {"zh": "运动控制"}}):
            with self.subTest(metadata=metadata), self.assertRaises(ContractError):
                components.freeze(self.definition(metadata=metadata), self.source)
        self.assertEqual(components.freeze(self.definition(metadata={"aliases": []}),
                                           self.source).definition["metadata"]["aliases"], [])

    def test_pagination_is_complete_stable_and_deduplicates_shared_libraries(self):
        identities = [f"urn:test:item-{number:02d}" for number in range(25)]
        for identity in reversed(identities):
            self.publish(self.definition(identity))
        before = components.freeze(self.definition(identities[0]), self.source)
        after = self.publish(self.definition(identities[0], version="2"))
        clone = self.root / "clone"
        shutil.copytree(self.library, clone)
        expected = sorted([(identity, before.revision if identity == before.id else "")
                           for identity in identities] + [(after.id, after.revision)])
        actual, offset = [], 0
        while True:
            page = components.discover([clone, self.library], offset=offset, limit=7)
            self.assertEqual(page["total"], 26)
            self.assertEqual(page["offset"], offset)
            self.assertEqual(page["limit"], 7)
            self.assertLessEqual(len(page["items"]), 7)
            actual.extend((item["id"], item["revision"]) for item in page["items"])
            if page["next_offset"] is None:
                break
            offset = page["next_offset"]
        self.assertEqual(actual, sorted(actual))
        self.assertEqual([identity for identity, _ in actual], [identity for identity, _ in expected])
        self.assertEqual(len(set(actual)), 26)
        self.assertEqual(len(components.discover([self.library])["items"]), 20)
        self.assertEqual(components.discover([self.library], offset=100),
                         {"items": [], "offset": 100, "limit": 20, "total": 26,
                          "next_offset": None})

    def test_discovery_reads_only_manifests_and_describe_verifies_selected_assets(self):
        (self.source / "run.txt").write_text("fixed bytes")
        component = self.publish(self.definition(materials={"program": "run.txt"}))
        read = Path.read_bytes

        def manifest_only(path):
            self.assertEqual(path.name, "library.json")
            return read(path)

        with patch.object(Path, "read_bytes", manifest_only):
            page = components.discover([self.library], query="运动控制")
        self.assertEqual(len(page["items"]), 1)
        reference = {"id": component.id, "revision": component.revision}
        described = components.describe(reference, [self.library])
        self.assertEqual(described, {**component.definition, "revision": component.revision,
                                     "assets": component.assets})
        selected = components.resolve(reference, [self.library])
        (Path(selected.directory) / "run.txt").write_text("corrupted")
        self.assertEqual(components.discover([self.library])["total"], 1)
        with self.assertRaisesRegex(ContractError, "revision mismatch"):
            components.describe(reference, [self.library])

    def test_describe_requires_selection_of_one_revision_and_handles_direct_paths(self):
        first = self.publish(self.definition())
        path = self.source / "component.json"
        path.write_bytes(canonical(first.definition))
        self.assertEqual(components.describe(str(path))["revision"], first.revision)
        self.publish(self.definition(version="2"))
        with self.assertRaisesRegex(ContractError, "exactly one"):
            components.describe(first.id, [self.library])

    def test_large_schema_is_only_returned_for_the_selected_verified_component(self):
        definition = self.definition()
        definition["inputs"]["request"]["schema"]["description"] = "contract " * 10000
        selected = self.publish(definition)
        (self.source / "unselected.txt").write_text("fixed unselected asset")
        other = self.publish(self.definition("urn:test:other", materials={"file": "unselected.txt"}))
        other = components.resolve({"id": other.id, "revision": other.revision}, [self.library])
        (Path(other.directory) / "unselected.txt").write_text("corrupted")
        page = components.discover([self.library], concept="urn:test:MotionRequest")
        self.assertLess(len(canonical(page)), 5000)
        reference = {"id": selected.id, "revision": selected.revision}
        self.assertEqual(components.describe(reference, [self.library])["inputs"], definition["inputs"])
        with self.assertRaises(ContractError):
            components.describe({"id": other.id, "revision": other.revision}, [self.library])

    def test_invalid_queries_and_paging_are_rejected_even_for_empty_libraries(self):
        for arguments in ({"offset": -1}, {"offset": True}, {"offset": 1.5}, {"limit": 0},
                          {"limit": False}, {"limit": "2"}, {"limit": 101}, {"limit": 10**100},
                          {"query": "  "}, {"query": []},
                          {"concept": ""}, {"relation": False}):
            with self.subTest(arguments=arguments), self.assertRaises(ContractError):
                components.discover([], **arguments)
        self.assertEqual(components.discover([], limit=100),
                         {"items": [], "offset": 0, "limit": 100, "total": 0,
                          "next_offset": None})


class IndexDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.project = self.root / "project"
        self.project.mkdir()
        self.workspace = self.root / "workspace"
        self.index = knowledge_index.Index(self.workspace)

    def record(self, identity="run-1", **updates):
        path = self.project / f"{identity}.json"
        path.write_bytes(canonical({"run": identity, "outputs": {"private": "rawsecret"}}))
        return {"id": identity, "revision": "sha256:component", "project": str(self.project),
                "path": str(path), "title": "Motion control", "kind": "run",
                "aliases": ["运动控制", "commande du mouvement", "Straße"],
                "scope": "Finite samples", "promise": "Score a controller",
                "concepts": ["urn:test:MotionReport"], "relations": ["urn:test:within-limits"],
                **updates}

    def store(self, identity="run-1", **updates):
        record = self.record(identity, **updates)
        self.index.store(record, enabled=True)
        return record

    def ids(self, **arguments):
        return [item["id"] for item in self.index.search(**arguments)["items"]]

    def test_multilingual_literal_queries_match_component_rules(self):
        self.store()
        for query in ("运动控制", "ＭＯＴＩＯＮ＿ＣＯＮＴＲＯＬ", "motion-control", "motion_control",
                      "MOTION control", "commande du mouvement", "STRASSE", "samples finite"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query=query), ["run-1"])
        for query in ("运动", "motionless", "Bewegungsregelung", '" OR anything', "rawsecret"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query=query), [])

    def test_index_search_ranking_and_metadata_only_pagination_are_complete(self):
        for number in reversed(range(25)):
            self.store(f"run-{number:02d}")
        self.store("a", title="Motion readings", scope="Control samples", aliases=[])
        expected = [f"run-{number:02d}" for number in range(25)] + ["a"]
        actual, offset = [], 0
        while True:
            page = self.index.search(query="motion control", offset=offset, limit=6)
            self.assertEqual(page["total"], len(expected))
            self.assertEqual(page["offset"], offset)
            self.assertEqual(page["limit"], 6)
            actual.extend(item["id"] for item in page["items"])
            if page["next_offset"] is None:
                break
            offset = page["next_offset"]
        self.assertEqual(actual, expected)
        self.assertEqual(knowledge_index.search(self.workspace, query="motion-control", limit=6),
                         self.index.search(query="motion-control", limit=6))
        self.assertEqual(self.index.search(offset=100)["next_offset"], None)
        self.assertEqual(self.index.search(offset=100)["items"], [])

    def test_search_filters_are_exact_and_conjoined_without_type_inference(self):
        self.store()
        arguments = {"query": "运动控制", "concept": "urn:test:MotionReport",
                     "relation": "urn:test:within-limits"}
        self.assertEqual(self.ids(**arguments), ["run-1"])
        for update in ({"query": "missing"}, {"concept": "urn:test:ParentReport"},
                       {"concept": "urn:test:motionreport"}, {"relation": "urn:test:within"}):
            with self.subTest(update=update):
                self.assertEqual(self.ids(**{**arguments, **update}), [])

    def test_index_match_explains_fields_rank_and_exact_filters_without_source_reads(self):
        record = self.store()
        self.index.metrics["source_reads"] = 0
        Path(record["path"]).unlink()
        arguments = {"query": "运动控制", "concept": "urn:test:MotionReport",
                     "relation": "urn:test:within-limits"}
        item = self.index.search(**arguments)["items"][0]
        self.assertEqual((item["id"], item["revision"]), (record["id"], record["revision"]))
        self.assertEqual(item["match"], {
            "query": "运动控制", "fields": ["aliases", "concept", "relation"], "rank": 0,
            "concept": arguments["concept"], "relation": arguments["relation"]})
        match = self.index.search(query="ＭＯＴＩＯＮ＿ＣＯＮＴＲＯＬ")["items"][0]["match"]
        self.assertEqual(match, {"query": "motion control", "fields": ["title"], "rank": 0})
        query = "run motion 运动控制 finite score MotionReport within"
        match = self.index.search(query=query)["items"][0]["match"]
        self.assertEqual(match, {"query": query.casefold(), "rank": 1,
                                "fields": ["id", "title", "aliases", "scope", "promise",
                                           "concept", "relation"]})
        self.assertEqual(self.index.search()["items"][0]["match"],
                         {"query": None, "fields": [], "rank": 0})
        match = self.index.search(relation=arguments["relation"])["items"][0]["match"]
        self.assertEqual(match, {"query": None, "fields": ["relation"], "rank": 0,
                                "relation": arguments["relation"]})
        self.assertEqual(self.index.metrics["source_reads"], 0)

    def test_index_search_uses_no_raw_sources_or_unapproved_metadata(self):
        self.store(notes="notessecret", status="statussecret", schema={"title": "schemasecret"},
                   assets={"assetsecret.txt": "sha256:asset"},
                   inputs={"value": "inputsecret"}, process=[{"source": "codesecret.py"}])
        self.index.metrics = {"metadata_reads": 0, "source_reads": 0, "source_bytes": 0}
        shutil.rmtree(self.project)
        shutil.rmtree(self.index.sources)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("Raw read during search")):
            self.assertEqual(self.ids(query="运动控制"), ["run-1"])
            for query in ("notessecret", "statussecret", "schemasecret", "assetsecret",
                          "inputsecret", "codesecret", "rawsecret"):
                self.assertEqual(self.ids(query=query), [])
        self.assertEqual(self.index.metrics["source_reads"], 0)
        self.assertEqual(self.index.metrics["source_bytes"], 0)
        self.assertEqual(self.index.metrics["metadata_reads"], 1)

    def test_rebuild_uses_normalized_descriptors_and_updates_remove_old_terms(self):
        original = self.store(metadata={"aliases": ["位置制御"]})
        self.index.path.unlink()
        Path(original["path"]).unlink()
        self.assertEqual(self.ids(query="位置制御"), [original["id"]])
        self.assertEqual(self.index.metrics["source_reads"], 1)
        changed = self.record(title="Thermal samples", aliases=[], metadata={})
        self.index.store(changed, enabled=True)
        self.assertEqual(self.ids(query="motion control"), [])
        self.assertEqual(self.ids(query="位置制御"), [])
        self.assertEqual(self.ids(query="thermal samples"), [changed["id"]])

    def test_query_and_alias_validation_are_consistent(self):
        for arguments in ({"offset": -1}, {"offset": True}, {"offset": 1.5}, {"limit": 0},
                          {"limit": False}, {"limit": "2"}, {"limit": 101}, {"limit": 10**100},
                          {"query": "  "}, {"query": []},
                          {"concept": ""}, {"relation": False}):
            with self.subTest(arguments=arguments), self.assertRaises(ContractError):
                self.index.search(**arguments)
        self.assertEqual(self.index.search(limit=100),
                         {"items": [], "offset": 0, "limit": 100, "total": 0,
                          "next_offset": None})
        with self.assertRaises(ContractError):
            knowledge_index.search(self.workspace, limit=101)
        self.assertFalse(self.index.path.exists())
        for aliases in ("运动控制", [None], [""], ["  "]):
            with self.subTest(aliases=aliases), self.assertRaises(ContractError):
                self.store(aliases=aliases)

    def test_query_never_changes_records_or_implicitly_selects_a_source(self):
        record = self.store()
        source = Path(record["path"])
        raw = source.read_bytes()
        descriptor = next(self.index.sources.glob("*.json"))
        metadata = deepcopy(descriptor.read_bytes())
        selected = self.index.search(query="运动控制", limit=1)
        self.assertEqual(selected["total"], 1)
        self.assertEqual(source.read_bytes(), raw)
        self.assertEqual(descriptor.read_bytes(), metadata)
        self.assertEqual(self.index.metrics["source_reads"], 1)


if __name__ == "__main__":
    unittest.main()
