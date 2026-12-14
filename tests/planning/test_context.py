"""A goal fixes facts, while a branch changes only the positions it names."""

from pyoxigraph import NamedNode, Quad, Store

from noema import context, goal
from noema.graph_workspace import jsonld, publish
from noema.knowledge import n
from noema.workflow import WorkflowError, run
from tests.support.vocabulary import BASE, PREFIXES, ProtocolCase, document
from tests.support.workflow import EXEC, PLAN, chart


class ContextTests(ProtocolCase):
    def test_questions_and_activities_can_stand_alone_and_survive_a_change(self):
        question = {
            "relation": BASE + "within",
            "arguments": {"x": BASE + "input"},
            "scope": BASE + "bench",
        }
        activity = {"component": BASE + "measure"}
        for field, item in (("decide", question), ("activities", activity)):
            with self.subTest(field=field):
                db = Store()
                first = goal.draft(db, goal=BASE + "original", **{field: [item]})
                old = publish(db, jsonld(first["document"]), "goal")["graph"]
                changed = dict(goal=BASE + "branch", revises=old, inherit=True)
                branch = goal.draft(
                    db, **changed, available=[{"concept": BASE + "input", "value": 3}]
                )
                self.assertEqual(
                    branch["document"]["@graph"][0][field], first["document"]["@graph"][0][field]
                )
                with self.assertRaisesRegex(ValueError, "requires"):
                    goal.draft(db, **changed, **{field: []})

    def test_assumption_conflict_is_local_and_keeps_both_sources(self):
        db = Store()
        limit, unrelated = BASE + "limit", BASE + "duration"
        a = {"name": limit, "source": "manual", "value": 1}
        b = {"name": limit, "source": "operator", "value": True}
        c = {"name": unrelated, "source": "experiment", "value": 1}
        original = goal.draft(
            db,
            goal=BASE + "basis",
            requires=[BASE + "report"],
            assumptions=[a, b, c],
            adopt=[BASE + "method"],
        )
        self.assertEqual(original["conflicts"], [{"name": limit, "assertions": [a, b]}])
        graph = publish(db, jsonld(original["document"]), "goal")["graph"]
        self.assertEqual(context.conflicts(db, graph), original["conflicts"])
        branch = goal.draft(
            db, goal=BASE + "resolve", revises=graph, inherit=True, assumptions=[a], adopt=[]
        )
        self.assertEqual(branch["conflicts"], [])
        self.assertEqual(branch["revision"]["changes"]["assumptions"]["removed"], [b])
        self.assertEqual(branch["revision"]["changes"]["adopt"]["removed"], [BASE + "method"])
        self.assertEqual(context.conflicts(db, graph), original["conflicts"])

    def test_parameters_are_open_only_within_their_declared_domain(self):
        db = Store()
        binding = {
            "concept": BASE + "rate",
            "valueType": "number",
            "parameter": True,
            "min": 0,
            "max": 1,
            "value": 0.5,
        }
        key, graph = binding["concept"], BASE + "range"
        draft = goal.draft(db, goal=graph, requires=[key], available=[binding])
        publish(db, jsonld(draft["document"]), "goal")
        plan = NamedNode(BASE + "plan")
        db.add(Quad(plan, n("goalGraph"), NamedNode(graph), plan))
        self.assertEqual(context.parameters(db, graph), {key})
        self.assertEqual(context.for_plan(db, plan), context.facts(db, graph))
        self.assertEqual(context.inputs(db, plan, None), {key: 0.5})
        for value in (0, 0.25, 1):
            self.assertEqual(context.inputs(db, plan, {key: value}), {key: value})
        for invalid in (True, None, "0", -0.01, 1.01):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, key):
                context.inputs(db, plan, {key: invalid})
        with self.assertRaisesRegex(ValueError, key):
            goal.draft(db, goal=graph, requires=[key], available=[binding | {"value": -1}])

    def test_execution_retries_keep_the_actual_parameter_not_its_default(self):
        graph, rate, fixed = BASE + "study", BASE + "rate", BASE + "fixed"
        db = chart(
            ":start a n:Final .",
            header=f"""
            :plan n:goal <{graph}>; n:goalGraph <{graph}>; n:usesGraph <{graph}> .""",
        )
        draft = goal.draft(
            db,
            goal=graph,
            requires=[fixed],
            available=[
                {"concept": fixed, "value": False},
                {"concept": rate, "value": 1, "parameter": True, "max": 10},
            ],
        )
        publish(db, jsonld(draft["document"]), "goal")
        with self.assertRaisesRegex(ValueError, fixed):
            run(db, PLAN, EXEC, inputs={fixed: 0})
        first = run(db, PLAN, EXEC, inputs={rate: 3})
        self.assertEqual(first["data"], {rate: 3, fixed: False})
        self.assertEqual(run(db, PLAN, EXEC), first)
        self.assertEqual(run(db, PLAN, EXEC, inputs={rate: 3}), first)
        with self.assertRaisesRegex(WorkflowError, "different initial inputs"):
            run(db, PLAN, EXEC, inputs={rate: 4})

    def test_an_unchanged_plan_cannot_silently_replace_a_fixed_fact(self):
        key = BASE + "tariff"
        draft = self.result(
            "draft-goal",
            goal=BASE + "today",
            requires=[key],
            available=[{"concept": key, "value": {"rate": 1, "period": [0, 6]}}],
        )
        goal = self.publish(draft["document"], "goal")["graph"]
        plan = self.result("check-plan", goal=goal, candidate=[])["plan_graph"]
        run = {"plan": plan, "execution": BASE + "bill"}
        rejected = self.request("run", **run, inputs={key: {"rate": True, "period": [0, 6]}})
        self.assertIn("error", rejected)
        self.assertIn(key, rejected["error"]["message"])
        result = self.result("run", **run)
        self.assertEqual(result["data"][key], {"rate": 1, "period": [0, 6]})
        retry = self.result("run", **run, inputs={key: {"period": [0, 6], "rate": 1}})
        self.assertEqual(retry["data"], result["data"])

    def test_branch_replaces_a_whole_value_without_losing_other_facts_or_bounds(self):
        db = Store()
        price, left, right = BASE + "Price", BASE + "dispatch", BASE + "settlement"
        original = goal.draft(
            db,
            goal=BASE + "initial",
            requires=[BASE + "Bill"],
            simulation=True,
            acceptance=[BASE + "balanced"],
            selection="pareto",
            minimize=[BASE + "cost"],
            available=[
                {"name": left, "concept": price, "value": [1, 2], "source": "meter"},
                {
                    "name": right,
                    "concept": price,
                    "value": {"rate": 1, "note": "old"},
                    "fields": [{"pointer": "/rate", "min": 0, "max": 2, "valueType": "number"}],
                },
            ],
        )
        before = publish(db, jsonld(original["document"]), "goal")["graph"]
        edit = {"goal": BASE + "new", "revises": before, "inherit": True}
        rate = {"concept": price, "name": right}
        with self.assertRaisesRegex(ValueError, "/rate"):
            goal.draft(db, **edit, available=[{**rate, "value": {"rate": 3}}])
        branch = goal.draft(db, **edit, available=[{**rate, "value": {"rate": 2}}])
        self.assertEqual(branch["inputs"], {left: [1, 2], right: {"rate": 2}})
        self.assertEqual(branch["revision"]["changed_inputs"], [right])
        after = publish(db, jsonld(branch["document"]), "goal")["graph"]
        self.assertEqual(context.values(db, before)[right], {"rate": 1, "note": "old"})
        self.assertEqual(context.facts(db, after)[left]["source"], "meter")
        self.assertEqual(context.facts(db, after)[right]["source"], after)
        self.assertTrue(
            db.query(
                """ASK { GRAPH <urn:test:protocol:new> {
            :new n:inherit true ; n:simulation true ; n:acceptance :balanced ;
                n:requires :Bill ; n:selection "pareto" ; n:minimize :cost . } }""",
                prefixes=PREFIXES,
            )
        )

    def test_changes_track_positions_even_without_new_concepts_or_values(self):
        db = Store()
        x, y, z = (BASE + name for name in ("x", "y", "z"))
        raw = {
            "name": x,
            "concept": BASE + "Reading",
            "value": 4,
            "role": "actual",
            "subjectInstance": BASE + "meter",
            "resourceState": BASE + "dry",
        }
        expected = {"name": y, "concept": BASE + "Report", "max": 5, "differentFromPort": z}
        first = goal.draft(
            db,
            goal=BASE + "original",
            available=[raw],
            requires=[expected, {"name": z, "concept": BASE + "Report"}],
        )
        before = publish(db, jsonld(first["document"]), "goal")["graph"]
        branch = dict(goal=BASE + "next", revises=before, inherit=True)
        for patch in (
            {"role": "limit"},
            {"resourceState": BASE + "wet"},
            {"max": 6},
            {"parameter": True},
            {"source": "other"},
        ):
            with self.subTest(patch=patch):
                report = goal.draft(db, **branch, available=[raw | patch])["revision"]
                self.assertEqual(report["changed_inputs"], [x])
        for patch in (
            {"requireActivity": True},
            {"sameSourceAs": z},
            {"max": 9},
            {"fields": [{"pointer": "/a", "role": "measured"}]},
        ):
            with self.subTest(patch=patch):
                report = goal.draft(db, **branch, requires=[expected | patch])["revision"]
                self.assertEqual(report["changed_requirements"], [y])
                self.assertEqual(report["changed_inputs"], [])
        removed = goal.draft(db, **branch, remove=[x, y])
        self.assertEqual(removed["inputs"], {})
        self.assertEqual(removed["revision"]["changes"]["requires"]["removed"], [y])
        with self.assertRaisesRegex(ValueError, "unknown"):
            goal.draft(db, **branch, remove=[BASE + "unknown"])

    def test_trace_only_is_independent_but_branch_keeps_hard_constraints(self):
        db = Store()
        graph = BASE + "old"
        doc = document(
            graph,
            """
            :project a n:Goal ; n:requires :Bill ; n:available :Price ; n:scope :test ;
                n:requiresCheck :verify ; n:hardConstraint [n:metric :expense ; n:max 25] .
        """,
        )
        publish(db, jsonld(doc), "goal")
        branch = goal.draft(db, goal=BASE + "version", revises=graph, inherit=True)
        self.assertEqual(branch["revision"]["changes"], {})
        self.assertEqual(branch["missing_values"], [BASE + "Price"])
        publish(db, jsonld(branch["document"]), "goal")
        self.assertTrue(
            db.query(
                """ASK { GRAPH :version { :version n:scope :test ;
            n:requiresCheck :verify ; n:hardConstraint [n:metric :expense ; n:max 25] . } }""",
                prefixes=PREFIXES,
            )
        )
        new = goal.draft(db, goal=BASE + "independent", revises=graph, requires=[BASE + "Bill"])
        self.assertEqual(new["missing_values"], [])
        self.assertIn("hardConstraint", new["revision"]["changes"])
        self.assertNotIn("inherit", new["document"]["@graph"][0])
