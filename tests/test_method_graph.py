"""Plan the published refinement methods and exercise their gates with synthetic results."""

from copy import deepcopy
from hashlib import sha256
import json
from unittest.mock import patch
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from kernal import workflow
from kernal.graph_workspace import KIND, REGISTRY
from kernal.library_graph import discover
from kernal.route import plan
from kernal.workflow import BLOB, TYPE, n
from kernal_library.catalog import blobs, documents
from tests.vocabulary_fixtures import BASE, ProtocolCase, document


MECH = "ncap://local.noema/mechatronics/method/"
WATER = "ncap://local.noema/engineering/method/water_pump_shift_review"
FEEDBACK = MECH + "feedback_control_review"
CONTRACT = FEEDBACK + "/version/1.0.0"
PROGRAM = FEEDBACK + "/workflow/version/1.0.0"
MODELS = ("cartpole", "line_follower")
METHODS = (FEEDBACK, WATER)
T = "urn:noema:type:"
REVIEW = T + "reviewed_result"
HYDRAULICS = "sha256:7208ebce2a4a4bd37f025c0a0587d9a33b7d1ef8262dd8cfde2327cf47fd6e93"


def implementation(model):
    return FEEDBACK + "/implementation/" + model


def binding_graph(model):
    return implementation(model) + "/version/1.0.0"


class MethodGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Store()
        cls.releases = []
        for graph, raw in documents():
            name = NamedNode(graph)
            cls.catalog.load(input=raw, format=RdfFormat.JSON_LD)
            cls.catalog.add(Quad(name, KIND, Literal("knowledge"), REGISTRY))
            cls.releases.append(name)
        cls.files = dict(blobs())

    def setUp(self):
        self.db = Store()
        self.db.extend(self.catalog)

    def plan_goal(self, required, *, scope=None, available=(), uses=()):
        goal = NamedNode("urn:method-test:goal:" + str(len(self.db)))
        self.db.add(Quad(goal, TYPE, n("Goal"), goal))
        self.db.add(Quad(goal, n("requires"), NamedNode(required), goal))
        if scope:
            self.db.add(Quad(goal, n("scope"), NamedNode(scope), goal))
        for release in uses:
            self.db.add(Quad(goal, n("usesGraph"), NamedNode(release), goal))
        for i, concept in enumerate(available):
            port = NamedNode(goal.value + "/input/" + str(i))
            self.db.extend(
                [
                    Quad(goal, n("available"), NamedNode(concept), goal),
                    Quad(goal, n("availablePort"), port, goal),
                    Quad(port, n("concept"), NamedNode(concept), goal),
                    Quad(port, n("portName"), Literal("input" + str(i)), goal),
                    Quad(port, n("encoding"), Literal("json"), goal),
                ]
            )
        graph, result = plan(self.db, goal, self.releases)
        self.db.extend(graph)
        return result

    def execute(self, method, inputs, stub, label, *, model=None):
        scope = binding_graph(model) + "#scope" if model else method + "/scope"
        result = self.plan_goal(REVIEW, scope=scope, available=inputs)
        self.assertEqual(result["status"], "ready", result)
        self.assertEqual([s["component"] for s in result["candidates"][0]["steps"]], [method])
        if model:
            (candidate,) = result["candidates"]
            (step,) = candidate["steps"]
            self.assertEqual(
                (step["graph"], step["implementation"], step["implementation_graph"]),
                (CONTRACT, implementation(model), binding_graph(model)),
            )
            self.assertIn(PROGRAM, candidate["graphs"])
            for other in set(MODELS) - {model}:
                self.assertNotIn(binding_graph(other), candidate["graphs"])
                self.assertFalse(any("/" + other + "_" in graph for graph in candidate["graphs"]))
        real_call = workflow._call

        def call(state, data, load_blob, action_key):
            if state.kind == "Bound" or state.source == HYDRAULICS:
                return stub(state, data)
            return real_call(state, data, load_blob, action_key)

        with patch.object(workflow, "_call", call):
            return workflow.run(
                self.db,
                result["plan_graph"],
                "urn:method-test:" + label,
                inputs=inputs,
                load_blob=lambda ref: self.files[BLOB + ref],
            )

    def values(self, subject, predicate, graph):
        return {q.object for q in self.db.quads_for_pattern(subject, n(predicate), None, graph)}

    def test_discovery_separates_review_outputs_from_solving_and_scope_selects_one_method(self):
        cards = discover(self.db, output=REVIEW)["candidates"]
        self.assertEqual({c["component"] for c in cards}, set(METHODS))
        self.assertEqual(len(cards), 2)
        for card in cards:
            method = card["component"]
            revision = NamedNode(card["graph"])
            self.assertEqual(card["scope"], [method + "/scope"])
            self.assertIn(Quad(NamedNode(method), TYPE, n("ResearchMethod"), revision), self.db)
            self.assertEqual(card["provides"], [REVIEW])
            outputs = (
                ["water_pump_shift_report"] if method == WATER else [s + "_report" for s in MODELS]
            )
            for output in outputs:
                providers = discover(self.db, output=T + output)["candidates"]
                self.assertTrue(providers)
                self.assertFalse(set(METHODS) & {c["component"] for c in providers})
                ordinary = self.plan_goal(T + output, available=card["requires"])
                self.assertEqual(ordinary["status"], "ready", ordinary)
                self.assertFalse(
                    set(METHODS)
                    & {
                        step["component"]
                        for route in ordinary["candidates"]
                        for step in route["steps"]
                    }
                )
        ambiguous = self.plan_goal(REVIEW, available=[T + "sensor_calibration"])
        self.assertEqual(ambiguous["status"], "selection_required")
        self.assertEqual(
            {
                (c["steps"][0]["component"], c["steps"][0]["implementation_graph"])
                for c in ambiguous["candidates"]
            },
            {(FEEDBACK, binding_graph(model)) for model in MODELS},
        )

    def test_package_membership_pins_each_executable_method_release(self):
        for method in METHODS:
            root = NamedNode(method)
            types = list(self.db.quads_for_pattern(root, TYPE, n("ResearchMethod"), None))
            self.assertEqual(len(types), 1, method)
            release = types[0].graph_name
            members = list(self.db.quads_for_pattern(None, n("member"), root, None))
            self.assertTrue(members, method)
            for fact in members:
                self.assertIn(release, self.values(fact.subject, "usesGraph", fact.graph_name))
                self.assertIn(release, self.values(fact.graph_name, "usesGraph", fact.graph_name))
                if method == FEEDBACK:
                    bindings = {NamedNode(binding_graph(m)) for m in MODELS}
                    for header in (fact.subject, fact.graph_name):
                        self.assertIn(
                            NamedNode(PROGRAM), self.values(header, "usesGraph", fact.graph_name)
                        )
                        self.assertEqual(
                            self.values(header, "implementationGraph", fact.graph_name), bindings
                        )
                    # Importing the package into a goal must not merge alternative bindings.
                    for model in MODELS:
                        routed = self.plan_goal(
                            REVIEW,
                            scope=binding_graph(model) + "#scope",
                            available=[T + "sensor_calibration"],
                            uses=[fact.graph_name.value],
                        )
                        self.assertEqual(routed["status"], "ready")
                        (candidate,) = routed["candidates"]
                        self.assertEqual(
                            {g.value for g in bindings} & set(candidate["graphs"]),
                            {binding_graph(model)},
                        )

    def test_one_feedback_program_checks_ordered_refinements_for_both_models(self):
        flow, contract, method = map(NamedNode, (PROGRAM, CONTRACT, FEEDBACK))
        subgoals = sorted(
            self.values(method, "subgoal", contract),
            key=lambda s: int(next(iter(self.values(s, "position", flow))).value),
        )
        self.assertEqual(len(subgoals), 4)
        (goal,) = self.values(method, "goal", contract)
        expected_claims = [
            next(iter(self.values(s, "acceptance", flow))) for s in [*subgoals, goal]
        ]
        required = self.values(method, "requiresCheck", contract)
        self.assertEqual(len(required), 5)
        self.assertEqual(self.values(method, "entry", contract), set())
        self.assertEqual(
            {q.subject for q in self.db.quads_for_pattern(None, TYPE, n("Check"), flow)}, required
        )
        calls = {q.subject for q in self.db.quads_for_pattern(None, TYPE, n("Invoke"), flow)}
        self.assertEqual(len(calls), 4)
        for subject in MODELS:
            release = NamedNode(binding_graph(subject))
            chosen = NamedNode(implementation(subject))
            plant = NamedNode("ncap://local.noema/mechatronics/" + subject + "_plant/version/1.0.0")
            (fixture,) = self.values(NamedNode(plant.value + "#entry"), "source", plant)
            (scope,) = self.values(chosen, "scope", release)
            self.assertIn(
                Quad(
                    scope, NamedNode("http://www.w3.org/ns/prov#wasDerivedFrom"), fixture, release
                ),
                self.db,
            )
            self.assertEqual(self.values(chosen, "entry", release), {NamedNode(PROGRAM + "#plant")})
            self.assertEqual(
                {q.subject for q in self.db.quads_for_pattern(None, n("invokes"), None, release)},
                calls,
            )
            self.assertFalse(any(self.db.quads_for_pattern(None, n("invokes"), None, flow)))
            self.assertFalse(any(self.db.quads_for_pattern(None, n("next"), None, release)))
            self.assertEqual(
                {q.subject for q in self.db.quads_for_pattern(None, n("checker"), None, release)},
                set(expected_claims),
            )
            model_states = [[0] * (4 if subject == "cartpole" else 2) for _ in range(251)]

            def stub(state, data):
                if state.function == "run":
                    return {"sensor": {"sign": data["calibration"]["sign"]}}
                if state.function == "simulate":
                    self.assertEqual(data["model"]["subject"], subject)
                    self.assertEqual(data["sensor"], {"sign": 1})
                    return {"trace": {"subject": subject, "period_s": 0.02, "states": model_states}}
                self.assertEqual(state.function, "measure")
                self.assertEqual(data["trace"]["states"], model_states)
                return {
                    "report": {
                        "subject": subject,
                        "samples": 251,
                        "period_s": 0.02,
                        "late_peak_m": 0,
                        "late_peak_deg": 0,
                        "peak_travel_m": 0,
                    }
                }

            with self.subTest(model=subject):
                inputs = {T + "sensor_calibration": {"sign": 1}}
                passed = self.execute(FEEDBACK, inputs, stub, subject, model=subject)
                self.assertIs(passed["accepted"], True)
                self.assertEqual(passed["data"][REVIEW]["subject"], subject)
                execution = NamedNode(passed["execution"])
                all_events = self.values(execution, "event", execution)
                events = sorted(
                    all_events,
                    key=lambda e: int(next(iter(self.values(e, "sequence", execution))).value),
                )
                claims = [
                    claim
                    for event in events
                    for claim in self.values(event, "claim", execution)
                    if claim in expected_claims
                ]
                self.assertEqual(claims, expected_claims)
                visited = [next(iter(self.values(e, "state", execution))) for e in events]
                self.assertEqual(required, {s for s in visited if s in required})
                bad = self.execute(
                    FEEDBACK,
                    {T + "sensor_calibration": {"sign": 0}},
                    stub,
                    subject + "-bad",
                    model=subject,
                )
                self.assertEqual(bad["status"], "rejected")
                self.assertNotIn(REVIEW, bad["data"])

    def test_water_requires_an_independent_enumeration_bound_to_the_same_shift(self):
        problem = {"id": "synthetic shift"}
        reference = {
            "problem": problem,
            "enumeration": {
                "source": "synthetic independent enumeration",
                "candidate_schedule_count": 8,
                "feasible_schedule_count": 2,
                "total_cost_yuan": 6.0,
            },
        }

        def stub(state, data):
            if state.source == HYDRAULICS:
                return data["dispatch"]["problem"] == problem
            self.assertEqual(state.function, "solve")
            return {
                "dispatch": {
                    "problem": data["problem"],
                    "answer": {"status": "optimal", "total_cost_yuan": 6},
                    "search": {"candidate_schedule_count": 8, "feasible_schedule_count": 2},
                }
            }

        def review(ref, label):
            return self.execute(
                WATER,
                {T + "water_pump_shift_case": problem, T + "qualification_reference": ref},
                stub,
                label,
            )

        success = review(reference, "water")
        self.assertTrue(success["accepted"])
        self.assertEqual(success["data"][REVIEW]["problem"], problem)
        for field, value in [
            ("candidate_schedule_count", 7),
            ("feasible_schedule_count", 3),
            ("total_cost_yuan", 6.000002),
            ("source", ""),
        ]:
            with self.subTest(field=field):
                changed = deepcopy(reference)
                changed["enumeration"][field] = value
                result = review(changed, "water-" + field)
                self.assertEqual(result["status"], "rejected")
                self.assertNotIn(REVIEW, result["data"])
        for label, ref in [
            ("wrong-shift", {**reference, "problem": {"id": "another shift"}}),
            ("unbound", reference["enumeration"]),
        ]:
            self.assertFalse(review(ref, label)["accepted"])

    def test_water_archived_references_are_pinned_to_the_matching_published_problems(self):
        revision = NamedNode(WATER + "/version/1.1.0")
        checker = NamedNode(revision.value + "#checker/enumeration")
        (settings,) = self.values(checker, "parameters", revision)
        declared = json.loads(settings.value)["archivedReferences"]
        provenance = NamedNode("http://www.w3.org/ns/prov#wasDerivedFrom")
        claim = NamedNode(revision.value + "#claim/enumeration")
        cases = {q.object for q in self.db.quads_for_pattern(claim, provenance, None, revision)}
        solver = NamedNode("ncap://local.noema/water/pump_shift_dispatch/version/1.0.2")

        def value_hash(material):
            (source,) = self.values(material, "source", solver)
            value = json.loads(self.files[source.value])
            canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
            return sha256(canonical.encode()).hexdigest()

        expected = {}
        self.assertEqual(len(cases), 2)
        for case in cases:
            (scope,) = self.values(case, "scope", solver)
            (problem,) = self.values(scope, "material", solver)
            (oracle,) = self.values(case, "oracle", solver)
            expected[value_hash(oracle)] = value_hash(problem)
        self.assertEqual(declared, expected)


