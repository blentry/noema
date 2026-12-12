"""Graph-level route tests."""

from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad, Store

from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri, n
from tests.support.vocabulary import reviewed_publish


class RouteTests(RouteFixture):
    def test_independent_implementation_revisions_select_pin_execute_and_retry(self):
        from noema import ontology
        from noema.graph_workspace import published

        goal = self.goal("n:requires :report")
        component_graph = self.load(
            "component-revision",
            """
            :promise n:scope :bench ; n:statement "Report" ; n:verificationMethod "Compare report" .
            :c a n:Component ; n:version "3" ; n:scope :bench ; n:claim :promise ; n:provides :report ;
               n:outputPort [n:concept :report ; n:portName "out" ; n:valueType "integer"; n:max 2] .
        """,
        )
        blobs = {}
        versions = []
        for v in (1, 2):
            raw = f"def run(inputs, parameters):\n    return {{'out': {v}}}\n".encode()
            ref = "sha256:" + sha256(raw).hexdigest()
            blobs[ref] = raw
            versions.append(
                self.load(
                    f"v{v}",
                    f"""
                :solver a n:Implementation ; n:implements :c ; n:componentGraph :component-revision ;
                        n:version "{v}" ; n:entry :work{v} ; n:requiresCheck :check{v} .
                :work{v} a n:Bound ; n:source <urn:noema:blob:{ref}> ; n:next :check{v} .
                :check{v} a n:Check ; n:guardKey "out" ; n:equals {v} ; n:next :done{v} .
                :done{v} a n:Final .
            """,
                )
            )
        available = [component_graph, *versions]
        registry = Store()
        ontology.load(registry)
        for g in [goal, *available]:
            quads = list(self.db.quads_for_pattern(None, None, None, g))
            kind = "goal" if g == goal else "knowledge"
            publication = reviewed_publish(registry, quads, kind)
            self.assertEqual(
                reviewed_publish(registry, quads, kind)["digest"], publication["digest"]
            )
        self.assertEqual(published(registry, "knowledge"), sorted(g.value for g in available))
        self.db = registry
        _, initial = propose(self.db, goal, available)
        self.assertEqual(initial["status"], "proposed")
        by_version = {c["steps"][0]["implementation_version"]: c for c in initial["candidates"]}
        self.assertEqual(set(by_version), {"1", "2"})
        for v, release in enumerate(versions, 1):
            opts = {"candidate": by_version[str(v)]["calls"], "semantic_basis": iri("basis").value}
            graph, ready = check_plan(self.db, goal, available, **opts)
            step = by_version[str(v)]["steps"][0]
            self.assertEqual(
                (
                    step["component"],
                    step["graph"],
                    step["implementation"],
                    step["implementation_graph"],
                ),
                tuple(x.value for x in (iri("c"), component_graph, iri("solver"), release)),
            )
            self.assertEqual(
                set(by_version[str(v)]["graphs"]),
                {goal.value, component_graph.value, release.value},
            )
            root = NamedNode(ready["plan_graph"])
            self.assertIn(Quad(root, n("semanticBasis"), iri("basis"), root), graph)
            self.assertTrue(any(q.predicate == n("resultBinding") for q in graph))
            self.db.extend(graph)
            outcome = run(self.db, root, iri(f"run-{v}"), load_blob=blobs.__getitem__)
            self.assertEqual(outcome["data"][iri("report").value], v)
            self.assertEqual(
                outcome, run(self.db, root, iri(f"run-{v}"), load_blob=blobs.__getitem__)
            )
            retry, retried = check_plan(self.db, goal, list(reversed(available)), **opts)
            self.assertEqual((set(retry), retried), (set(graph), ready))
        self.db.add(Quad(iri("g"), n("usesGraph"), versions[1], goal))
        _, pinned = propose(self.db, goal, available)
        self.assertEqual(pinned["status"], "proposed")
        self.assertEqual([c["id"] for c in pinned["candidates"]], [by_version["2"]["id"]])
        _, missing = propose(self.db, goal, versions)
        self.assertIn("missing_component_revision", {d["reason"] for d in missing["near_matches"]})

    def test_external_implementation_preserves_component_port_and_required_checks(self):
        goal = self.goal("n:requires :report ; n:scope :bench")
        component_graph = self.load(
            "component-revision",
            """
            :c a n:Component ; n:version "1"; n:scope :bench ; n:provides :report ; n:requiresCheck :ok ;
                n:outputPort [ n:concept :report ; n:portName "out" ;
                n:field [ n:pointer "/value" ; n:valueType "integer"; n:max 1 ] ] .
        """,
        )
        v1 = self.load(
            "v1",
            """
            :impl a n:Implementation ; n:implements :c ; n:componentGraph :component-revision ; n:version "1" ;
                  n:entry :ok ; n:scope :other .
            :ok a n:Check ; n:guardKey "valid" ; n:equals true ; n:next :end . :end a n:Final .
        """,
        )
        v2 = self.load(
            "v2",
            """
            :impl a n:Implementation ; n:implements :c ; n:componentGraph :component-revision ; n:version "2" ;
                  n:entry :done ; n:scope :bench .
            :done a n:Final .
        """,
        )
        _, rejected = propose(self.db, goal, [component_graph, v1, v2])
        self.assertEqual(rejected["status"], "blocked")
        self.assertTrue(
            {"unreachable_check", "implementation_scope_mismatch"}
            <= {d["reason"] for d in rejected["near_matches"]}
        )
        self.db.remove(Quad(iri("impl"), n("scope"), iri("other"), v1))
        self.db.add(Quad(iri("impl"), n("scope"), iri("bench"), v1))
        graph, ready = check_plan(
            self.db,
            goal,
            [component_graph, v1, v2],
            candidate=[
                call("c", "component-revision")
                | {"implementation": iri("impl").value, "implementation_graph": v1.value}
            ],
        )
        self.assertEqual(ready["status"], "ready")
        self.db.extend(graph)
        for value, expected in ((1, "completed"), (2, "rejected")):
            out = run(
                self.db,
                ready["plan_graph"],
                iri(f"typed{value}"),
                inputs={"valid": True, "out": {"value": value}},
            )
            self.assertEqual(out["status"], expected)

    def test_separate_entry_state_must_be_pinned_by_the_implementation(self):
        goal = self.goal("n:requires :answer ; n:usesGraph :code")
        component_graph = self.load(
            "component-revision", ':c a n:Component ; n:version "3" ; n:provides :answer .'
        )
        impl = self.load(
            "implementation",
            """
            :engine a :LocalSolver ; n:implements :c ; n:componentGraph :component-revision ;
                    n:version "1" ; n:entry :execute .
        """,
        )
        code = self.load("code", ":execute a n:Final .")
        graphs = [component_graph, impl, code]
        _, missing = propose(self.db, goal, graphs)
        self.assertEqual(missing["status"], "blocked")
        self.assertIn(
            "invalid_implementation_entry", {d["reason"] for d in missing["near_matches"]}
        )
        self.load("implementation", ":engine n:usesGraph :code .")
        _, ready = check_plan(
            self.db,
            goal,
            graphs,
            candidate=[
                call("c", "component-revision")
                | {"implementation": iri("engine").value, "implementation_graph": impl.value}
            ],
        )
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["candidates"][0]["steps"][0]["implementation_graph"], impl.value)

    def test_scoped_evidence_gates_planning_and_pins_the_witness(self):
        from noema.graph_workspace import KIND, REGISTRY, fingerprint

        raw = [b'{"x":1}', b'{ "x": 1 }']
        refs = ["sha256:" + sha256(b).hexdigest() for b in raw]
        context = """
            n:component :c ; n:componentGraph :release ; n:claim :claim ; n:target "realization" ;
            n:realization "python" ; n:axis "verification" ; n:evidenceKind "test"
        """
        goal = self.goal("n:requires :answer ; n:requiresEvidence :need")
        self.load(
            "goal",
            f"""
            :need {context} ; n:minGrade 2 ; n:scope :wanted .
            :wanted a n:FixedValueScope ; n:version "1" ; n:material :requested .
            :requested n:port :p ; n:mediaType "application/json" ; n:source <urn:noema:blob:{refs[0]}> .
        """,
        )
        release = self.load(
            "release",
            f"""
            :c a n:Component ; n:version "1" ; n:provides :answer ; n:entry :done .
            :done a n:Final . :p n:portName "sample" ; n:concept :sample .
            :tested a n:FixedValueScope ; n:version "1" ; n:material :fixed .
            :fixed n:port :p ; n:mediaType "application/json" ; n:source <urn:noema:blob:{refs[1]}> .
        """,
        )
        digest = fingerprint(self.db.quads_for_pattern(None, None, None, release))
        assessment = self.load(
            "assessment",
            f"""
            @prefix prov: <http://www.w3.org/ns/prov#> .
            :assessment a n:Assessment ; n:status "passed" ; n:claimJudgment :observed ;
                n:caseJudgment :outcome ; n:judgment :outcome, :observed ;
                n:execution :trial ; prov:used :trial ; n:usesGraph :release .
            :release n:graphDigest "{digest}" .
            :observed {context} ; n:version "1" ; n:implementation :c ; n:implementationGraph :release ; n:implementationVersion "1" ; n:scopeVersion "1" ; n:scope :tested ; n:verdict "pass" ;
                n:positive true ; n:grade 2 ; n:expectedOutcome "pass" .
            :observed a n:Judgment ; prov:wasGeneratedBy :assessment .
        """,
        )
        self.db.add(Quad(assessment, KIND, Literal("assessment"), REGISTRY))
        self.load(
            "trial",
            ':trial n:status "completed" ; n:executesPlan :trialPlan ; n:judgment :accepted . :accepted n:accepted true .',
        )
        self.db.add(
            Quad(
                assessment,
                n("graphDigest"),
                Literal(fingerprint(self.db.quads_for_pattern(None, None, None, assessment))),
                REGISTRY,
            )
        )
        load = dict(zip(refs, raw)).__getitem__
        for graphs, reader in [([release], load), ([release, assessment], None)]:
            graph, report = propose(self.db, goal, graphs, load_blob=reader, search_budget=1)
            self.assertEqual(report["status"], "unknown")
            self.assertIn("evidence_not_entailed", [r["reason"] for r in report["near_matches"]])
            self.assertEqual(report["evidence_decisions"][0]["scope"], iri("wanted").value)
            self.assertFalse(any(q.predicate == n("entry") for q in graph))
            self.assertTrue(any(q.predicate == n("limit") for q in graph))
        graph, report = check_plan(
            self.db, goal, [assessment, release], candidate=[call("c", "release")], load_blob=load
        )
        (decision,) = report["evidence_decisions"]
        self.assertEqual(
            (report["status"], decision["status"], decision["judgment"]),
            ("ready", "pass", iri("observed").value),
        )
        root = NamedNode(report["plan_graph"])
        (node,) = (
            q.object for q in graph if q.subject == root and q.predicate == n("evidenceDecision")
        )
        for predicate, value in [
            ("requirement", "need"),
            ("requirementGraph", "goal"),
            ("assessmentGraph", "assessment"),
            ("judgment", "observed"),
            ("scope", "wanted"),
        ]:
            self.assertIn(Quad(node, n(predicate), iri(value), root), graph)
        self.assertIn(Quad(root, n("evidenceGraph"), assessment, root), graph)
        self.assertFalse(self.db.contains_named_graph(root))
        retry, result = check_plan(
            self.db, goal, [release, assessment], candidate=[call("c", "release")], load_blob=load
        )
        self.assertEqual((set(retry), result), (set(graph), report))
        second = Quad(iri("g"), n("requiresEvidence"), iri("unproved"), goal)
        self.db.add(second)
        _, mixed = propose(self.db, goal, [release, assessment], load_blob=load)
        self.assertEqual(mixed["status"], "proposed")
        self.assertEqual({d["status"] for d in mixed["evidence_decisions"]}, {"pass", "unknown"})
        self.db.remove(second)
        self.db.add(Quad(iri("c"), n("version"), Literal("2"), release))
        _, changed = propose(self.db, goal, [release, assessment], load_blob=load)
        self.assertEqual(changed["status"], "unknown")

    def test_evidence_requirements_must_be_named(self):
        goal = self.goal('n:requires :answer ; n:requiresEvidence "not-a-reference"')
        with self.assertRaisesRegex(ValueError, "requiresEvidence"):
            propose(self.db, goal, [])

    def test_explicit_candidate_validation_and_feasibility_without_search(self):
        goal = self.goal("n:requires :result ; n:hardConstraint :safe")
        release = self.load(
            "lib", ":c a n:Component ; n:entry :e ; n:provides :result . :e a n:Final ."
        )
        candidate = [call("c", "lib")]
        for invalid in (
            None,
            {},
            [candidate[0] | {"entry": iri("fake").value}],
            [candidate[0] | {"implementation": iri("other").value}],
            [call("c", "lib") | {"graph": "relative"}],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                check_plan(self.db, goal, [release], candidate=invalid)
        _, blocked = check_plan(self.db, goal, [release], candidate=candidate)
        self.assertEqual(blocked["near_matches"][0]["reason"], "unproven_constraint")
        self.load("lib", ":c n:satisfies :safe .")
        _, ok = check_plan(self.db, goal, [release], candidate=candidate, search_budget=1)
        self.assertEqual(ok["status"], "ready")
        _, partial = check_plan(
            self.db, goal, [release], candidate=candidate, search_budget=1, optimality=True
        )
        self.assertEqual((partial["status"], partial["optimality_status"]), ("ready", "unknown"))
        _, dup = check_plan(self.db, goal, [release], candidate=candidate * 2)
        self.assertEqual(dup["status"], "ready")

    def test_check_in_another_nested_revision_is_unreachable(self):
        goal = self.goal("n:requires :answer ; n:requiresCheck :gate")
        outer = self.load(
            "outer",
            """
            :c a n:Component ; n:entry :call ; n:provides :answer ; n:usesGraph :v1, :v2 .
            :call a n:Invoke ; n:invokes :inner ; n:usesGraph :v1 ; n:next :outerEnd .
            :outerEnd a n:Final .""",
        )
        one = self.load("v1", ":inner n:entry :end . :end a n:Final .")
        two = self.load(
            "v2",
            ":inner n:entry :gate . :gate a n:Check ; n:next :otherEnd . :otherEnd a n:Final .",
        )
        _, result = check_plan(self.db, goal, [outer, one, two], candidate=[call("c", "outer")])
        self.assertEqual(result["status"], "blocked")
        self.assertIn("unreachable_check", {r["reason"] for r in result["near_matches"]})

    def test_versions_stay_in_their_own_graphs_and_explicit_pins_must_exist(self):
        goal = self.goal("n:requires :x ; n:hardConstraint :safe")
        first = self.load("v1", ":c a n:Component ; n:provides :x ; n:entry :old .")
        second = self.load(
            "v2",
            """:c a n:Component ; n:provides :x ; n:entry :new ;
            n:satisfies :safe ; n:usesGraph :support .""",
        )
        support = self.load("support", ":new a n:Final .")
        _, missing = propose(self.db, goal, [first, second])
        self.assertEqual(missing["status"], "blocked")
        graph, result = check_plan(
            self.db, goal, [first, second, support], candidate=[call("c", "v2")]
        )
        (candidate,) = result["candidates"]
        self.assertEqual(set(candidate["graphs"]), {goal.value, second.value, support.value})
        self.db.extend(graph)
        self.assertEqual(
            run(self.db, result["plan_graph"], iri("run"), inputs={iri("x").value: 1})["status"],
            "completed",
        )
