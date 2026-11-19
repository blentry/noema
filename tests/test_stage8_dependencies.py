from copy import deepcopy
import unittest

from kernal.autonomous_method import AutonomousResearchMethod
from kernal.methods import PlanningOperation
from kernal.planning import (
    SOURCE_ROLES, build_generation, fair_operation_order, missing_inputs,
    operation_record, relevant_operations, route_task_id, validate_generation,
)
from kernal.state import ResearchError


def operation(name, inputs=(), outputs=(), *, handles=("preparation",), branch="default"):
    return operation_record(
        "method", PlanningOperation(name, handles, inputs, outputs), interpretation_id=branch,
    )


def generation(records):
    return build_generation(
        {"id": "root", "revision": 1}, {"id": "state", "revision": 3}, records, generation=2,
    )


def by_id(plan):
    return {node["id"]: node for node in plan["nodes"]}


def inputs_of(nodes, task_id):
    group, = [nodes[ref] for ref in nodes[task_id]["depends_on"] if ref != "operationalize"]
    assert group["kind"] == "all_of"
    return {nodes[ref]["input_role"]: nodes[ref] for ref in group["members"]}


class DependencyGraphTests(unittest.TestCase):
    def test_backward_reachability_and_typed_alternatives(self):
        consumer = operation("assess", ("model", "protocol", "target"), handles=("candidate_generation",))
        producer = operation("train", ("data",), ("model",))
        read = operation("read", ("saved_recipe",), ("data",))
        replay = operation("replay", ("saved_recipe",), ("model",))
        other = operation("other", outputs=("unrequested",))
        # An obligation handler doesn't by itself supply a typed input.
        handler = operation("check", handles=("protocol",))
        records = [producer, other, consumer, replay, handler, read]
        expected = [producer, consumer, replay, read]
        self.assertEqual(relevant_operations(records, {"candidate_generation"}, SOURCE_ROLES), expected)
        self.assertEqual(relevant_operations(records, {"protocol"}, SOURCE_ROLES), [handler])
        self.assertEqual(relevant_operations(records, {"model"}, {"data", "saved_recipe"}), [producer, replay])
        self.assertEqual(relevant_operations(records, set(), SOURCE_ROLES), [])
        plan = generation(records)
        nodes = by_id(plan)
        self.assertEqual(nodes["candidate_generation"]["members"], [consumer["task_id"]])
        inputs = inputs_of(nodes, consumer["task_id"])
        self.assertEqual(inputs["target"]["kind"], "source")
        self.assertEqual(inputs["protocol"]["kind"], "open")
        self.assertEqual(inputs["model"]["kind"], "any_of")
        self.assertEqual(inputs["model"]["members"], [producer["task_id"], replay["task_id"]])
        self.assertEqual(inputs_of(nodes, producer["task_id"])["data"]["members"], [read["task_id"]])
        self.assertEqual(inputs_of(nodes, replay["task_id"]), inputs_of(nodes, read["task_id"]))
        self.assertNotIn(handler["task_id"], nodes)
        self.assertNotIn(other["task_id"], nodes)

    def test_available_roles_stop_search_and_compare_as_a_set(self):
        base = tuple(sorted(SOURCE_ROLES))
        consumer = operation("use", base + ("witness",), ("candidate",))
        producer = operation("extra", outputs=base)
        self.assertEqual(relevant_operations([producer, consumer], {"candidate_generation"}, SOURCE_ROLES),
                         [consumer])
        self.assertEqual(missing_inputs(consumer, SOURCE_ROLES), {"witness"})
        self.assertEqual(missing_inputs(consumer, {*base, "witness", "extra"}), set())
        self.assertEqual(missing_inputs(PlanningOperation("read", required_inputs=("sample",)), set()),
                         {"sample"})

    def test_builtin_compose_supplies_conditions(self):
        cap = AutonomousResearchMethod().describe()
        records = [operation_record(cap.method_id, op, cap.version) for op in cap.planning_operations]
        nodes = by_id(generation(records))
        compose = next(op for op in records if op["operation_id"] == "compose")
        conditions = next(op for op in records if op["operation_id"] == "conditions")
        self.assertIn("conditional_candidate", compose["produces"])
        self.assertEqual(inputs_of(nodes, conditions["task_id"])["conditional_candidate"]["members"],
                         [compose["task_id"]])

    def test_branches_cannot_supply_each_others_inputs(self):
        left, right = [operation("use", ("sample",), ("candidate",), branch=b) for b in ("left", "right")]
        producer = operation("sample", outputs=("sample",), branch="left")
        decoy = operation("sample", outputs=("unrequested",), branch="other")
        records = [left, right, producer, decoy]
        nodes = by_id(generation(records))
        self.assertEqual(inputs_of(nodes, left["task_id"])["sample"]["members"], [producer["task_id"]])
        self.assertEqual(inputs_of(nodes, right["task_id"])["sample"]["kind"], "open")
        blank, = nodes["candidate_generation:other"]["members"]
        self.assertEqual(nodes[blank]["kind"], "open")
        self.assertNotIn(decoy["task_id"], nodes)
        with self.assertRaisesRegex(ResearchError, "one interpretation"):
            relevant_operations(records, {"candidate_generation"}, SOURCE_ROLES)

    def test_missing_candidate_demand_is_open(self):
        nodes = by_id(generation([]))
        need, = nodes["candidate_generation"]["members"]
        self.assertEqual(nodes[need]["kind"], "open")
        self.assertEqual(nodes[need]["obligation"], "candidate_generation")
        self.assertIn("root_acceptance", nodes["root_goal"]["members"])

    def test_cycles_without_an_exit_leave_the_consumers_input_open(self):
        use = operation("use", ("a",), ("candidate",))
        loop = operation("self", ("a",), ("a",))
        ab = operation("ab", ("a",), ("b",))
        ba = operation("ba", ("b",), ("a",))
        for cyclic in ([loop], [ab, ba], [ba, loop, ab]):
            with self.subTest(cyclic=cyclic):
                nodes = by_id(generation([use, *cyclic]))
                self.assertEqual(inputs_of(nodes, use["task_id"])["a"]["kind"], "open")
                self.assertEqual(relevant_operations([*cyclic, use], {"candidate_generation"}, SOURCE_ROLES),
                                 [use])

    def test_cycle_pruning_preserves_both_acyclic_directions_and_their_exits(self):
        use = operation("use", ("a", "b"), ("candidate",))
        ab = operation("ab", ("a",), ("b",))
        ba = operation("ba", ("b",), ("a",))
        seed_a = operation("seed_a", ("target",), ("a",))
        seed_b = operation("seed_b", ("target",), ("b",))
        records = [use, ab, ba, seed_a, seed_b]
        for registry in (records, records[::-1]):
            nodes = by_id(generation(registry))
            self.assertEqual(relevant_operations(registry, {"candidate_generation"}, SOURCE_ROLES), registry)
            roots = inputs_of(nodes, use["task_id"])
            for role, seed, recursive, needed, exit_op, reverse in (
                ("a", seed_a, ba, "b", seed_b, ab), ("b", seed_b, ab, "a", seed_a, ba),
            ):
                options = {nodes[ref]["task_id"]: ref for ref in roots[role]["members"]}
                self.assertEqual(options.keys(), {seed["task_id"], recursive["task_id"]})
                inner = inputs_of(nodes, options[recursive["task_id"]])[needed]
                inner_options = {nodes[ref]["task_id"]: ref for ref in inner["members"]}
                self.assertEqual(inner_options.keys(), {exit_op["task_id"], reverse["task_id"]})
                last = inputs_of(nodes, inner_options[reverse["task_id"]])[role]
                self.assertEqual(last["members"], [seed["task_id"]])
            self.assertFalse(any(node["kind"] == "open" for node in nodes.values()))

    def test_closed_dense_cycle_is_pruned_as_a_component(self):
        roles = tuple(f"r{i}" for i in range(40))
        cyclic = [operation("p" + role, roles, (role,)) for role in roles]
        use = operation("use", (roles[0],), ("candidate",))
        nodes = by_id(generation([*cyclic, use]))
        self.assertEqual(inputs_of(nodes, use["task_id"])[roles[0]]["kind"], "open")
        self.assertEqual([node["task_id"] for node in nodes.values() if "task_id" in node],
                         [use["task_id"]])

    def test_another_closed_cycle_cannot_supply_a_recursive_candidate(self):
        use = operation("use", ("c",), ("c", "candidate"))
        closed = operation("closed", ("d",), ("d", "c"))
        seed = operation("seed", ("target",), ("candidate",))
        nodes = by_id(generation([use, closed, seed]))
        self.assertEqual(inputs_of(nodes, use["task_id"])["c"]["kind"], "open")
        self.assertEqual(nodes["candidate_generation"]["members"], [use["task_id"], seed["task_id"]])
        self.assertNotIn(closed["task_id"], nodes)

    def test_diamond_chain_shares_subgraphs(self):
        records = [operation("use", ("r40",), ("candidate",))]
        for i in range(1, 41):
            for name in ("left", "right"):
                records.append(operation(name + str(i), (f"r{i - 1}",), (f"r{i}",)))
        plan = generation(records)
        self.assertEqual(len([n for n in plan["nodes"] if "task_id" in n]), len(records))
        self.assertLess(len(plan["nodes"]), 3 * len(records))

    def test_schema_checks_roles_structure_references_and_interpretations(self):
        use = operation("use", ("target", "sample"), ("candidate",))
        prep = operation("prep", outputs=("sample",))
        other = operation("other", outputs=("candidate",), branch="other")
        original = generation([use, prep, other])
        inputs = inputs_of(by_id(original), use["task_id"])
        for node_id, changes in (
            (inputs["sample"]["id"], {"members": [other["task_id"]]}),
            (inputs["sample"]["id"], {"members": [{}]}),
            (inputs["sample"]["id"], {"members": ["missing"]}),
            (inputs["sample"]["id"], {"members": [use["task_id"]]}),
            (inputs["target"]["id"], {"input_role": "undeclared"}),
            (inputs["target"]["id"], {"depends_on": ["operationalize"]}),
            (prep["task_id"], {"produces": ["unrelated"]}),
            (use["task_id"], {"required_inputs": ["target"]}),
            ("root_goal", {"members": ["operationalize"]}),
        ):
            with self.subTest(changes=changes), self.assertRaises(ResearchError):
                plan = deepcopy(original)
                by_id(plan)[node_id].update(changes)
                validate_generation(plan)
        for bad in ({"produces": "sample"}, {"required_inputs": [[]]}, {"handles_obligations": []}):
            with self.subTest(bad=bad), self.assertRaises(ResearchError):
                generation([{**prep, **bad}])

    def test_legacy_routes_rotate_by_latest_attempt_with_stable_ties(self):
        default = {"content": {"route_kind": "compose"}}
        named = {"content": {"route_kind": "compose", "interpretation_id": "blue"}}
        explicit = {"content": {"plan_task_id": "pinned"}}
        modern = operation("new")
        self.assertEqual(route_task_id(default), "autonomous-research@1:compose")
        self.assertEqual(route_task_id(named["content"]), "autonomous-research@1:compose#blue")
        self.assertEqual(route_task_id(explicit), "pinned")
        self.assertEqual(fair_operation_order([named, modern, default, explicit], [
            route_task_id(default), route_task_id(named), route_task_id(default),
        ]), [modern, explicit, named, default])