class NewFeedbackBindingTests(ProtocolCase):
    def test_publish_a_third_plant_then_plan_and_run_the_distributed_program(self):
        release = BASE + "pulse-binding/1"
        fixture = self.upload("pulse.json", b'{"samples":[2,4]}')
        solver = self.upload(
            "pulse.py",
            b"""
def sensor(values, parameters):
    return {"sensor": values["calibration"]["sign"]}

def simulate(values, parameters):
    return {"trace": [s * values["sensor"] for s in values["model"]["samples"]]}

def measure(values, parameters):
    return {"report": {"last": values["trace"][-1]}}
""",
        )
        checker = self.upload(
            "pulse_checks.py",
            b"""
def plant(values, parameters):
    return values["model"] == {"samples": [2, 4]}

def sensor(values, parameters):
    return values["sensor"] in (-1, 1)

def simulate(values, parameters):
    return values["trace"] in ([2, 4], [-2, -4])

def measure(values, parameters):
    return type(values["report"]["last"]) is int

def goal(values, parameters):
    return values["report"]["last"] == 4
""",
        )
        triples = [
            f"""
            :pulse a n:Implementation ; n:implements <{FEEDBACK}> ; n:componentGraph <{CONTRACT}> ;
                n:entry <{PROGRAM}#plant> ; n:version "1" ; n:scope :pulseScope ; n:usesGraph <{PROGRAM}> .
            :pulseScope a n:Scope, <{FEEDBACK}/scope> ; prov:wasDerivedFrom <{BLOB + fixture}> .
            :end a n:Final .
        """
        ]
        # Each callee implements only its fixture operation. The published program provides
        # every cross-stage edge, port mapping and gate, including the final report check.
        for stage, port, concept in (
            ("plant", "model", T + "feedback_model"),
            ("sensor", "sensor", T + "sensor_direction"),
            ("simulate", "trace", T + "trajectory"),
            ("measure", "report", BASE + "PulseReport"),
        ):
            triples.append(f"""
                <{PROGRAM}#{stage}> n:invokes :pulse-{stage} ; n:usesGraph <{release}> .
                :pulse-{stage} a n:Workflow ; n:entry :do-{stage} ; n:outputPort :out-{stage} .
                :out-{stage} a n:Port ; n:concept <{concept}> ; n:portName "{port}" ; n:direction "out" .
                <{PROGRAM}#refinement/{stage}> n:provides <{concept}> ; n:outputPort :out-{stage} .
            """)
            if stage == "plant":
                triples.append(f""":do-plant a n:Data ; n:source <{BLOB + fixture}> ;
                    n:mediaType "application/json" ; n:resultKey "model" ; n:next :end .""")
            else:
                triples.append(f""":do-{stage} a n:Bound ; n:source <{BLOB + solver}> ;
                    n:function "{stage}" ; n:next :end .""")
        triples.append(
            f"<{PROGRAM}#refinement/goal> n:provides :PulseReport ; n:outputPort :out-measure ."
        )
        for name in ("plant", "sensor", "simulate", "measure", "goal"):
            kind = "test" if name == "plant" else "simulation"
            triples.append(f"""
                <{PROGRAM}#claim/{name}> n:checker :criterion-{name} .
                :criterion-{name} a n:PythonChecker ; n:source <{BLOB + checker}> ;
                    n:function "{name}" ; n:evidenceKind "{kind}" .
            """)
        self.publish(document(release, "".join(triples)))
        cards = self.result("discover", output=REVIEW, query="feedback control")["candidates"]
        self.assertEqual([c["component"] for c in cards], [FEEDBACK])
        calibration = T + "sensor_calibration"
        goal = self.goal(
            f"n:requires <{REVIEW}> ; n:scope :pulseScope ; n:available <{calibration}>"
        )
        result = self.result("plan", goal=goal)
        self.assertEqual(result["status"], "ready", result)
        (candidate,) = result["candidates"]
        (step,) = candidate["steps"]
        self.assertEqual(
            (step["component"], step["graph"], step["implementation_graph"]),
            (FEEDBACK, CONTRACT, release),
        )
        self.assertIn(PROGRAM, candidate["graphs"])
        self.assertTrue({binding_graph(m) for m in MODELS}.isdisjoint(candidate["graphs"]))
        for sign, status in [(1, "completed"), (-1, "rejected")]:
            execution = BASE + "pulse-run/" + str(sign)
            run = self.result(
                "run",
                plan=result["plan_graph"],
                execution=execution,
                inputs={calibration: {"sign": sign}},
            )
            self.assertEqual(run["status"], status)
            if sign == 1:
                self.assertEqual(run["data"][REVIEW], {"last": 4})
            else:
                self.assertNotIn(REVIEW, run["data"])
            outcome = "pass" if sign == 1 else "fail"
            self.assertTrue(
                self.ask(
                    execution,
                    f"""?event n:state <{PROGRAM}#verify/goal> ;
                n:claim <{PROGRAM}#claim/goal> ; n:outcome "{outcome}" .""",
                )
            )
