"""Joint execution must retain the individual checks on their actual subjects."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import compiler, components, coverage
from noema.model import Component, ContractError, FORMAT, Program, digest


NUMBER = {"concept": "Number", "schema": {"type": "number"}, "semantics": {"unitCode": "1"}}


def component(identity, definition, assets=None):
    return Component(identity, digest(definition), definition, ".", assets or {})


def member(identity):
    return component(identity, {
        "inputs": {"x": deepcopy(NUMBER)},
        "outputs": {"y": {**deepcopy(NUMBER), "binding": {"step": "solve"}}},
        "process": [
            {"id": "solve", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "run.py", "function": "run"}, "inputs": {"x": {"input": "x"}}},
            {"id": "check", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "check.py", "function": "check"},
             "inputs": {"request": {"input": "x"}, "result": {"step": "solve"}}},
        ],
        "claims": [{"id": "valid", "relation": identity + "/valid", "scope": "numbers",
                    "arguments": {"x": {"input": "x"}, "y": {"step": "solve"}},
                    "checks": ["check"]}],
    }, {"run.py": "sha256:solve", "check.py": "sha256:check"})


def fixture():
    members = [member("left"), member("right")]
    definition = {
        "inputs": {"x": deepcopy(NUMBER)},
        "outputs": {name: {**deepcopy(NUMBER), "binding": {"step": "joint", "pointer": "/" + name}}
                    for name in ("left", "right")},
        "process": [{"id": "joint", "op": "run", "effect": "pure", "driver": {
            "kind": "python", "source": "joint.py", "function": "run"}, "inputs": {"x": {"input": "x"}}}],
        "claims": [],
    }
    entries = []
    for original in members:
        name = original.id
        definition["process"].append({
            "id": name + "-check", "op": "run", "effect": "pure", "driver": {
                "kind": "python", "source": "check.py", "function": "check"},
            "inputs": {"request": {"input": "x"}, "result": {"step": "joint", "pointer": "/" + name}},
        })
        definition["claims"].append({"id": name + "-valid", "relation": name + "/valid", "scope": "numbers",
            "arguments": {"x": {"input": "x"}, "y": {"step": "joint", "pointer": "/" + name}},
            "checks": [name + "-check"]})
        entries.append({"component": original.id, "revision": original.revision,
                        "inputs": {"x": {"input": "x"}},
                        "outputs": {"y": {"step": "joint", "pointer": "/" + name}},
                        "checks": [name + "-check"], "claims": [name + "-valid"]})
    return members, component("combined", definition, {"check.py": "sha256:check"}), entries


def observations(prepared, values):
    result = []
    for entry in prepared:
        for responsibility in entry["responsibilities"]:
            inputs = responsibility["inputs"]
            result.append({"step": responsibility["step"], "event": "event-" + responsibility["step"],
                           "invocation": values["invocation"], "result": True,
                           "values": coverage._value(inputs, values),
                           "bindings": coverage.bound_sources(inputs, values),
                           "program": responsibility["program"]})
    return result


class StaticCoverageTests(unittest.TestCase):
    def test_pinned_interfaces_checks_and_claims_are_preserved(self):
        members, implementation, mapping = fixture()
        before = deepcopy(mapping)
        self.assertEqual(coverage.check(members, implementation, mapping), [])
        prepared = coverage.prepare(members, implementation, mapping)
        self.assertEqual(mapping, before)
        self.assertEqual(len(prepared), 2)
        self.assertEqual(prepared[0]["responsibilities"][0]["original_step"], "check")

    def test_missing_duplicate_or_wrong_revision_cannot_cover_a_member(self):
        members, implementation, mapping = fixture()
        for entries in (mapping[:1], [mapping[0], mapping[0]],
                        [{**mapping[0], "revision": "sha256:wrong"}, mapping[1]]):
            with self.subTest(entries=entries):
                self.assertTrue(coverage.check(members, implementation, entries))
                with self.assertRaises(ContractError):
                    coverage.prepare(members, implementation, entries)

    def test_schema_semantics_relations_and_effects_are_not_dropped(self):
        members, implementation, mapping = fixture()
        for change in (lambda d: d["inputs"]["x"]["schema"].update(minimum=0),
                       lambda d: d["outputs"]["left"]["semantics"].update(unitCode="m"),
                       lambda d: d["outputs"]["left"]["semantics"].update(protocol="alternate"),
                       lambda d: d["process"][0].update(effect="external")):
            definition = deepcopy(implementation.definition)
            change(definition)
            self.assertTrue(coverage.check(members, component("other", definition,
                                                             implementation.assets), mapping))

    def test_whole_call_check_cannot_replace_the_original_member_checks(self):
        members, implementation, mapping = fixture()
        definition = deepcopy(implementation.definition)
        definition["process"][1]["driver"]["function"] = "whole_check"
        self.assertIn("checks", {i["field"] for i in coverage.check(
            members, component("combined", definition, implementation.assets), mapping)})
        mapping[0]["checks"] = []
        self.assertTrue(coverage.check(members, implementation, mapping))

    def test_swapped_bindings_rejected_even_with_identical_output_schemas(self):
        members, implementation, mapping = fixture()
        mapping[0]["outputs"]["y"]["pointer"] = "/right"
        self.assertIn("checks", {i["field"] for i in coverage.check(members, implementation, mapping)})

    def test_changed_materials_or_required_claims_are_rejected(self):
        members, implementation, mapping = fixture()
        changed_assets = {**implementation.assets, "check.py": "sha256:different"}
        self.assertTrue(coverage.check(members, component("combined", implementation.definition,
                                                         changed_assets), mapping))
        for field, value in (("scope", "other"), ("expected", "fail"), ("required", False),
                             ("premises", [{"claim": "missing", "expect": "pass"}])):
            definition = deepcopy(implementation.definition)
            definition["claims"][0][field] = value
            self.assertTrue(coverage.check(members, component("combined", definition,
                                                             implementation.assets), mapping))

    def test_member_premises_and_conditions_remain_required(self):
        members, implementation, mapping = fixture()
        definition = deepcopy(members[0].definition)
        definition["conditions"] = ["constant mass"]
        definition["premises"] = ["calibrated"]
        members[0] = component("left", definition, members[0].assets)
        mapping[0]["revision"] = members[0].revision
        self.assertTrue(coverage.check(members, implementation, mapping))
        definition = {**implementation.definition, "conditions": ["constant mass"], "premises": ["calibrated"]}
        self.assertEqual(coverage.check(members, component("combined", definition,
                                                          implementation.assets), mapping), [])

    def test_explicit_internal_output_contracts_need_no_public_port(self):
        members, implementation, mapping = fixture()
        definition = deepcopy(implementation.definition)
        definition["process"][0]["outputs"] = {
            name: {**deepcopy(NUMBER), "binding": {"pointer": "/" + name}} for name in ("left", "right")}
        definition["outputs"] = {}
        self.assertEqual(coverage.check(members, component("combined", definition,
                                                          implementation.assets), mapping), [])

    def test_compiler_pins_coverage_members_and_rebuilds_responsibilities(self):
        originals, combined, mapping = fixture()
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ("run.py", "joint.py", "check.py"):
                (directory / name).write_text("def run(inputs,parameters): return 0\n"
                                             "def check(inputs,parameters): return True\n")

            def definition(original):
                return {"format": FORMAT, "id": original.id, "version": "1", "title": original.id,
                        "scope": "explicit joint calculation", **deepcopy(original.definition)}

            library = directory / "library"
            members = []
            for original in originals:
                member = components.freeze(definition(original), directory)
                components.publish(member, library)
                members.append(member)
            declaration = definition(combined)
            declaration["dependencies"] = {m.id: {"id": m.id, "revision": m.revision} for m in members}
            declaration["coverage"] = [{**row, "component": original.id}
                                       for row, original in zip(mapping, members, strict=True)]
            for entry in declaration["coverage"]:
                del entry["revision"]
            program = compiler.compile_component(declaration, [library], directory=directory)
            prepared = compiler.coverage_for(program, program.root)
            self.assertEqual([entry["revision"] for entry in prepared], [m.revision for m in members])
            restored = Program(program.root, dict(program.components), program.fingerprint,
                               program.unresolved, dict(program.bindings))
            self.assertEqual(compiler.coverage_for(restored, restored.root), prepared)
            self.assertEqual(compiler.typed_ir(restored)["components"][compiler.key(restored.root)][
                "coverage"], prepared)
            declaration["process"][1]["inputs"]["result"]["pointer"] = "/right"
            with self.assertRaises(ContractError):
                compiler.compile_component(declaration, [library], directory=directory)


class RuntimeCoverageTests(unittest.TestCase):
    def setUp(self):
        members, implementation, mapping = fixture()
        self.mapping = coverage.prepare(members, implementation, mapping)
        self.values = {"inputs": {"x": 0}, "steps": {"joint": {"left": 0, "right": 0}},
                       "invocation": "invoke-joint", "sources": {
                           "input:x": {"run": "run-1", "input": "x"},
                           "step:joint": {"event": "joint-event", "port": "result"}}}
        self.records = observations(self.mapping, self.values)

    def test_actual_member_checks_on_the_same_mapped_values_pass(self):
        self.assertEqual(coverage.runtime(self.mapping, self.values, self.records), [])

    def test_zero_input_swapped_channel_cannot_gain_member_proof(self):
        # A zero trajectory and its whole-call residual can agree after channel
        # exchange. The original transition check still has its own subject.
        self.records[0]["bindings"]["result"]["pointer"] = "/right"
        whole = {"step": "whole", "event": "whole-event", "result": True}
        issues = coverage.runtime(self.mapping, self.values, self.records + [whole])
        self.assertIn("bindings", {issue["field"] for issue in issues})
        self.assertNotIn("values", {issue["field"] for issue in issues})

    def test_whole_pass_and_member_failure_or_absence_remain_unproven(self):
        whole = {"step": "whole", "event": "whole-event", "result": True, "independent": True}
        self.assertTrue(coverage.runtime(self.mapping, self.values, [whole]))
        self.records[0]["result"] = False
        self.assertTrue(coverage.runtime(self.mapping, self.values, self.records + [whole]))

    def test_changed_value_event_program_and_invocation_are_rejected(self):
        for field, value, expected in (("values", {"request": 0, "result": 1}, "values"),
                                       ("event", None, "event"), ("program", "different", "program"),
                                       ("invocation", "other", "invocation")):
            records = deepcopy(self.records)
            records[0][field] = value
            with self.subTest(field=field):
                self.assertIn(expected, {i["field"] for i in coverage.runtime(self.mapping, self.values, records)})

    def test_conditions_and_missing_source_identity_never_become_member_proof(self):
        self.records[0]["conditions"] = ["unverified measurement"]
        self.assertTrue(coverage.runtime(self.mapping, self.values, self.records))
        self.records[0].pop("conditions")
        self.values["sources"]["step:joint"] = {"artifact": "sha256:equal-bytes"}
        self.assertTrue(coverage.runtime(self.mapping, self.values, self.records))

    def test_unprepared_map_and_invalid_values_are_rejected(self):
        _, _, raw = fixture()
        self.assertTrue(coverage.runtime(raw, self.values, self.records))
        self.values["steps"]["joint"]["left"] = "0"
        self.assertTrue(coverage.runtime(self.mapping, self.values, self.records))

    def test_conflicting_checks_are_not_resolved_by_selecting_only_the_pass(self):
        failed = {**self.records[0], "event": "other-event", "result": False}
        self.assertTrue(coverage.runtime(self.mapping, self.values, self.records + [failed]))


class SourceProjectionTests(unittest.TestCase):
    def test_call_output_follows_the_actual_port_source(self):
        values = {"sources": {"step:call": {"event": "invocation", "port": "result", "ports": {
            "report": {"event": "original-solver", "port": "result", "pointer": "/material"}}}}}
        self.assertEqual(coverage.bound_sources({"step": "call"}, values),
                         {"event": "invocation", "port": "result"})
        self.assertEqual(coverage.bound_sources({"step": "call", "pointer": "/report/value/G/current"}, values),
                         {"event": "original-solver", "port": "result", "pointer": "/material/value/G/current"})
        with self.assertRaises(ValueError):
            coverage.bound_sources({"step": "call", "pointer": "/missing"}, values)

    def test_nested_passthrough_ports_keep_the_original_event(self):
        source = {"event": "nested-call", "port": "result", "ports": {
            "alias": {"event": "first-call", "port": "result", "ports": {
                "data": {"event": "calculation", "port": "report"}}}}}
        values = {"sources": {"step:outer": source}}
        self.assertEqual(coverage.bound_sources({"step": "outer", "pointer": "/alias/data/value"}, values),
                         {"event": "calculation", "port": "report", "pointer": "/value"})

    def test_composite_sources_project_arrays_and_escaped_object_names(self):
        source = {"object": {"a/b": {"array": [{"event": "origin", "port": "result", "pointer": "/data"},
                                                {"event": "other", "port": "result"}]}}}
        values = {"sources": {"input:report": source, "step:assemble": source}}
        for kind, name in (("input", "report"), ("step", "assemble")):
            with self.subTest(kind=kind):
                self.assertEqual(coverage.bound_sources({kind: name, "pointer": "/a~1b/0/value"}, values),
                                 {"event": "origin", "port": "result", "pointer": "/data/value"})
                self.assertEqual(coverage.bound_sources({kind: name}, values), source)
        for path in ("/a~1b/2", "/a~1b/-1", "/a~1b/00", "/absent"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                coverage.bound_sources({"input": "report", "pointer": path}, values)

    def test_iteration_item_has_its_own_recorded_occurrence(self):
        values = {"item": {"value": 9}, "sources": {"item": {"event": "list-source", "port": "result",
                                                               "pointer": "/2"}}}
        self.assertEqual(coverage.bound_sources({"item": True, "pointer": "/value"}, values),
                         {"event": "list-source", "port": "result", "pointer": "/2/value"})
        self.assertEqual(coverage._value({"item": True, "pointer": "/value"}, values), 9)

    def test_same_bytes_and_different_paths_remain_distinct_through_calls(self):
        values = {"sources": {"step:call": {"event": "invoke", "port": "result", "ports": {
            "current": {"event": "joint", "port": "result", "pointer": "/current", "artifact": "sha256:equal"},
            "load": {"event": "joint", "port": "result", "pointer": "/load", "artifact": "sha256:equal"}}}}}
        current = coverage.bound_sources({"step": "call", "pointer": "/current"}, values)
        load = coverage.bound_sources({"step": "call", "pointer": "/load"}, values)
        self.assertNotEqual(current, load)


if __name__ == "__main__":
    unittest.main()
