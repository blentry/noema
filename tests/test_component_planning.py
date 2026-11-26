"""Composition and bounded planning on independently versioned definitions."""

from copy import deepcopy
import unittest

from kernal.planner import PlanError, compatible, pin, plan, validate_component
from kernal.store import digest


def port(name, type_, direction, **facets):
    return {"name": name, "type": type_, "direction": direction, **facets}


def component(name, inputs, outputs, *, post="sample.result", realization=None):
    implementation = realization or {
        "kind": "bound",
        "id": "python",
        "binding": {"type": "python", "function": "run"},
        "executor_digest": digest("source"),
    }
    return {
        "schema": "noema.component/1",
        "id": "ncap://test.local/math/" + name,
        "version": "1.0.0",
        "title": name,
        "summary": name,
        "interface": {"inputs": inputs, "outputs": outputs},
        "contract": {"pre": [], "post": [{"check_ref": post}]},
        "provenance": {"ref": digest("source")},
        "license": "MIT",
        "effects": ["pure"],
        "status": "published",
        "realizations": [dict(implementation, checked_by=[digest("record")])],
    }


def catalog(*definitions):
    return {(c["id"], c["version"]): c for c in definitions}


def goal(output, check="sample.result"):
    return {
        "target": "Check result",
        "outputs": [output],
        "acceptance": [{"check_ref": check, "min_grade": 2, "evidence_kind": "test"}],
    }


def edge(source, target):
    return {"from": source, "to": target, "reason": "unify"}


