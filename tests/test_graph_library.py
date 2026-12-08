"""The release files, native port semantics and independent engineering case bindings."""

from hashlib import sha256
import json
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store, parse

from kernal.assessment import assess
from kernal.route import plan
from kernal_library.catalog import blobs, documents


N = "https://w3id.org/noema/"
BLOB = "urn:noema:blob:"
TYPE = NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")


def n(term):
    return NamedNode(N + term)


class GraphLibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = dict(blobs())
        cls.db = Store()
        for name, raw in documents():
            quads = list(parse(raw, format=RdfFormat.JSON_LD))
            graphs = {q.graph_name for q in quads}
            if graphs != {NamedNode(name)} or cls.db.contains_named_graph(NamedNode(name)):
                raise AssertionError(f"Duplicate or inconsistent release graph {name}")
            cls.db.extend(quads)

    def values(self, subject, predicate, graph):
        return {q.object for q in self.db.quads_for_pattern(subject, n(predicate), None, graph)}

    def one(self, subject, predicate, graph):
        (value,) = self.values(subject, predicate, graph)
        return value

    def subjects(self, kind):
        return self.db.quads_for_pattern(None, TYPE, n(kind), None)

    def test_release_inventory_and_resource_closure(self):
        components = list(self.subjects("Component"))
        self.assertEqual(len(components), 43)
        self.assertEqual(len(list(self.subjects("Vocabulary"))), 6)
        self.assertEqual(len(list(self.subjects("KnowledgePackage"))), 11)
        self.assertEqual(len(list(self.subjects("ResearchMethod"))), 2)
        self.assertEqual(len(list(self.subjects("Implementation"))), 2)
        cases = list(self.subjects("QualificationCase"))
        self.assertEqual(len(cases), 59)
        self.assertEqual(
            sum(
                self.one(c.subject, "expectedOutcome", c.graph_name) == Literal("reject")
                for c in cases
            ),
            7,
        )
        referenced = {
            q.object.value
            for q in self.db
            if isinstance(q.object, NamedNode) and q.object.value.startswith(BLOB)
        }
        self.assertEqual(set(self.files), referenced)
        for c in components:
            with self.subTest(component=c.subject):
                for kind in ("version", "contract", "scope"):
                    self.one(c.subject, kind, c.graph_name)
                if self.values(c.subject, "entry", c.graph_name):
                    self.one(c.subject, "entry", c.graph_name)
                else:
                    implementations = [
                        q
                        for q in self.db.quads_for_pattern(None, n("implements"), c.subject, None)
                        if self.one(q.subject, "componentGraph", q.graph_name) == c.graph_name
                    ]
                    self.assertTrue(implementations)
                    for impl in implementations:
                        self.one(impl.subject, "entry", impl.graph_name)
                self.assertTrue(self.values(c.subject, "requiresCheck", c.graph_name))
                evidence = self.values(c.subject, "evidence", c.graph_name)
                if Quad(c.subject, TYPE, n("ResearchMethod"), c.graph_name) not in self.db:
                    self.assertTrue(evidence)
                for direction, predicate in (("inputPort", "requires"), ("outputPort", "provides")):
                    concepts = {
                        self.one(p, "concept", c.graph_name)
                        for p in self.values(c.subject, direction, c.graph_name)
                    }
                    self.assertEqual(concepts, self.values(c.subject, predicate, c.graph_name))
                for case in evidence:
                    self.assertIn(Quad(case, TYPE, n("QualificationCase"), c.graph_name), self.db)

    def test_temperature_facets_and_rejected_fixture_remain_queryable(self):
        for component, role, wrong_role in [
            ("celsius_point_to_kelvin", "point", "difference"),
            ("celsius_difference_to_kelvin", "difference", "point"),
        ]:
            root = NamedNode("ncap://local.noema/transforms/" + component)
            graph = NamedNode(root.value + "/version/1.0.0")
            source = self.one(root, "inputPort", graph)
            output = self.one(root, "outputPort", graph)
            self.assertEqual(self.one(source, "unitCode", graph), Literal("Cel"))
            self.assertEqual(self.one(output, "unitCode", graph), Literal("K"))
            self.assertEqual(self.one(source, "role", graph), Literal(role))
            self.assertEqual(self.one(source, "subjectVariable", graph), Literal("object"))
            (negative,) = (
                c
                for c in self.values(root, "evidence", graph)
                if self.values(c, "rejectionStage", graph) == {Literal("plan")}
            )
            scope = self.one(negative, "scope", graph)
            material = self.one(scope, "material", graph)
            port = self.one(material, "port", graph)
            self.assertEqual(self.one(port, "role", graph), Literal(wrong_role))
            self.assertEqual(
                self.one(negative, "rejectionCode", graph), Literal("interface_mismatch")
            )

    def test_routing_the_distributed_port_rejections(self):
        releases = list(self.db.named_graphs())
        seen = 0
        for case in self.subjects("QualificationCase"):
            graph = case.graph_name
            if self.values(case.subject, "rejectionStage", graph) != {Literal("plan")}:
                continue
            root = self.one(case.subject, "component", graph)
            for example in self.values(root, "evidence", graph):
                if self.one(example, "target", graph) != self.one(case.subject, "target", graph):
                    continue
                scope = self.one(example, "scope", graph)
                allowed = self.one(example, "expectedOutcome", graph) == Literal("pass")
                data = Store()
                data.extend(self.db)
                goal = NamedNode(example.value + "/requested-goal")

                def add(s, p, o):
                    data.add(Quad(s, p, o, goal))

                add(goal, TYPE, n("Goal"))
                add(goal, n("usesGraph"), graph)
                add(goal, n("scope"), self.one(root, "scope", graph))
                add(goal, n("requiresCheck"), self.one(root, "requiresCheck", graph))
                for output in self.values(root, "provides", graph):
                    add(goal, n("requires"), output)
                for material in self.values(scope, "material", graph):
                    port = self.one(material, "port", graph)
                    add(goal, n("availablePort"), port)
                    add(goal, n("available"), self.one(port, "concept", graph))
                with self.subTest(case=example):
                    _, result = plan(data, goal, releases)
                    self.assertEqual(result["status"], "ready" if allowed else "blocked")
                    if not allowed:
                        seen += 1
                        self.assertIn(
                            "interface_mismatch", {r["reason"] for r in result["near_matches"]}
                        )
        self.assertEqual(seen, 4)

    def replay(self, db, case, files):
        def save(raw):
            ref = "sha256:" + sha256(raw).hexdigest()
            files[BLOB + ref] = raw
            return ref

        return assess(
            db,
            case,
            self.db.named_graphs(),
            load_blob=lambda ref: files[BLOB + ref],
            save_blob=save,
        )

    def test_four_engineering_assets_with_their_independent_cases(self):
        files = dict(self.files)
        db = Store()
        db.extend(self.db)
        for path in (
            "water/pump_shift_dispatch",
            "building_heating/solver",
            "wastewater_neutralization/solver",
            "led_thermal_design/solver",
        ):
            root = NamedNode("ncap://local.noema/" + path)
            (graph,) = (
                q.graph_name for q in self.db.quads_for_pattern(root, TYPE, n("Component"), None)
            )
            solver = self.one(self.one(root, "entry", graph), "source", graph)
            for case in self.values(root, "evidence", graph):
                with self.subTest(case=case):
                    checker = self.one(self.one(case, "checker", graph), "source", graph)
                    self.assertNotEqual(checker, solver)
                    result = self.replay(db, case, files)
                    self.assertEqual(result["status"], "passed")

    def test_changed_oracle_rejects_an_otherwise_successful_solver(self):
        # Use a private dataset to simulate authoring another release with a changed reference.
        db = Store()
        for _, raw in documents():
            db.extend(parse(raw, format=RdfFormat.JSON_LD))
        root = NamedNode("ncap://local.noema/water/pump_shift_dispatch")
        graph = NamedNode(root.value + "/version/1.0.2")
        case = NamedNode("urn:noema:package:water-pump-shift:version:1.0.2#case/original")
        oracle = self.one(case, "oracle", graph)
        source = self.one(oracle, "source", graph)
        data = json.loads(self.files[source.value])
        data["total_cost_yuan"] += 100
        raw = json.dumps(data).encode()
        iri = BLOB + "sha256:" + sha256(raw).hexdigest()
        for quad in list(db.quads_for_pattern(None, n("source"), source, graph)):
            db.remove(quad)
            db.add(Quad(quad.subject, quad.predicate, NamedNode(iri), graph))
        for quad in list(db.quads_for_pattern(oracle, n("byteLength"), None, graph)):
            db.remove(quad)
        db.add(Quad(oracle, n("byteLength"), Literal(len(raw)), graph))
        result = self.replay(db, case, self.files | {iri: raw})
        self.assertEqual(result["status"], "failed")
