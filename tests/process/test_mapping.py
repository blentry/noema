"""Explicit method port aliases preserve the original typed responsibilities."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import api, compiler, components, evidence, reuse
from noema.ledger import Ledger
from noema.model import (ContractError, FORMAT, canonical, digest, map_inputs, map_outputs,
                         normalize_mapping, translate_binding)


def declaration(identity="original", input_name="x", output_name="y"):
    port = {"concept": "Temperature", "schema": {"type": "number"},
            "semantics": {"unitCode": "K"}}
    return {"format": FORMAT, "id": identity, "version": "1", "title": identity,
            "scope": "bench", "effect": "pure", "inputs": {input_name: deepcopy(port)},
            "outputs": {output_name: {**deepcopy(port), "binding": {"input": input_name}}},
            "process": []}


def owner():
    original = declaration()
    root = declaration("root")
    root["components"] = {"original": original}
    root["dependencies"] = {"original": "#original"}
    step = {"op": "call", "id": "method", "effect": "pure",
            "inputs": {"x": {"input": "x"}},
            "slot": {"contract": {"effect": "pure", "inputs": original["inputs"],
                "outputs": original["outputs"], "claims": [],
                "original": {"op": "call", "component": "original"}}}}
    root["process"] = [step]
    root["outputs"]["y"]["binding"] = {"step": "method", "pointer": "/y"}
    return compiler.compile_component(root), step


class MappingTests(unittest.TestCase):
    def test_extraction_accepts_named_methods_and_rejects_positional_aliases(self):
        program, step = owner()
        self.assertEqual(reuse.extract(program.root.definition, open_methods=[step["id"]])[
            "extraction"]["open_methods"], ["method"])
        for positional in (0, 1, False):
            with self.subTest(positional=positional), self.assertRaises(ContractError):
                reuse.extract(program.root.definition, open_methods=[positional])

    def test_public_selection_pins_explicit_names_and_typed_slot_outputs(self):
        program, step = owner()
        selected = components.freeze(declaration("selected", "reading", "answer"), ".")
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        result = compiler.select_method(program, program.root, step, selected, mapping=mapping)
        edge = compiler.key(program.root) + ":$method:method"
        self.assertEqual(result.mappings[edge], mapping)
        self.assertFalse(program.mappings)
        row = compiler.typed_ir(result)["components"][compiler.key(program.root)]["steps"][0]
        self.assertEqual(row["mapping"], mapping)
        self.assertEqual(set(row["output_ports"]), {"y"})
        self.assertEqual(result.fingerprint, digest({"components": sorted(result.components),
            "bindings": result.bindings, "mappings": result.mappings, "compiler": 1}))
        self.assertIs(compiler.select_method(result, program.root, step, selected,
                                            mapping=mapping), result)
        with self.assertRaises(ContractError):
            compiler.select_method(program, program.root, step, selected)

    def test_selected_mapping_is_immutable_and_part_of_the_program_identity(self):
        program, step = owner()
        original = program.components[program.bindings[compiler.key(program.root) + ":original"]]
        offered = deepcopy(original.definition)
        offered.update(id="pair")
        offered["inputs"]["second"] = deepcopy(offered["inputs"]["x"])
        offered["outputs"]["other"] = deepcopy(offered["outputs"]["y"])
        root = deepcopy(program.root.definition)
        contract = root["process"][0]["slot"]["contract"]
        contract.pop("original")
        contract["inputs"]["second"] = deepcopy(contract["inputs"]["x"])
        contract["outputs"]["other"] = deepcopy(contract["outputs"]["y"])
        root["process"][0]["inputs"]["second"] = {"input": "x"}
        program = compiler.compile_component(root)
        step = root["process"][0]
        selected = components.freeze(offered, ".")
        first = compiler.select_method(program, program.root, step, selected)
        swapped = {"inputs": {"x": "second", "second": "x"}}
        second = compiler.select_method(program, program.root, step, selected, mapping=swapped)
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(first.bindings, second.bindings)
        with self.assertRaisesRegex(ContractError, "already pinned"):
            compiler.select_method(first, program.root, step, selected, mapping=swapped)

    def test_mandatory_checker_binding_and_effect_cannot_be_changed_by_alias(self):
        before = declaration()
        before["process"] = [{"op": "run", "id": "check", "effect": "pure",
            "inputs": {"value": {"input": "x"}}, "driver": {"kind": "python"}}]
        before["required_checks"] = ["check"]
        after = declaration("new", "reading", "answer")
        after["process"] = [{**deepcopy(before["process"][0]),
                             "inputs": {"value": {"input": "reading"}}}]
        after["required_checks"] = ["check"]
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        original = components.freeze(before, ".")
        self.assertFalse(reuse.replacement(original, components.freeze(after, "."), mapping))
        after["process"][0]["inputs"]["value"] = {"literal": 4}
        self.assertTrue(reuse.replacement(original, components.freeze(after, "."), mapping))

    def test_composite_replacement_cannot_drop_checked_descendant_responsibility(self):
        child = declaration("checked")
        child["process"] = [{"op": "run", "id": "check", "effect": "pure",
            "inputs": {"value": {"input": "x"}}, "driver": {"kind": "python"}}]
        child["claims"] = [{"id": "positive", "relation": "positive", "scope": "bench",
            "arguments": {"value": {"input": "x"}}, "checks": ["check"]}]
        wrapper = declaration("wrapper")
        wrapper["process"] = [{"op": "call", "id": "checked", "component": "#checked",
            "effect": "pure", "inputs": {"x": {"input": "x"}}},
            {"op": "run", "id": "unrelated", "effect": "pure", "driver": {"kind": "python"}}]
        wrapper["outputs"]["y"]["binding"] = {"step": "checked", "pointer": "/y"}
        root = declaration("root")
        root["components"] = {"wrapper": wrapper, "checked": child}
        root["dependencies"] = {"original": "#wrapper"}
        step = {"op": "call", "id": "method", "effect": "pure", "inputs": {"x": {"input": "x"}},
            "slot": {"contract": {"inputs": wrapper["inputs"], "outputs": wrapper["outputs"],
                "claims": [], "effect": "pure", "original": {"op": "call", "component": "original"}}}}
        root["process"] = [step]
        root["outputs"]["y"]["binding"] = {"step": "method", "pointer": "/y"}
        program = compiler.compile_component(root)
        with self.assertRaisesRegex(ContractError, "descendant"):
            compiler.select_method(program, program.root, step, components.freeze(declaration("unchecked"), "."))
        original = program.components[program.bindings[compiler.key(program.root) + ":original"]]
        self.assertTrue(reuse.replacement(original, components.freeze(declaration("unchecked"), ".")))
        valid = compiler.select_method(program, program.root, step, original)
        self.assertIn(compiler.key(original), valid.components)
        renamed = deepcopy(original.definition)
        renamed.update(id="renamed-wrapper")
        renamed["inputs"] = {"reading": renamed["inputs"]["x"]}
        renamed["outputs"] = {"answer": renamed["outputs"]["y"]}
        renamed["process"][0]["inputs"]["x"] = {"input": "reading"}
        renamed["process"].pop()
        selected = components.freeze(renamed, ".")
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        compiler.select_method(program, program.root, step, selected, mapping=mapping)
        renamed["outputs"]["answer"]["binding"] = {"literal": 4}
        with self.assertRaisesRegex(ContractError, "descendant"):
            compiler.select_method(program, program.root, step, components.freeze(renamed, "."), mapping=mapping)

    def test_selected_descendant_slot_retains_actual_revision_and_mapping(self):
        program, step = owner()
        offered = declaration("checked", "reading", "answer")
        offered["process"] = [{"op": "run", "id": "check", "effect": "pure",
            "inputs": {"value": {"input": "reading"}}, "driver": {"kind": "python"}}]
        offered["required_checks"] = ["check"]
        original = declaration()
        original["process"] = [{"op": "run", "id": "check", "effect": "pure",
            "inputs": {"value": {"input": "x"}}, "driver": {"kind": "python"}}]
        original["required_checks"] = ["check"]
        root = deepcopy(program.root.definition)
        root["components"]["original"] = original
        program = compiler.compile_component(root)
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        selected = compiler.select_method(program, program.root, step, components.freeze(offered, "."), mapping=mapping)
        self.assertTrue(reuse.replacement(selected.root, program.root,
            original_program=selected, offered_program=program))
        self.assertFalse(reuse.replacement(selected.root, selected.root,
            original_program=selected, offered_program=selected))
        changed = type(selected)(selected.root, selected.components, selected.fingerprint,
            selected.unresolved, selected.bindings, {**selected.mappings,
                compiler.mapping_edge(selected.root, step): {"inputs": {"x": "reading"},
                                                             "outputs": {"y": "wrong"}}})
        self.assertTrue(reuse.replacement(selected.root, selected.root,
            original_program=selected, offered_program=changed))

    def test_static_call_declares_renames_and_preserves_parent_output_selectors(self):
        root = declaration("root")
        selected = declaration("selected", "reading", "answer")
        root["components"] = {"selected": selected}
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        root["process"] = [{"op": "call", "id": "mapped", "component": "#selected",
            "effect": "pure", "inputs": {"x": {"input": "x"}}, "mapping": mapping}]
        root["outputs"]["y"]["binding"] = {"step": "mapped", "pointer": "/y"}
        result = compiler.compile_component(root)
        self.assertEqual(compiler.call_mapping(result, result.root, root["process"][0]), mapping)
        self.assertEqual(result.mappings[compiler.key(result.root) + ":$call:mapped"], mapping)
        self.assertIn("mappings", compiler.typed_ir(result))

    def test_only_structured_bijections_with_declared_names_are_accepted(self):
        original, offered = components.freeze(declaration(), "."), components.freeze(declaration("new"), ".")
        self.assertEqual(normalize_mapping({"outputs": {"y": "y"}}, original.inputs, original.outputs,
            offered_inputs=offered.inputs, offered_outputs=offered.outputs),
            {"inputs": {"x": "x"}, "outputs": {"y": "y"}})
        for mapping in ({"x": "x"}, {"other": {}}, {"inputs": []},
                        {"inputs": {"missing": "x"}}, {"inputs": {"x": "missing"}}):
            with self.subTest(mapping=mapping):
                self.assertTrue(reuse.replacement(original, offered, mapping))
        with self.assertRaises(ContractError):
            normalize_mapping({"inputs": {"a": "c", "b": "c"}}, {"a", "b"}, {},
                              offered_inputs={"c", "d"}, offered_outputs={})

    def test_alias_helpers_preserve_values_conditions_and_provenance(self):
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        proof = {"event": "original", "conditions": ["assumed"]}
        self.assertIs(map_inputs({"x": proof}, mapping)["reading"], proof)
        self.assertIs(map_outputs({"answer": proof}, mapping)["y"], proof)
        self.assertEqual(map_outputs({}, mapping), {})
        with self.assertRaises(ContractError):
            map_outputs({"y": proof}, mapping)

    def test_translation_changes_selectors_but_preserves_named_objects_and_program_parameters(self):
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        binding = {"object": {"input": {"input": "x"}, "output": {"literal": "y"}}}
        self.assertEqual(translate_binding(binding, mapping),
            {"object": {"input": {"input": "reading"}, "output": {"literal": "y"}}})
        step = {"inputs": {"input": {"input": "x"}},
                "parameters": {"input": "x"}, "driver": {"parameters": {"output": "y"}}}
        translated = translate_binding(step, mapping)
        self.assertEqual(translated["inputs"], {"input": {"input": "reading"}})
        self.assertEqual(translated["parameters"], {"input": "x"})
        self.assertEqual(translated["driver"], step["driver"])

    def test_units_claims_and_cross_direction_peer_relations_are_not_converted(self):
        before = declaration()
        before["outputs"]["y"]["semantics"]["projectFrom"] = "x"
        before["claims"] = [{"id": "meaning", "relation": "temperature", "scope": "x",
            "arguments": {"value": {"input": "x"}, "result": {"output": "y"}}}]
        after = declaration("new", "reading", "answer")
        after["outputs"]["answer"]["semantics"]["projectFrom"] = "reading"
        after["claims"] = [{"id": "meaning", "relation": "temperature", "scope": "x",
            "arguments": {"value": {"input": "reading"}, "result": {"output": "answer"}}}]
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        original = components.freeze(before, ".")
        self.assertEqual(reuse.replacement(original, components.freeze(after, "."), mapping), [])
        for mutate in (lambda d: d["inputs"]["reading"]["semantics"].update(unitCode="Cel"),
                       lambda d: d["claims"][0].update(scope="reading"),
                       lambda d: d["outputs"]["answer"]["semantics"].update(projectFrom="answer"),
                       lambda d: d.update(effect="read")):
            invalid = deepcopy(after)
            mutate(invalid)
            self.assertTrue(reuse.replacement(original, components.freeze(invalid, "."), mapping))

    def test_nested_field_peer_relations_follow_the_explicit_port_mapping(self):
        before = declaration()
        after = declaration("new", "reading", "answer")
        before["outputs"]["y"]["fields"] = {"/sample": {"projectFrom": "x", "pointer": "/sample"}}
        after["outputs"]["answer"]["fields"] = {"/sample": {"projectFrom": "reading", "pointer": "/sample"}}
        mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
        self.assertEqual(reuse.replacement(components.freeze(before, "."),
            components.freeze(after, "."), mapping), [])

    def test_public_answer_execution_and_current_recheck_keep_actual_child_names(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "selected"
            source.mkdir()
            (source / "check.py").write_text("def run(inputs, parameters): return inputs['value'] > 0\n")
            selected = declaration("selected", "reading", "answer")
            selected["process"] = [{"op": "run", "id": "check", "effect": "pure",
                "inputs": {"value": {"input": "reading"}},
                "driver": {"kind": "python", "source": "check.py"}}]
            selected["claims"] = [{"id": "positive", "relation": "positive", "scope": "bench",
                "arguments": {"value": {"input": "reading"}}, "checks": ["check"]}]
            path = source / "component.json"
            path.write_bytes(canonical(selected))
            definition = declaration("root")
            definition["process"] = [{"op": "call", "id": "method", "effect": "pure",
                "inputs": {"x": {"input": "x"}}, "slot": {"contract": {
                    "inputs": definition["inputs"], "outputs": definition["outputs"],
                    "effect": "pure", "claims": [{**deepcopy(selected["claims"][0]),
                        "arguments": {"value": {"input": "x"}}}]}}}]
            definition["outputs"]["y"]["binding"] = {"step": "method", "pointer": "/y"}
            definition["process"].append({"op": "run", "id": "final", "effect": "pure",
                "inputs": {"value": {"step": "method", "pointer": "/y"}},
                "driver": {"kind": "python", "source": "check.py"}})
            definition["claims"] = [{"id": "returned", "checks": ["final"],
                "arguments": {"value": {"step": "method", "pointer": "/y"}}}]
            project = root / "project"
            project.mkdir()
            (project / "check.py").write_bytes((source / "check.py").read_bytes())
            started = api.advance(str(project), request="start", definition=definition,
                                  inputs={"x": 4}, detail=True)
            self.assertEqual(started["status"], "waiting", started)
            ledger = Ledger(project)
            question = ledger.questions(started["run"])[0]
            mapping = {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}
            finished = api.advance(str(project), request="answer", action="resume", run=started["run"],
                answers=[{"question": question["id"], "value": {"component": str(path), "mapping": mapping},
                          "source": "urn:test:author", "basis": "Explicit port names",
                          "conditions": ["bench-only"]}], detail=True)
            self.assertEqual(finished["status"], "completed", finished)
            self.assertEqual(finished["outputs"], {"y": 4})
            current = evidence.recheck(ledger, finished["run"])
            self.assertTrue(current["integrity"]["ok"], current)
            self.assertEqual(current["then"], current["now"])
            self.assertTrue(all(item["verdict"] == "conditional" for item in current["now"]))
            frames = ledger.frames(finished["run"])
            self.assertEqual(frames["root/method"]["inputs"], {"reading": 4})
            self.assertEqual(frames["root"]["steps"]["method"], {"y": 4})
            recorded = ledger.findings(finished["run"])
            event = next(e for e in ledger.events(finished["run"]) if e["kind"] == "invocation_completed")
            self.assertEqual(event["detail"]["outputs"], digest({"answer": 4}))
            with ledger.connection() as db:
                detail = {**event["detail"], "outputs": digest({"y": 4})}
                db.execute("UPDATE events SET detail=? WHERE id=?", (json.dumps(detail), event["id"]))
            altered = evidence.recheck(ledger, finished["run"])
            self.assertFalse(altered["integrity"]["ok"], altered)
            self.assertIn("invocation_outputs_mismatch", str(altered["integrity"]["issues"]))
            with ledger.connection() as db:
                db.execute("UPDATE events SET detail=? WHERE id=?", (json.dumps(event["detail"]), event["id"]))
            selection = next(e for e in ledger.events(finished["run"]) if e["kind"] == "method_selected")
            changed = json.loads(ledger.get(selection["detail"]["record"]))
            edge = next(iter(changed["mappings"]))
            changed["mappings"][edge]["outputs"]["y"] = "invented"
            changed["fingerprint"] = compiler.program_fingerprint(changed["components"],
                changed["bindings"], changed["mappings"])
            detail = {**selection["detail"], "record": ledger.put(canonical(changed)),
                      "fingerprint": changed["fingerprint"]}
            with ledger.connection() as db:
                db.execute("UPDATE events SET detail=? WHERE id=?", (json.dumps(detail), selection["id"]))
            altered = evidence.recheck(ledger, finished["run"])
            self.assertFalse(altered["integrity"]["ok"], altered)
            self.assertIn("method_snapshot_extension_mismatch", str(altered["integrity"]["issues"]))
            self.assertEqual(ledger.findings(finished["run"]), recorded)

    def test_lazy_selected_branch_input_rechecks_without_unused_required_port(self):
        with TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "check.py").write_text("def run(inputs, parameters): return inputs['value'] > 0\n")
            definition = declaration("lazy")
            definition["inputs"]["unused"] = deepcopy(definition["inputs"]["x"])
            definition["inputs"]["late"] = {**deepcopy(definition["inputs"]["x"]), "default": 5}
            definition["process"] = [{"op": "switch", "id": "branch", "value": {"literal": True},
                "cases": {"true": [{"op": "run", "id": "read", "effect": "pure",
                    "inputs": {"value": {"input": "x"}},
                    "driver": {"kind": "python", "source": "check.py"}}], "false": []},
                "results": {"true": {"step": "read"}, "false": {"literal": False}}},
                {"op": "run", "id": "verify", "effect": "pure", "inputs": {
                    "value": {"step": "branch"}, "limit": {"input": "late"}},
                 "driver": {"kind": "python", "source": "check.py"}}]
            definition["outputs"] = {"passed": {"concept": "Verdict", "schema": {"type": "boolean"},
                                                "binding": {"step": "branch"}}}
            definition["claims"] = [{"id": "checked", "checks": ["verify"],
                                     "arguments": {"value": {"step": "branch"}}}]
            first = api.advance(str(project), request="start", definition=definition, detail=True)
            self.assertEqual(first["status"], "waiting", first)
            ledger = Ledger(project)
            question = ledger.questions(first["run"])[0]
            self.assertIn("/input/x", question["key"])
            done = api.advance(str(project), request="answer", action="resume", run=first["run"],
                answers=[{"question": question["id"], "value": 3,
                          "source": "urn:test:reading", "basis": "Bench reading"}], detail=True)
            self.assertEqual(done["status"], "completed", done)
            self.assertFalse(ledger.questions(done["run"]))
            self.assertNotIn("unused", ledger.frames(done["run"])["root"]["inputs"])
            self.assertNotIn("late", ledger.frames(done["run"])["root/branch/true"]["inputs"])
            current = evidence.recheck(ledger, done["run"])
            self.assertTrue(current["integrity"]["ok"], current)
            self.assertEqual(current["then"], current["now"])
            archived = ledger.frames(done["run"])["root/branch/true"]
            for field, name, value in (("inputs", "invented", 3), ("inputs", "x", 99),
                ("input_sources", "x", {"source": {"id": "forged"}})):
                altered = deepcopy(archived)
                altered[field][name] = value
                ledger.save_frame(done["run"], "root/branch/true", altered)
                invalid = evidence.recheck(ledger, done["run"])
                self.assertFalse(invalid["integrity"]["ok"], invalid)
                ledger.save_frame(done["run"], "root/branch/true", archived)

    def test_child_internal_conditions_are_returned_without_becoming_entry_conditions(self):
        with TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "value.py").write_text("def run(inputs, parameters): return inputs['value']\n")
            (project / "check.py").write_text("def run(inputs, parameters): return inputs['value'] > 0\n")
            child = declaration("child", "reading", "answer")
            child["process"] = [{"op": "run", "id": "value", "effect": "pure",
                "inputs": {"value": {"input": "reading"}}, "conditions": ["Reviewed range"],
                "driver": {"kind": "python", "source": "value.py"},
                "output_contract": deepcopy(child["inputs"]["reading"])}]
            child["outputs"]["answer"]["binding"] = {"step": "value"}
            root = declaration("root")
            root["components"] = {"child": child}
            root["process"] = [{"op": "call", "id": "mapped", "component": "#child", "effect": "pure",
                "inputs": {"x": {"input": "x"}},
                "mapping": {"inputs": {"x": "reading"}, "outputs": {"y": "answer"}}},
                {"op": "run", "id": "check", "effect": "pure",
                 "inputs": {"value": {"step": "mapped", "pointer": "/y"}},
                 "driver": {"kind": "python", "source": "check.py"}}]
            root["outputs"]["y"]["binding"] = {"step": "mapped", "pointer": "/y"}
            root["claims"] = [{"id": "checked", "checks": ["check"]}]
            result = api.advance(str(project), request="start", definition=root, inputs={"x": 3}, detail=True)
            self.assertEqual(result["status"], "completed", result)
            ledger = Ledger(project)
            current = evidence.recheck(ledger, result["run"])
            self.assertTrue(current["integrity"]["ok"], current)
            self.assertEqual(current["now"][0]["verdict"], "conditional")
            frame = ledger.frames(result["run"])["root"]
            self.assertEqual(ledger.frames(result["run"])["root/mapped"]["control_conditions"], [])
            frame["conditions"]["mapped"] = []
            next(item for item in frame["observations"] if item["step"] == "mapped")["conditions"] = []
            ledger.save_frame(result["run"], "root", frame)
            invalid = evidence.recheck(ledger, result["run"])
            self.assertFalse(invalid["integrity"]["ok"], invalid)
            self.assertIn("returned_condition_mismatch", str(invalid["integrity"]["issues"]))


if __name__ == "__main__":
    unittest.main()