class ComponentPlanning(unittest.TestCase):
    def setUp(self):
        self.input = port("value", "voltage", "in", unit="V", quantity_kind="potential")
        self.output = dict(self.input, direction="out")
        self.leaf = component("sample", [self.input], [self.output])
        self.wrapper = component(
            "model",
            [self.input],
            [self.output],
            realization={
                "kind": "composite",
                "id": "sequence",
                "children": [pin(self.leaf, "first"), pin(self.leaf, "second")],
                "edges": [
                    edge("$in.value", "first.value"),
                    edge("first.value", "second.value"),
                    edge("second.value", "$out.value"),
                ],
            },
        )
        self.catalog = catalog(self.leaf, self.wrapper)

    def test_three_levels_and_distinct_calls_to_same_version(self):
        outer = component(
            "outer",
            [self.input],
            [self.output],
            realization={
                "kind": "composite",
                "id": "root",
                "children": [pin(self.wrapper, "inner")],
                "edges": [edge("$in.value", "inner.value"), edge("inner.value", "$out.value")],
            },
        )
        validate_component(outer, self.catalog)
        report = plan(goal(self.output), self.catalog | catalog(outer), component=outer)
        (inner,) = report["root"]["children"]
        self.assertEqual(["first", "second"], [node["call_id"] for node in inner["children"]])
        self.assertEqual(report["gaps"][0]["port"], "value")

    def test_cycle_parent_guarantee_effect_and_pin_rejected(self):
        for reason in ("cycle", "contract", "effect", "digest", "missing", "duplicate"):
            with self.subTest(reason=reason):
                doc = deepcopy(self.wrapper)
                body = doc["realizations"][0]
                if reason == "cycle":
                    body["edges"][0]["from"] = "second.value"
                if reason == "contract":
                    doc["contract"]["post"][0]["check_ref"] = "stronger.claim"
                if reason == "effect":
                    doc["effects"] = []
                    self.leaf["effects"] = ["exec"]
                    body["children"] = [pin(self.leaf, "first"), pin(self.leaf, "second")]
                if reason == "digest":
                    body["children"][0]["contract_digest"] = digest("changed")
                if reason == "missing":
                    body["edges"].pop()
                if reason == "duplicate":
                    body["children"][1]["call_id"] = "first"
                try:
                    with self.assertRaises(PlanError):
                        validate_component(doc, self.catalog)
                finally:
                    self.leaf["effects"] = ["pure"]

    def test_parent_cannot_turn_assumptions_into_output_guarantees(self):
        self.wrapper["contract"]["pre"] = [{"check_ref": "unsupported"}]
        self.wrapper["contract"]["post"] = self.wrapper["contract"]["pre"]
        with self.assertRaisesRegex(PlanError, "unsupported"):
            validate_component(self.wrapper, self.catalog)

    def test_deprecation_allows_pins_withdrawal_blocks_nested_use(self):
        self.catalog[self.leaf["id"], "1.0.0"] = dict(self.leaf, status="deprecated")
        validate_component(self.wrapper, self.catalog)
        self.catalog[self.leaf["id"], "1.0.0"]["status"] = "withdrawn"
        report = plan(goal(self.output), self.catalog)
        self.assertEqual("environment", report["gaps"][0]["kind"])

    def test_planner_constructs_unregistered_chain(self):
        data = component(
            "voltage_source",
            [],
            [self.output],
            post="material.present",
            realization={
                "kind": "data",
                "id": "data",
                "source_revision": "1",
                "blob_ref": digest(4),
                "media_type": "application/json",
            },
        )
        final = component("meter", [self.input], [port("readout", "meter_reading", "out")])
        report = plan(goal(final["interface"]["outputs"][0]), catalog(data, final))
        self.assertEqual("planned", report["status"])
        self.assertEqual(report["root"]["kind"], "composite")
        (definition,) = report["definitions"]
        self.assertEqual(digest(definition), report["root"]["component_ref"])
        validate_component(definition, catalog(data, final))
        self.assertEqual([data["id"], final["id"]], [n["id"] for n in report["root"]["children"]])

    def test_combine_independent_outputs_into_one_checked_project_root(self):
        a = component("one", [], [port("x", "x", "out")], post="sample.x")
        b = component("two", [], [port("y", "y", "out")], post="sample.y")
        target = goal(a["interface"]["outputs"][0], "sample.x")
        target["outputs"].extend(b["interface"]["outputs"])
        target["acceptance"].append(dict(target["acceptance"][0], check_ref="sample.y"))
        report = plan(target, catalog(a, b))
        self.assertEqual("planned", report["status"])
        self.assertEqual([a["id"], b["id"]], [n["id"] for n in report["root"]["children"]])
        validate_component(report["definitions"][0], catalog(a, b))

    def test_full_scope_and_budget_have_distinct_results(self):
        unavailable = goal(port("report", "absent", "out"))
        self.assertEqual("missing_capability", plan(unavailable, self.catalog)["gaps"][0]["kind"])
        self.assertEqual(
            "unknown", plan(unavailable, self.catalog, budget={"expansions": 1})["status"]
        )

    def test_wrong_material_is_a_port_error(self):
        wrong = {"artifact_ref": digest(1), "port": dict(self.output, unit="mV")}
        r = plan(goal(self.output), self.catalog, {"value": wrong}, component=self.wrapper)
        self.assertEqual("interface_mismatch", r["gaps"][0]["kind"])

    def test_exact_ranges_units_and_resource_fanout(self):
        produced = dict(self.output, possible_output={"min": "1/10", "max": "1"})
        narrow = dict(self.input, tolerated_input={"min": "0.2", "max": "1"})
        wide = dict(self.input, tolerated_input={"min": "0.1", "max": "1"})
        self.assertFalse(compatible(produced, narrow))
        self.assertTrue(compatible(produced, wide))
        self.assertFalse(compatible(produced, dict(wide, unit="mV")))
        producer = component("produce", [], [dict(self.output, resource="consumable")])
        sink = component(
            "twice",
            [],
            [dict(self.output, name=n, resource="consumable") for n in ("one", "two")],
            realization={
                "kind": "composite",
                "id": "both",
                "children": [pin(producer, "s")],
                "edges": [edge("s.value", "$out.one"), edge("s.value", "$out.two")],
            },
        )
        with self.assertRaisesRegex(PlanError, "Multiple consumers"):
            validate_component(sink, catalog(producer))

    def test_ambiguous_upstream_sources_require_a_choice(self):
        producer_a = component("a", [], [self.output])
        producer_b = component("b", [], [self.output])
        result = port("report", "comparison", "out")
        consumer = component("assess", [self.input], [result])
        report = plan(goal(result), catalog(consumer, producer_a, producer_b))
        self.assertEqual("ambiguity", report["gaps"][0]["kind"])

    def test_scope_exhausted_input_interval_is_a_conflict_in_the_goal(self):
        impossible = dict(self.output, possible_output={"min": "20", "max": "0"})
        report = plan(goal(impossible), self.catalog)
        self.assertEqual("spec_conflict", report["gaps"][0]["kind"])

    def test_rule_suggests_typed_missing_subgoals_without_promising_combination(self):
        requested = goal(port("report", "velocity_report", "out"))
        subgoal = goal(port("calibration", "new_calibration", "out"))
        rule = {
            "goal_pattern": {
                "outputs": requested["outputs"],
                "acceptance": requested["acceptance"],
            },
            "subgoals": [{"goal": subgoal, "order": "seq"}],
        }
        report = plan(requested, {}, methods=[rule])
        self.assertEqual("blocked", report["status"])
        self.assertEqual(subgoal, report["gaps"][1]["subgoal"])

    def test_one_matching_realization_can_be_pinned(self):
        self.wrapper["realizations"].append(deepcopy(self.leaf["realizations"][0]))
        library = catalog(self.leaf, self.wrapper)
        library[self.leaf["id"], "1.0.0"] = dict(self.leaf, status="withdrawn")
        report = plan(goal(self.output), library, component=self.wrapper)
        self.assertEqual("python", report["root"]["realization_id"])
