"""Explicit semantic connections retain meaning and occurrence identity."""

from copy import deepcopy
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from noema import compiler, components
from noema.model import ContractError, FORMAT, canonical
from noema.semantics import UNSET, resource_uses, source_identity, validate_binding


def contract(**semantics):
    return {"concept": "Temperature", "schema": {"type": "number"},
            "semantics": {"unitCode": "K", "quantityKind": "temperature", **semantics}}


class BindingTests(unittest.TestCase):
    def test_equal_contracts_and_json_numeric_subtyping(self):
        value = contract()
        self.assertEqual(validate_binding(value, value, 273.15), [])
        self.assertEqual(validate_binding({"type": "integer"}, {"type": "number"}, 2), [])
        self.assertTrue(validate_binding({"type": "integer"}, {"type": "number"}, True))
        self.assertTrue(validate_binding({"type": "number"}, {"type": "integer"}, 2.5))

    def test_nominal_difference_requires_finite_adopted_witness(self):
        offered = {"concept": "Sample", "type": "Measured"}
        required = {"concept": "Reading", "type": "Observation"}
        witnesses = [
            {"id": "sample-type", "source": "Sample", "target": "Reading",
             "relation": "subclass", "adopted": True},
            {"id": "reading-type", "source": "Measured", "target": "Observation",
             "relation": "equivalent", "adopted": True},
        ]
        self.assertEqual(validate_binding(offered, required, 7, witnesses=witnesses), [])
        self.assertTrue(validate_binding(offered, required, 7))
        unadopted = deepcopy(witnesses)
        unadopted[0]["adopted"] = False
        self.assertTrue(validate_binding(offered, required, 7, witnesses=unadopted))
        no_identity = deepcopy(witnesses)
        del no_identity[0]["id"]
        self.assertTrue(validate_binding(offered, required, 7, witnesses=no_identity))

    def test_witness_paths_are_directional_and_do_not_repeat_instance_edges(self):
        witnesses = [
            {"id": "a", "source": "A", "target": "B", "relation": "type", "adopted": True},
            {"id": "b", "source": "B", "target": "C", "relation": "type", "adopted": True},
            {"id": "cycle", "source": "B", "target": "A", "relation": "subclass", "adopted": True},
        ]
        self.assertTrue(validate_binding({"concept": "A"}, {"concept": "C"}, 1,
                                         witnesses=witnesses))
        witnesses[1]["relation"] = "subclass"
        self.assertEqual(validate_binding({"concept": "A"}, {"concept": "C"}, 1,
                                          witnesses=witnesses), [])
        self.assertTrue(validate_binding({"concept": "C"}, {"concept": "A"}, 1,
                                         witnesses=witnesses))
        self.assertTrue(validate_binding({"concept": "A", "supertypes": ["C"]},
                                         {"concept": "C"}, 1))

    def test_witness_does_not_convert_units_quantity_roles_or_reference_frames(self):
        before = contract(role="point", protocol="constant-mass", subjectInstance="body-1",
                          frame="world", clock="UTC", positiveDirection="up")
        for field, value in (("unitCode", "Cel"), ("quantityKind", "temperature-difference"),
                             ("role", "difference"), ("protocol", "continuous-mass-flow"),
                             ("subjectInstance", "body-2"), ("frame", "body"),
                             ("clock", "monotonic"), ("positiveDirection", "down")):
            after = deepcopy(before)
            after["semantics"][field] = value
            with self.subTest(field=field):
                issues = validate_binding(before, after, 273.15)
                self.assertIn(field, {issue["field"] for issue in issues})

    def test_subject_variables_bind_once_and_roll_back_on_failure(self):
        bindings = {}
        target = contract(subjectVariable="body")
        offered = contract(subjectInstance="body-1")
        self.assertEqual(validate_binding(offered, target, 273, bindings=bindings), [])
        self.assertEqual(bindings["$subjects"], {"body": {"subjectInstance": "body-1"}})
        snapshot = deepcopy(bindings)
        self.assertTrue(validate_binding(contract(subjectInstance="body-2"), target, 273,
                                         bindings=bindings))
        self.assertEqual(bindings, snapshot)
        other = {}
        invalid = contract(subjectInstance="body-1", role="difference")
        self.assertTrue(validate_binding(invalid, contract(subjectVariable="body", role="point"),
                                         273, bindings=other))
        self.assertEqual(other, {})

    def test_ranges_are_checked_against_declarations_and_actual_values(self):
        offered, required = contract(min=0, max=10), contract(min=-1, max=20)
        self.assertEqual(validate_binding(offered, required, UNSET), [])
        self.assertEqual(validate_binding(offered, required, 5), [])
        self.assertTrue(validate_binding(offered, required, -0.5))
        self.assertTrue(validate_binding(offered, contract(min=4, max=6), UNSET))
        self.assertEqual(validate_binding(offered, contract(min=4, max=6), 5), [])
        self.assertTrue(validate_binding(contract(min=math.inf), {}, 1))
        self.assertTrue(validate_binding(contract(min=3, max=1), {}, 2))
        self.assertTrue(validate_binding({}, contract(min=0), True))

    def test_nonfinite_json_is_rejected_recursively(self):
        for value in (math.inf, math.nan, {"x": [math.nan]}, {1: "bad key"}):
            with self.subTest(value=value):
                self.assertEqual(validate_binding({}, {}, value)[0]["field"], "value")

    def test_schemas_and_local_definitions_are_enforced_without_remote_loading(self):
        required = {"schema": {"type": "object", "required": ["readings"],
                               "$defs": {"reading": {"type": "number", "minimum": 0}},
                               "properties": {"readings": {"type": "array", "items": {
                                   "$ref": "#/$defs/reading"}}}, "additionalProperties": False}}
        self.assertEqual(validate_binding({}, required, {"readings": [0, 1]}), [])
        issues = validate_binding({}, required, {"readings": [0, -1]})
        self.assertIn("/readings/1", {issue["pointer"] for issue in issues})
        self.assertTrue(validate_binding({}, required, UNSET))
        self.assertEqual(validate_binding(required, required, UNSET), [])
        self.assertTrue(validate_binding({}, {"schema": {"$ref": "https://example.test/schema"}}, 1))
        self.assertTrue(validate_binding({}, {"schema": {"$ref": "#/$defs/absent"}}, 1))

    def test_field_contracts_retain_pointer_and_semantic_differences(self):
        offered = {"concept": "Pair", "fields": {"/left~1reading": contract(role="point")}}
        required = {"concept": "Pair", "fields": {"/left~1reading": contract(role="difference")}}
        issues = validate_binding(offered, required, {"left/reading": 10})
        self.assertIn(("/left~1reading", "role"), {(i["pointer"], i["field"]) for i in issues})
        self.assertTrue(validate_binding(offered, offered, {}))
        self.assertTrue(validate_binding(offered, {}, {"left/reading": "bad"}))

    def test_authored_field_array_validates_each_declared_value(self):
        field = {"pointer": "/value/area", "unitCode": "m2", "valueType": "number"}
        port = {"concept": "AreaReport", "semantics": {"fields": [field]}}
        compiler.validate_value(port, {"value": {"area": 7}})
        with self.assertRaises(ContractError):
            compiler.validate_value(port, {"value": {"area": "7"}})
        with self.assertRaises(ContractError):
            compiler.validate_value(port, {"value": {}})
        self.assertTrue(validate_binding({"semantics": {"fields": [field, field]}}, {}, UNSET))

    def test_equal_bytes_do_not_establish_a_common_source(self):
        left = {"source": {"event": "event-a", "port": "left", "artifact": "sha256:same"}}
        right = {"source": {"event": "event-a", "port": "right", "artifact": "sha256:same"}}
        required = {"semantics": {"sameSourceAs": "left"}}
        self.assertTrue(validate_binding(right, required, 0, bindings={"left": left}))
        self.assertEqual(validate_binding(left, required, 0, bindings={"left": left}), [])
        distinct = {"semantics": {"differentFromPort": "left"}}
        self.assertEqual(validate_binding(right, distinct, 0, bindings={"left": left}), [])
        self.assertTrue(validate_binding(left, distinct, 0, bindings={"left": left}))
        self.assertIsNone(source_identity({"artifact": "sha256:same"}))
        self.assertIsNone(source_identity("sha256:same"))
        self.assertTrue(validate_binding(right, {"source": left["source"]}, 0))
        self.assertTrue(validate_binding({"source": {"event": ""}},
                                         {"source": {"event": ""}}, 0))

    def test_projected_source_must_preserve_event_and_pointer(self):
        source = {"source": {"event": "joint", "port": "report", "pointer": "/value"}}
        offered = {"source": {"event": "joint", "port": "report", "pointer": "/value/G/current"}}
        required = {"semantics": {"projectFrom": "report", "pointer": "/G/current"}}
        self.assertEqual(validate_binding(offered, required, [0, 1], bindings={"report": source}), [])
        offered["source"]["pointer"] = "/value/G/load"
        self.assertTrue(validate_binding(offered, required, [0, 1], bindings={"report": source}))


