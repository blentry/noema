"""Current component packages and explicitly opened reuse contracts."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from noema import components, knowledge_index, reuse
from noema.model import ContractError, FORMAT, canonical, digest


class ComponentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "run.py").write_text("def run(x): return x + 1\n")
        (self.source / "LICENSE").write_text("Example license\n")

    def definition(self, identity="example"):
        return {"format": FORMAT, "id": identity, "version": "1", "title": "Example",
                "scope": "An exact integer calculation", "promise": "Adds one",
                "inputs": {"x": {"concept": "Integer", "schema": {"type": "integer"},
                                   "semantics": {"unitCode": "1"}, "default": 2}},
                "outputs": {"y": {"binding": {"step": "calculate"}, "concept": "Integer",
                                    "schema": {"type": "integer"},
                                    "semantics": {"unitCode": "1"}}},
                "process": [{"id": "calculate", "op": "run", "effect": "pure",
                             "driver": {"kind": "python", "source": "run.py", "function": "run"},
                             "inputs": {"x": {"input": "x"}}}],
                "claims": [], "dependencies": {}, "cases": [],
                "delivery": {"python": {"entry": "run.py", "license": "LICENSE",
                                          "files": {"run.py": "run.py"}}}}

    def write(self, definition=None):
        path = self.source / "component.json"
        path.write_bytes(canonical(definition or self.definition()))
        return path

    def test_only_declared_assets_change_revision_and_freeze_matches_load(self):
        path = self.write()
        before = components.load(path)
        self.assertEqual(components.freeze(self.definition(), self.source), before)
        self.assertEqual(set(before.assets), {"run.py", "LICENSE"})
        (self.source / "notes.txt").write_text("unrelated")
        self.assertEqual(components.load(path).revision, before.revision)
        (self.source / "run.py").write_text("def run(x): return x + 5\n")
        self.assertNotEqual(components.load(path).revision, before.revision)

    def test_explicit_material_fingerprint_and_missing_file_are_checked(self):
        definition = self.definition()
        definition["materials"] = {"program": {"path": "run.py", "digest": "sha256:" + "0" * 64}}
        with self.assertRaisesRegex(ContractError, "fingerprint"):
            components.freeze(definition, self.source)
        definition["materials"] = {"reference": "absent.json"}
        with self.assertRaisesRegex(ContractError, "Missing"):
            components.freeze(definition, self.source)

    def test_domain_source_fields_are_values_and_checker_modules_are_assets(self):
        definition = self.definition()
        (self.source / "helper.py").write_text("constant = 1\n")
        definition["cases"] = [{"id": "case", "inputs": {"source": "controller"},
            "checker": {"source": "run.py", "modules": {"helper.py": "helper.py"},
                        "parameters": {"source": "observation"}},
            "reference": {"source": "domain-reference"}}]
        definition["process"][0]["inputs"]["x"] = {"literal": {"source": "raw-data"}}
        component = components.freeze(definition, self.source)
        self.assertEqual(set(component.assets), {"run.py", "helper.py", "LICENSE"})

    def test_package_local_mutual_and_self_references_share_pinned_definitions(self):
        one, two = self.definition("one"), self.definition("two")
        one["dependencies"] = {"peer": "#two", "again": "self"}
        two["dependencies"] = {"peer": {"local": "one"}}
        path = self.write({"format": FORMAT, "main": "two", "components": [one, two]})
        members = components.package(path)
        self.assertEqual(components.load(path).id, "two")
        self.assertEqual(components.resolve("#one", [], local=members), members["one"])
        self.assertEqual(components.freeze(members["one"].definition, self.source), members["one"])
        self.assertEqual(set(members["one"].definition["components"]), {"one", "two"})
        two["title"] = "Changed sibling"
        self.write({"format": FORMAT, "components": [one, two]})
        self.assertNotEqual(components.package(path)["one"].revision, members["one"].revision)

    def test_publish_clone_and_exact_resolution(self):
        path = self.write()
        component = components.load(path)
        library = self.root / "library"
        manifest = components.publish(path, library)
        self.assertEqual(len(manifest["entries"]), 1)
        self.assertEqual(components.publish(path, library), manifest)
        clone = self.root / "clone"
        shutil.copytree(library, clone)
        shutil.rmtree(self.source)
        loaded = components.resolve({"id": component.id, "revision": component.revision}, [clone])
        self.assertEqual(loaded.definition, component.definition)
        self.assertEqual(loaded.assets, component.assets)
        self.assertEqual(len(components.discover([clone], concept="Integer")["items"]), 1)
        self.assertEqual(components.discover([clone], query="missing")["items"], [])
        self.assertEqual(components.discover([clone], relation="missing")["items"], [])

    def test_resolve_never_selects_latest_from_multiple_revisions(self):
        path = self.write()
        library = self.root / "library"
        before = components.load(path)
        components.publish(path, library)
        (self.source / "run.py").write_text("def run(x): return x + 2\n")
        components.publish(path, library)
        with self.assertRaisesRegex(ContractError, "exactly one"):
            components.resolve(before.id, [library])
        self.assertEqual(components.resolve({"id": before.id, "revision": before.revision},
                                            [library]).revision, before.revision)

    def test_published_code_and_package_tampering_are_detected(self):
        library = self.root / "library"
        manifest = components.publish(self.write(), library)
        entry = manifest["entries"][0]
        document = library / entry["path"]
        (document.parent / "run.py").write_text("changed")
        with self.assertRaisesRegex(ContractError, "mismatch"):
            components.resolve({"id": entry["id"], "revision": entry["revision"]}, [library])
        (document.parent / "run.py").write_bytes((self.source / "run.py").read_bytes())
        document.write_bytes(document.read_bytes() + b"\n")
        with self.assertRaisesRegex(ContractError, "package fingerprint"):
            components.resolve({"id": entry["id"], "revision": entry["revision"]}, [library])

    def test_local_package_publishes_and_delivers_after_original_is_deleted(self):
        one, two = self.definition("one"), self.definition("two")
        one["dependencies"] = {"peer": "#two"}
        two["dependencies"] = {"peer": "#one"}
        path = self.write({"format": FORMAT, "components": [one, two]})
        library = self.root / "library"
        manifest = components.publish(path, library)
        self.assertEqual(len(manifest["entries"]), 2)
        shutil.rmtree(self.source)
        component = components.resolve("one", [library])
        result = components.delivery(component, self.root / "delivered", libraries=[library])
        self.assertEqual({group["id"] for group in result["groups"]}, {"one", "two"})
        self.assertEqual(len(result["components"]), 2)
        self.assertTrue(all((self.root / "delivered" / group["license"]).is_file()
                            for group in result["groups"]))

    def test_pinned_dependencies_and_their_licenses_are_delivered(self):
        library = self.root / "library"
        components.publish(self.write(self.definition("child")), library)
        child = components.load(self.source)
        parent = self.definition("parent")
        parent["dependencies"] = {"child": {"id": child.id, "revision": child.revision}}
        components.publish(self.write(parent), library)
        result = components.delivery(components.resolve("parent", [library]),
                                     self.root / "output", libraries=[library])
        self.assertEqual({group["id"] for group in result["groups"]}, {"parent", "child"})
        self.assertEqual(len(result["files"]), 2)

    def test_delivery_keeps_explicit_dependency_target_paths_and_rejects_collisions(self):
        library = self.root / "library"
        child_definition = self.definition("child")
        child_definition["delivery"]["python"] = {"entry": "child/run.py", "license": "child/LICENSE",
            "files": {"child/run.py": "run.py", "child/LICENSE": "LICENSE"}}
        child = components.freeze(child_definition, self.source)
        components.publish(child, library)
        parent_definition = self.definition("parent")
        parent_definition["dependencies"] = {"worker": {"id": child.id, "revision": child.revision}}
        parent_definition["delivery"]["python"]["dependencies"] = {"worker": "python"}
        result = components.delivery(components.freeze(parent_definition, self.source),
                                     self.root / "delivered", libraries=[library])
        self.assertEqual(set(result["files"]), {"run.py", "LICENSE", "child/run.py", "child/LICENSE"})
        self.assertEqual(result["groups"][1]["entry"], "child/run.py")
        (self.source / "other.py").write_text("different bytes")
        parent_definition["delivery"]["python"]["files"]["child/run.py"] = "other.py"
        with self.assertRaisesRegex(ContractError, "Conflicting delivery"):
            components.delivery(components.freeze(parent_definition, self.source),
                                self.root / "collision", libraries=[library])

    def test_missing_dependency_blocks_publication_without_manifest(self):
        definition = self.definition()
        definition["dependencies"] = {"absent": {"id": "absent", "revision": "sha256:missing"}}
        library = self.root / "library"
        with self.assertRaises(ContractError):
            components.publish(self.write(definition), library)
        self.assertFalse((library / "library.json").exists())

    def test_publishing_an_inline_component_preserves_its_identity(self):
        component = components.freeze(self.definition(), self.source)
        library = self.root / "library"
        components.publish(component, library)
        self.assertEqual(components.resolve(component.id, [library]).revision, component.revision)

    def test_delivery_dependency_alias_selects_the_named_group(self):
        library = self.root / "library"
        child_definition = self.definition("child")
        child_definition["delivery"]["extra"] = deepcopy(child_definition["delivery"]["python"])
        child = components.freeze(child_definition, self.source)
        components.publish(child, library)
        parent_definition = self.definition("parent")
        parent_definition["dependencies"] = {"worker": {"id": child.id, "revision": child.revision}}
        parent_definition["delivery"]["python"]["dependencies"] = {"worker": "python"}
        parent = components.freeze(parent_definition, self.source)
        result = components.delivery(parent, self.root / "delivery", libraries=[library])
        self.assertEqual([(group["id"], group["group"]) for group in result["groups"]],
                         [("parent", "python"), ("child", "python")])

    def test_publication_rejects_an_existing_corrupt_entry(self):
        component = components.freeze(self.definition(), self.source)
        library = self.root / "library"
        manifest = components.publish(component, library)
        target = library / manifest["entries"][0]["path"]
        target.write_text("corrupt")
        with self.assertRaisesRegex(ContractError, "fingerprint"):
            components.publish(component, library)
        self.assertEqual(target.read_text(), "corrupt")

    def test_delivery_paths_can_rename_fixed_assets(self):
        definition = self.definition()
        definition["delivery"] = {"python": {"entry": "application.py", "license": "NOTICE",
            "files": {"application.py": "run.py", "NOTICE": "LICENSE"}}}
        component = components.load(self.write(definition))
        result = components.delivery(component, self.root / "output")
        self.assertEqual(set(result["files"]), {"application.py", "NOTICE"})
        self.assertEqual(result["groups"][0]["entry"], "application.py")

    def test_bundle_roundtrip_preserves_components_and_run_bytes(self):
        component = components.load(self.write())
        run = {"id": "run-1", "outputs": {"y": 3}, "accepted": True}
        bundle = self.root / "bundle"
        manifest = components.export_bundle([component], bundle, runs=[run])
        imported = components.import_bundle(bundle, self.root / "imported")
        self.assertEqual([item["record"] for item in imported["run_records"]], [run])
        loaded = components.resolve({"id": component.id, "revision": component.revision},
                                    [self.root / "imported"])
        self.assertEqual(loaded.revision, component.revision)
        path = self.root / "imported" / manifest["runs"][0]
        self.assertEqual(path.read_bytes(), canonical(run))

    def test_bundle_rejects_tampering_and_unlisted_files_before_import(self):
        bundle = self.root / "bundle"
        components.export_bundle(components.load(self.write()), bundle)
        (bundle / "extra.txt").write_text("unlisted")
        with self.assertRaisesRegex(ContractError, "inventory"):
            components.import_bundle(bundle, self.root / "imported")
        self.assertFalse((self.root / "imported").exists())
        (bundle / "extra.txt").unlink()
        (bundle / "library.json").write_text("{}")
        with self.assertRaisesRegex(ContractError, "fingerprint"):
            components.import_bundle(bundle, self.root / "imported")

    def test_path_escape_and_invalid_formats_are_rejected(self):
        definition = self.definition()
        definition["materials"] = {"escape": "../other.py"}
        with self.assertRaisesRegex(ContractError, "relative package"):
            components.freeze(definition, self.source)
        path = self.write({"format": 2, "components": []})
        with self.assertRaisesRegex(ContractError, "format"):
            components.load(path)

    def test_extract_keeps_parameters_and_evidence_and_only_opens_explicit_choices(self):
        definition = self.definition()
        definition["process"][0]["parameters"] = {"factor": 3}
        definition["claims"] = [{"id": "checked", "checks": ["calculate"], "scope": "exact"}]
        result = reuse.extract(definition, open_inputs=["x"], open_methods=["calculate"])
        self.assertEqual(result["claims"], definition["claims"])
        self.assertNotIn("default", result["inputs"]["x"])
        self.assertEqual(result["process"][0]["parameters"], {"factor": 3})
        self.assertEqual(result["process"][0]["slot"]["contract"]["original"],
                         definition["process"][0])
        self.assertEqual(definition["inputs"]["x"]["default"], 2)
        self.assertEqual(reuse.extract(definition)["process"], definition["process"])
        with self.assertRaises(ContractError):
            reuse.extract(definition, open_methods=["missing"])

    def test_replacement_checks_exact_named_schema_semantics_and_effect(self):
        original = components.freeze(self.definition(), self.source)
        definition = self.definition("replacement")
        offered = components.freeze(definition, self.source)
        self.assertEqual(reuse.replacement(original, offered, {}), [])
        definition["inputs"]["x"]["schema"]["minimum"] = 0
        self.assertTrue(reuse.replacement(original, components.freeze(definition, self.source), {}))
        definition = self.definition("replacement")
        definition["process"][0]["effect"] = "external"
        self.assertTrue(any(issue["field"] == "effect" for issue in reuse.replacement(
            original, components.freeze(definition, self.source), {})))

    def test_replacement_maps_names_bijectively_and_preserves_formal_claims(self):
        definition = self.definition()
        definition["claims"] = [{"id": "first", "relation": "adds-one", "scope": "integer",
                                  "arguments": {"value": {"input": "x"}}, "checks": ["calculate"]}]
        original = components.freeze(definition, self.source)
        renamed = deepcopy(definition)
        renamed["id"] = "renamed"
        renamed["inputs"]["input"] = renamed["inputs"].pop("x")
        renamed["claims"][0]["id"] = "new"
        renamed["claims"][0]["arguments"]["value"]["input"] = "input"
        offered = components.freeze(renamed, self.source)
        self.assertEqual(reuse.replacement(original, offered, {"inputs": {"x": "input"}}), [])
        renamed["claims"][0]["scope"] = "other"
        self.assertTrue(any(issue["field"] == "claims" for issue in reuse.replacement(
            original, components.freeze(renamed, self.source), {"inputs": {"x": "input"}})))

    def test_inline_hash_uses_current_canonical_definition_and_content_hashes(self):
        definition = self.definition()
        component = components.freeze(definition, self.source)
        self.assertEqual(component.revision, digest({"definition": definition, "assets": component.assets}))
        self.assertEqual(json.loads(canonical(component.definition)), definition)


class KnowledgeIndexTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.index = knowledge_index.Index(self.root / "workspace")

    def record(self, number=1, project="source"):
        directory = self.root / project
        directory.mkdir(exist_ok=True)
        path = directory / f"run-{number}.json"
        path.write_bytes(canonical({"run": number, "outputs": {"bill": number * 3}}))
        return {"id": digest([str(directory), number]), "project": str(directory), "kind": "run",
                "path": str(path), "title": "Storage bill calculation", "concepts": ["Bill"],
                "relations": ["within-budget"], "revision": "sha256:component"}

    def test_disabled_project_does_not_create_index_or_read_source(self):
        record = self.record()
        self.assertFalse(self.index.store(record, enabled=False)["indexed"])
        self.assertEqual(self.index.search()["items"], [])
        self.assertFalse(self.index.path.exists())
        self.assertEqual(self.index.metrics["source_reads"], 0)

    def test_search_uses_metadata_and_detail_reads_only_selected_source(self):
        record = self.record()
        self.index.store(record, enabled=True)
        other = self.record(2, "other")
        self.index.store(other, enabled=True)
        self.index.metrics["source_reads"] = 0
        Path(other["path"]).unlink()
        matches = self.index.search(query="storage bill", concept="Bill", relation="within-budget")
        self.assertEqual(len(matches["items"]), 2)
        self.assertEqual(self.index.metrics["source_reads"], 0)
        self.assertEqual(self.index.detail(record["id"])["record"]["outputs"], {"bill": 3})
        self.assertEqual(self.index.metrics["source_reads"], 1)

    def test_disabling_project_removes_its_index_rows_without_erasing_raw_records(self):
        record, other = self.record(), self.record(2, "other")
        self.index.store(record, enabled=True)
        self.index.store(other, enabled=True)
        result = self.index.store({"project": record["project"]}, enabled=False)
        self.assertEqual(result["removed"], 1)
        self.assertEqual([item["id"] for item in self.index.search()["items"]], [other["id"]])
        self.assertTrue(Path(record["path"]).exists())
        self.index.path.unlink()
        self.assertEqual([item["id"] for item in self.index.search()["items"]], [other["id"]])

    def test_rebuild_is_derived_from_metadata_and_reads_no_materials(self):
        record = self.record()
        self.index.store(record, enabled=True)
        self.index.path.unlink()
        Path(record["path"]).unlink()
        rebuilt = knowledge_index.Index(self.root / "workspace")
        self.assertEqual(rebuilt.search(concept="Bill")["items"][0]["id"], record["id"])
        self.assertEqual(rebuilt.metrics["source_reads"], 0)

    def test_selected_source_tampering_is_reported(self):
        record = self.record()
        self.index.store(record, enabled=True)
        Path(record["path"]).write_text("{}")
        with self.assertRaisesRegex(ContractError, "source changed"):
            self.index.detail(record["id"])

    def test_store_updates_one_record_and_cannot_overwrite_another_projects_id(self):
        record = self.record()
        self.index.store(record, enabled=True)
        record["title"] = "Updated calculation"
        self.index.store(record, enabled=True)
        self.assertEqual(len(self.index.search()["items"]), 1)
        self.assertEqual(self.index.search(query="updated")["items"][0]["title"], record["title"])
        other = self.record(2, "other")
        other["id"] = record["id"]
        with self.assertRaisesRegex(ContractError, "another project"):
            self.index.store(other, enabled=True)

    def test_paging_and_literal_query_do_not_expose_values(self):
        for number in range(3):
            record = self.record(number)
            record["inputs"] = {"private": "data"}
            self.index.store(record, enabled=True)
        self.assertEqual(len(self.index.search(limit=1)["items"]), 1)
        self.assertNotIn("inputs", self.index.search(limit=1)["items"][0])
        self.assertEqual(self.index.search(query='" OR anything')["items"], [])
        with self.assertRaises(ContractError):
            self.index.search(limit=0)


if __name__ == "__main__":
    unittest.main()
