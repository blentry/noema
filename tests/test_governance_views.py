"""Governance queries distinguish component references, runs and distinct project uses."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kernal import governance_views, semantics
from kernal.contracts import validate
from kernal.discovery import discover
from kernal.store import Problem, Store, digest
from kernal.registration import prepare_component, publish_component, register_package
from kernal.vocabulary import Context

CATEGORY = "urn:view-test:category:"
TYPE = "urn:view-test:type:sample"


def category(name, *parents):
    return {"id": CATEGORY + name, "kind": "category", "label": name, "definition": name,
            "parents": [CATEGORY + p for p in parents]}


def vocabulary(terms, version="1.0.0", dependencies=()):
    return {"schema": "noema.package/3", "id": "urn:view-test:vocab", "version": version,
            "dependencies": list(dependencies), "vocabulary": {"terms": terms}}


class GovernanceViewsTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))
        self.addCleanup(self.store.close)
        self.vocab = register_package(self.store, vocabulary([
            category("mechanics"), category("chemistry"), category("measurement", "mechanics", "chemistry"),
            {"id": TYPE, "kind": "artifact_type", "label": "Sample", "definition": "A sample reading",
             "encoding": "json"},
        ]))
        self.source = self.store.blob(b"def run(inputs,parameters): return {'out': 1}")
        self.port = {"type": TYPE, "direction": "out", "name": "out"}
        self.post = {"check_ref": "urn:noema:check:output.present"}

    def publish(self, name, components=(), categories=(), alternate=False):
        if not components:
            impl = {"kind": "bound", "id": "first", "binding": {"type": "python", "function": "run"},
                    "executor_digest": self.source}
        else:
            from kernal.composition import pin

            impl = {"kind": "composite", "id": "assembly",
                    "children": [pin(self.store.get(ref), call_id, chosen)
                                 for call_id, ref, chosen in components],
                    "edges": [{"from": f"{components[0][0]}.out", "to": "$out.out", "reason": "unify"}]}
        draft = {
            "schema": "noema.component/3", "id": f"ncap://view.test/suite/{name}",
            "version": "1.0.0", "title": name, "summary": name, "status": "draft",
            "effects": ["pure"], "categories": list(categories), "vocabulary_refs": [self.vocab],
            "provenance": {"ref": self.source}, "license": "MIT",
            "interface": {"inputs": [], "outputs": [self.port]},
            "contract": {"pre": [], "post": [self.post]}, "realizations": [impl],
        }
        if alternate:
            draft["realizations"].append(dict(impl, id="second"))
        return publish_component(self.store, prepare_component(self.store, draft))

    def test_category_has_multiple_parents_and_does_not_grant_assignment(self):
        context = Context(self.store)
        self.assertEqual(context.category_ancestors([CATEGORY + "measurement"]),
                         {CATEGORY + "measurement", CATEGORY + "mechanics", CATEGORY + "chemistry"})
        self.assertFalse(context.relation(CATEGORY + "measurement", CATEGORY + "mechanics", "category"))
        with self.assertRaises(Problem):
            register_package(self.store, vocabulary([category("a", "b"), category("b", "a")], "2.0.0"))
        with self.assertRaises(Problem):
            register_package(self.store, vocabulary([category("a", "unknown")], "3.0.0"))
        with self.assertRaises(Problem):
            self.publish("bad", categories=[TYPE])
        component = self.publish("measurement", categories=[CATEGORY + "measurement"])
        snapshot = self.store.snapshot()
        with semantics.use(self.store, snapshot):
            page = discover(self.store, "list", {"category": CATEGORY + "mechanics"}, 3)
            self.assertEqual([c["ref"] for c in page["cards"]], [component])
            self.assertEqual(page["cards"][0]["qualification"]["package_refs"], [])
            self.assertEqual(page["cards"][0]["qualification"]["status"], "unqualified")
            page = discover(self.store, "list", {"category": CATEGORY + "chemistry", "qualified_only": True}, 3)
            self.assertEqual(page["cards"], [])
            page = discover(self.store, "describe", {"category": CATEGORY + "chemistry"}, 10)
            self.assertEqual(page["categories"][0]["id"], CATEGORY + "measurement")

    def test_lifecycle_and_recursive_impact_paths(self):
        shared = self.publish("shared", alternate=True)
        parent = self.publish("loop", [("instrument", shared, "first")])
        self.publish("other_implementation", [("instrument", shared, "second")])
        root = self.publish("lab", [("water", parent, "assembly"), ("run_again", parent, "assembly")])
        case = {"schema": "noema.package/3", "pins": [
            {"id": self.store.get(root)["id"], "version": "1.0.0", "digest": root}
        ]}
        package_ref = self.store.put(case)
        self.store.db.execute("INSERT INTO packages VALUES(?)", (package_ref,))
        old = self.store.snapshot()
        payload = {"component_ref": shared, "status": "withdrawn", "scope": {},
                   "reason": "Incorrect calibration."}
        with self.assertRaises(Problem):
            governance_views.lifecycle(self.store, dict(payload, evidence_refs=[digest("missing")]))
        self.assertEqual(self.store.status(self.store.get(shared)["id"], "1.0.0"), "published")
        event_ref = governance_views.lifecycle(self.store, payload)
        report = governance_views.impact(self.store, {"component_ref": shared, "realization_id": "first"})
        validate("protocol", {"action":"inspect", "projection":"impact", "result":report}, "response")
        validate("protocol", {
            "action": "inspect", "projection": "usage",
            "result": governance_views.usage(self.store, {"component_ref": shared}),
        }, "response")
        self.assertEqual([e["event_ref"] for e in report["events"]], [event_ref])
        self.assertEqual(report["events"][0]["previous_status"], "published")
        self.assertEqual(report["event_seq"], 1)
        self.assertNotEqual(old, report["registry_key"])
        self.assertEqual({tuple(p["path"]) for p in report["parents"]}, {
            ("instrument",), ("water", "instrument"), ("run_again", "instrument")})
        self.assertEqual({p["package_ref"] for p in report["packages"]}, {package_ref})
        self.assertEqual(report["reuse"]["package_count"], 0)
        self.assertEqual(report["reuse"]["affected_package_count"], 1)
        self.assertEqual(self.store.get(report["impact_ref"])["parents"], report["parents"])
        with self.assertRaises(Problem):
            governance_views.lifecycle(self.store, dict(payload, status="deprecated"))

    def test_impact_keeps_project_successes_separate_from_qualification_and_partial_work(self):
        shared = self.publish("instrument")
        parent = self.publish("system", [("sensor", shared, "first")])
        root = {
            "component_ref": parent, "realization_id": "assembly", "kind": "composite",
            "children": [{"call_id": "sensor", "component_ref": shared, "realization_id": "first",
                          "kind": "bound", "children": []}],
            "inputs": {},
        }
        goal_ref = self.store.put({
            "target": "Measure", "outputs": [self.port], "acceptance": [self.post],
            "vocabulary_refs": [self.vocab],
        })
        jref = self.store.put({"verified": True})
        for number, (purpose, status) in enumerate([
            ("normal", "succeeded"), ("normal", "succeeded"),
            ("qualification", "succeeded"), ("exploratory", "succeeded"),
            ("normal", "waiting"),
        ]):
            plan = self.store.put({
                "root": root, "goal_ref": goal_ref, "vocabulary_refs": [self.vocab],
                "project_material_refs": [], "purpose": purpose,
            })
            job = digest(["view-test-job", number])
            state = self.store.put({"status": status, "deliveries": {}})
            self.store.db.execute("INSERT OR IGNORE INTO frozen_plans VALUES(?)", (plan,))
            self.store.db.execute("INSERT INTO executions VALUES(?,?,?)", (job, plan, state))
            if status == "succeeded":
                record = self.store.put({
                    "status": status, "realization_id": "first",
                    "judgments": [{"verdict": "pass", "judgment_ref": jref}],
                })
                self.store.db.execute(
                    "INSERT INTO execution_events(job,step,event,ref) VALUES(?,?,?,?)",
                    (job, "root/sensor", "finished", record),
                )
        report = governance_views.impact(self.store, {"component_ref": shared})
        self.assertEqual(report["reuse"]["executed_calls"], 2)
        self.assertEqual(report["reuse"]["distinct_passed_uses"], 1)
        self.assertEqual(report["reuse"]["root_uses"], [])
        self.assertEqual(len(report["reuse"]["child_uses"]), 1)
        self.assertEqual(len(report["executions"]), 5)
        self.assertEqual(sum(len(p["unfinished_executions"]) for p in report["plans"]), 1)

    def test_use_keys_deduplicate_transport_titles_and_versions_but_keep_objects(self):
        def key(text, value, object_id, late):
            port = dict(self.port, subject={"instance": object_id})
            goal = {"target": text, "outputs": [port], "acceptance": [
                dict(self.post, min_grade=2, evidence_kind="test")], "vocabulary_refs": [self.vocab]}
            with semantics.use(self.store, self.store.snapshot()):
                material_ref = self.store.material(self.store.blob(str(value).encode()), port,
                                                   "application/json", [self.vocab])
            frozen = {"goal_ref": self.store.put(goal), "vocabulary_refs": [self.vocab],
                      "project_material_refs": [] if late else [material_ref], "root": {
                          "kind": "bound", "children": [],
                          "inputs": {} if late else {"input": material_ref}}}
            return governance_views.use_key(
                self.store, frozen, {"deliveries": {"input": material_ref} if late else {}}
            )

        ordinary = key("Find it", 2, "urn:test:one", False)
        self.assertEqual(ordinary, key("重新描述相同问题", 2, "urn:test:one", True))
        self.assertNotEqual(ordinary, key("Find it", 2, "urn:test:two", False))
        self.assertNotEqual(ordinary, key("Find it", 5, "urn:test:one", False))


if __name__ == "__main__":
    unittest.main()