class ResourceTests(unittest.TestCase):
    def test_unannotated_values_do_not_create_resource_uses(self):
        self.assertEqual(resource_uses({}, {"object": "pump", "state": "ready"}), [])
        self.assertEqual(resource_uses({"semantics": {"resource": "exclusive"}},
                                       {"object": "pump", "state": "ready"}), [])

    def test_explicit_resources_use_object_and_state_identities(self):
        declaration = {"resource": {"mode": "exclusive"}}
        self.assertEqual(resource_uses(declaration, {"object": "pump", "state": "ready"}),
                         [{"object_id": "pump", "state": "ready", "mode": "exclusive"}])
        self.assertEqual(resource_uses({"resource": [{"mode": "read", "object_id": {
            "pointer": "/sample/object_id"}, "state": {"pointer": "/sample/state"}}]},
            {"sample": {"object_id": "sample-1", "state": "frozen"}}),
            [{"object_id": "sample-1", "state": "frozen", "mode": "read"}])
        self.assertEqual(resource_uses({"resource": {"mode": "read", "object_id": "note",
                                                     "state": "v1"}}, None),
                         [{"object_id": "note", "state": "v1", "mode": "read"}])

    def test_resource_identity_and_mode_cannot_be_inferred_or_changed(self):
        declaration = {"resource": {"mode": "consumable"}}
        self.assertTrue(validate_binding(declaration, declaration, {"mass_kg": 2}))
        self.assertTrue(validate_binding(declaration, {"resource": {"mode": "exclusive"}},
                                         {"object": "sample", "state": "fresh"}))
        self.assertTrue(validate_binding({}, {"resource": {"mode": "read", "object_id": "A",
                                                          "state": "fresh"}},
                                         {"object_id": "B", "state": "fresh"}))
        with self.assertRaises(ValueError):
            resource_uses({"resource": {"mode": "exclusive", "object_id": {"pointer": "/absent"}}}, {})


def authored(identity="root"):
    return {"format": FORMAT, "id": identity, "title": identity, "version": "1", "scope": "bench",
            "inputs": {"x": contract()}, "outputs": {"y": {**contract(), "binding": {"input": "x"}}},
            "process": []}


def call(name, target, source=None):
    return {"op": "call", "id": name, "component": target, "effect": "pure",
            "inputs": {"x": source or {"input": "x"}}}


class CompileTests(unittest.TestCase):
    def test_package_mutual_recursion_uses_each_actual_component_revision(self):
        root, helper = authored(), authored("helper")
        root["dependencies"] = {"peer": "#helper"}
        root["process"] = [call("first", "peer"), call("again", "#helper")]
        helper["dependencies"] = {"parent": {"local": "root"}}
        helper["process"] = [call("recurse", "parent"), call("self-call", "self")]
        with TemporaryDirectory() as temp:
            path = Path(temp) / "component.json"
            path.write_bytes(canonical({"format": FORMAT, "main": "root", "components": [root, helper]}))
            package = components.package(path)
            program = compiler.compile_component(package["root"])
            r, h = compiler.key(package["root"]), compiler.key(package["helper"])
            self.assertEqual(set(program.components), {r, h})
            self.assertEqual(program.bindings, {r + ":peer": h, r + ":#helper": h,
                                                h + ":parent": r, h + ":self": h})
            self.assertEqual(program.fingerprint, compiler.compile_component(components.load(path)).fingerprint)

    def test_unknown_local_references_never_fall_back_to_other_components(self):
        root = authored()
        root["process"] = [call("first", "#missing")]
        with self.assertRaisesRegex(ContractError, "Unknown local"):
            compiler.compile_component(root)

    def test_second_call_is_checked_even_if_the_target_was_already_linked(self):
        root = authored()
        root["process"] = [call("first", "self"), call("second", "self", {"step": "first", "pointer": "/y"})]
        program = compiler.compile_component(root)
        self.assertEqual(len(program.components), 1)
        self.assertEqual(len(program.bindings), 1)
        ir = compiler.typed_ir(program)["components"][compiler.key(program.root)]
        self.assertEqual([row["path"] for row in ir["steps"]], ["process/first", "process/second"])
        self.assertEqual([row["revision"] for row in ir["steps"]], [program.root.revision] * 2)
        root["process"][1]["inputs"]["x"]["pointer"] = "/missing"
        with self.assertRaisesRegex(ContractError, "Unknown output"):
            compiler.compile_component(root)
        root["process"][1]["inputs"] = {}
        with self.assertRaisesRegex(ContractError, "Unbound inputs"):
            compiler.compile_component(root)

    def test_explicit_method_slot_is_retained_and_selected_method_is_verified(self):
        root = authored()
        step = call("position", "self")
        del step["component"]
        step["slot"] = {"contract": {"inputs": {"x": contract()}, "outputs": {"y": contract()},
                                      "effect": "pure", "claims": []}}
        root["process"] = [step]
        result = compiler.compile_component(root)
        self.assertEqual(result.unresolved[0]["path"], "process/position")
        self.assertFalse(result.bindings)
        step["component"] = "self"
        self.assertFalse(compiler.compile_component(root).unresolved)
        step["slot"]["contract"]["outputs"]["y"]["semantics"]["unitCode"] = "Cel"
        with self.assertRaises(ContractError):
            compiler.compile_component(root)

    def test_slot_contract_cannot_drop_its_check_obligations(self):
        step = {"id": "slot", "op": "call", "inputs": {"x": {"input": "x"}},
                "slot": {"contract": {"obligations": [{"id": "max", "checks": ["slot"]}]}}}
        with self.assertRaisesRegex(ContractError, "loses a required claim"):
            compiler.compile_component({**authored(), "process": [step]})

    def test_typed_call_inputs_require_explicit_witness_and_still_check_units(self):
        root, child = authored(), authored("child")
        root["inputs"]["x"]["concept"] = "SensorReading"
        root["outputs"]["y"]["concept"] = "SensorReading"
        root["components"] = {"child": child}
        step = call("first", "#child")
        root["process"] = [step]
        with self.assertRaisesRegex(ContractError, "adopted witness"):
            compiler.compile_component(root)
        step["witnesses"] = [{"source": "SensorReading", "target": "Temperature", "id": "pin",
                              "relation": "subclass", "adopted": True}]
        self.assertEqual(len(compiler.compile_component(root).components), 2)
        child["inputs"]["x"]["semantics"]["unitCode"] = "Cel"
        child["outputs"]["y"]["semantics"]["unitCode"] = "Cel"
        with self.assertRaises(ContractError):
            compiler.compile_component(root)

    def test_call_effect_cannot_hide_an_external_operation(self):
        root, child = authored(), authored("child")
        child["process"] = [{"op": "ask", "id": "confirm", "question": "Which observation?"}]
        root["components"] = {"child": child}
        root["process"] = [call("selected", "#child")]
        with self.assertRaisesRegex(ContractError, "effect"):
            compiler.compile_component(root)

    def test_reference_validation_includes_nested_scopes_and_evidence(self):
        for change in (
            {"process": [{"id": "s", "op": "switch", "value": {"step": "later"}, "cases": {}}]},
            {"process": [{"id": "s", "op": "switch", "value": True, "cases": {"true": [], "false": []},
                          "results": {"true": {"step": "missing"}}}]},
            {"process": [{"id": "r", "op": "repeat", "max_iterations": 1, "until": {"step": "gone"}}]},
            {"process": [{"id": "p", "op": "parallel", "branches": {"a": [], "b": []},
                          "results": {"a": {"step": "missing"}}}]},
            {"outputs": {"value": {"concept": "Temperature", "binding": {"item": True}}}},
            {"outputs": {"value": {"concept": "Temperature", "binding": {"environment": "missing"}}}},
            {"outputs": {"value": {"concept": "Temperature", "binding": {"input": "x", "step": "ambiguous"}}}},
            {"outputs": {"value": {"concept": "Temperature", "binding": {"input": "x", "pointer": "/~2"}}}},
            {"claims": [{"id": "proof", "arguments": {"x": {"input": "missing"}}}]},
            {"claims": [{"id": "proof", "checks": ["missing"]}]},
            {"claims": [{"id": "proof", "premises": ["unknown"]}]},
            {"claims": [{"id": "proof", "result": {"step": "missing"}}]},
            {"cases": [{"checker_inputs": {"output": "missing"}}]},
        ):
            with self.subTest(change=change), self.assertRaises(ContractError):
                compiler.compile_component({**authored(), **change})

    def test_branch_local_references_are_scoped_and_items_are_explicit(self):
        definition = authored()
        definition["process"] = [{"id": "r", "op": "repeat", "max_iterations": 2,
            "items": {"literal": [1, 2]}, "body": [{"op": "ask", "id": "ask", "question": "Value?",
            "inputs": {"item": {"item": True}}}], "result": {"step": "ask"}}]
        compiler.compile_component(definition)
        definition["outputs"]["y"]["binding"] = {"step": "ask"}
        with self.assertRaisesRegex(ContractError, "Unknown step"):
            compiler.compile_component(definition)

    def test_optional_union_narrows_only_to_an_explicit_declared_schema(self):
        root, child = authored(), authored("child")
        root["inputs"]["x"]["schema"] = {"anyOf": [{"type": "number"}, {"type": "null"}]}
        root["components"] = {"child": child}
        root["process"] = [call("selected", "#child")]
        compiler.compile_component(root)
        root["inputs"]["x"]["schema"]["anyOf"][0] = {"type": "integer"}
        with self.assertRaisesRegex(ContractError, "schema"):
            compiler.compile_component(root)

    def test_run_output_contract_and_named_outputs_share_field_validation(self):
        definition = authored()
        step = {"id": "compute", "op": "run", "effect": "pure", "driver": {"kind": "python"},
                "output_contract": {"schema": {"type": "object"}, "fields": {"/value": contract()}},
                "outputs": {"answer": {**contract(), "binding": {"pointer": "/value"}}}}
        definition["process"] = [step]
        definition["outputs"]["y"]["binding"] = {"step": "compute", "pointer": "/value"}
        compiler.compile_component(definition)
        compiler.validate_value(compiler.result_contract(step), {"value": 273})
        with self.assertRaises(ContractError):
            compiler.validate_value(compiler.result_contract(step), {"value": "273"})
        step["outputs"]["answer"]["semantics"]["unitCode"] = "Cel"
        with self.assertRaisesRegex(ContractError, "conflicts"):
            compiler.compile_component(definition)


class MethodSelectionTests(unittest.TestCase):
    def owner(self):
        original = authored("original")
        root = authored()
        root["components"] = {"original": original}
        root["dependencies"] = {"old": "#original"}
        slot = {"id": "method", "op": "call", "effect": "pure", "inputs": {"x": {"input": "x"}},
                "slot": {"contract": {"effect": "pure", "original": {"op": "call", "component": "old"},
                                      "obligations": []}}}
        root["process"] = [slot]
        root["outputs"]["y"]["binding"] = {"step": "method", "pointer": "/y"}
        return compiler.compile_component(root), slot

    def test_selected_method_extends_program_and_preserves_parent_definition(self):
        program, step = self.owner()
        selected = components.freeze(authored("selected"), ".")
        before = deepcopy(program.root.definition)
        expanded = compiler.select_method(program, program.root, step, selected)
        edge = compiler.key(program.root) + ":$method:method"
        self.assertEqual(expanded.bindings[edge], compiler.key(selected))
        self.assertEqual(expanded.mappings[edge], {"inputs": {"x": "x"}, "outputs": {"y": "y"}})
        self.assertNotIn(edge, program.bindings)
        self.assertEqual(expanded.root.definition, before)
        self.assertEqual(expanded.unresolved, ())
        self.assertIs(compiler.select_method(expanded, program.root, step, selected), expanded)
        self.assertEqual(compiler.typed_ir(expanded)["components"][compiler.key(expanded.root)][
            "selected_methods"], {"method": compiler.key(selected)})
        ir_step = compiler.typed_ir(expanded)["components"][compiler.key(expanded.root)]["steps"][0]
        self.assertEqual((ir_step["component"], ir_step["revision"]), (selected.id, selected.revision))
        with self.assertRaisesRegex(ContractError, "already pinned"):
            compiler.select_method(expanded, program.root, step,
                                   components.freeze(authored("other"), "."))

    def test_selected_structure_effect_or_parent_obligation_changes_are_rejected(self):
        program, step = self.owner()
        for change in (
            lambda d: d["inputs"]["x"]["semantics"].update(unitCode="Cel"),
            lambda d: d.update(effect="external"),
            lambda d: d.update(claims=[{"id": "new", "checks": []}]),
        ):
            declaration = authored("selected")
            change(declaration)
            with self.subTest(change=change), self.assertRaises(ContractError):
                compiler.select_method(program, program.root, step, components.freeze(declaration, "."))
        changed = deepcopy(step)
        changed["slot"]["contract"]["obligations"] = [{"id": "other"}]
        with self.assertRaises(ContractError):
            compiler.select_method(program, program.root, changed, components.freeze(authored("selected"), "."))

    def test_selection_pins_closure_without_searching_for_unselected_providers(self):
        program, step = self.owner()
        selected = authored("selected")
        selected["components"] = {"nested": authored("nested")}
        selected["process"] = [call("nested", "#nested")]
        expanded = compiler.select_method(program, program.root, step, components.freeze(selected, "."))
        self.assertEqual({c.id for c in expanded.components.values()}, {"root", "original", "selected", "nested"})
        with self.assertRaisesRegex(ContractError, "bijection"):
            compiler.select_method(program, program.root, step, components.freeze(selected, "."),
                                   mapping={"inputs": {"x": "renamed"}})

    def test_exact_run_without_formal_responsibility_rejects_other_program(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "run.py").write_text("def run(inputs,parameters): return inputs['x']\n")
            original = {"id": "old", "op": "run", "effect": "pure", "inputs": {"x": {"input": "x"}},
                        "driver": {"kind": "python", "source": "run.py", "function": "run"}}
            declaration = authored()
            declaration["materials"] = {"original": "run.py"}
            step = {"id": "method", "op": "call", "effect": "pure", "inputs": {"x": {"input": "x"}},
                    "slot": {"contract": {"effect": "pure", "original": original, "obligations": []}}}
            declaration["process"] = [step]
            program = compiler.compile_component(declaration, directory=root)
            selected = authored("selected")
            selected["process"] = [{**deepcopy(original), "id": "calculate"}]
            selected["outputs"]["y"]["binding"] = {"step": "calculate"}
            exact = components.freeze(selected, root)
            expanded = compiler.select_method(program, program.root, step, exact)
            self.assertIn(compiler.key(exact), expanded.components)
            (root / "run.py").write_text("def run(inputs,parameters): return 0\n")
            with self.assertRaisesRegex(ContractError, "fixed program"):
                compiler.select_method(program, program.root, step, components.freeze(selected, root))

    def test_original_call_keeps_proof_responsibility_when_checker_changes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, text in (("old.py", "return inputs['x'] >= 0"),
                               ("new.py", "return not inputs['x'] < 0")):
                (root / name).write_text("def check(inputs,parameters): " + text + "\n")
            original = authored("original")
            original["process"] = [{"id": "verify", "op": "run", "effect": "pure",
                "driver": {"kind": "python", "source": "old.py", "function": "check"},
                "inputs": {"x": {"input": "x"}}}]
            original["claims"] = [{"id": "checked", "relation": "nonnegative", "scope": "bench",
                                    "arguments": {"x": {"input": "x"}}, "checks": ["verify"]}]
            declaration = authored()
            declaration["components"] = {"original": original}
            declaration["dependencies"] = {"old": "#original"}
            step = {"id": "method", "op": "call", "effect": "pure", "inputs": {"x": {"input": "x"}},
                    "slot": {"contract": {"effect": "pure", "inputs": original["inputs"],
                        "outputs": original["outputs"], "claims": original["claims"],
                        "original": {"op": "call", "component": "old"}}}}
            declaration["process"] = [step]
            program = compiler.compile_component(declaration, directory=root)
            offered = deepcopy(original)
            offered["id"] = "new"
            offered["process"][0]["id"] = "independent-verify"
            offered["process"][0]["driver"]["source"] = "new.py"
            offered["claims"][0]["checks"] = ["independent-verify"]
            selected = components.freeze(offered, root)
            expanded = compiler.select_method(program, program.root, step, selected)
            self.assertIn(compiler.key(selected), expanded.components)
            offered["claims"][0]["checks"] = []
            with self.assertRaises(ContractError):
                compiler.select_method(program, program.root, step, components.freeze(offered, root))


if __name__ == "__main__":
    unittest.main()
