"""Checked plans classify only their selected semantic premise closure."""

from noema.governance import unavailable_graphs
from noema.graph_workspace import open_workspace
from noema.ontology import modules
from noema.planning_scope import checked_semantic_scope
from noema.reasoning import classify
from tests.support.vocabulary import BASE, ProtocolCase, component, document


ONTOLOGY_GRAPHS = [module["graph"] for module in modules() if module.get("role") != "validation"]


class PlanningScopeTests(ProtocolCase):
    def test_a_pinned_dependency_does_not_request_its_own_call_inputs(self):
        dependency = self.publish(
            component("library", provides=":Other", properties=":library n:requires :Seed .")
        )["graph"]
        self.publish(component("report", properties=f":report n:usesGraph <{dependency}> ."))
        seed = self.publish(component("seed", provides=":Seed"))["graph"]
        response = self.result("propose", goal=self.goal())
        self.assertEqual(response["status"], "proposed")
        self.assertIn(dependency, response["semantic_check"]["pins"])
        self.assertNotIn(seed, response["semantic_check"]["source_graphs"])

    def test_unadopted_mapping_is_a_hint_even_for_an_explicit_candidate(self):
        solver = self.publish(component("sensor", provides=":Measurement"))["graph"]
        mapping = self.publish(document(BASE + "bridge", ":Measurement rdfs:subClassOf :Report ."))[
            "graph"
        ]
        goal = self.goal()
        call = {"component": BASE + "sensor", "graph": solver}
        for action, params in (("propose", {}), ("check-plan", {"candidate": [call]})):
            result = self.result(action, goal=goal, **params)
            self.assertEqual(result["candidates"], [])
            scope = result["semantic_check"]
            self.assertNotIn(mapping, scope["source_graphs"])
            self.assertEqual([o["graph"] for o in scope["mapping_opportunities"]], [mapping])
        trusted = self.goal(f"n:requires :Report ; n:adopt <{mapping}>", name="trusted")
        checked = self.checked(goal=trusted)
        self.assertEqual(checked["status"], "ready", checked)
        self.assertEqual([b["graph"] for b in checked["semantic_check"]["bridges"]], [mapping])

    def test_an_adopted_intersection_finds_a_provider_by_inference(self):
        taxonomy = self.publish(
            document(
                BASE + "definitions",
                """
            :schema a owl:Ontology . :Red a owl:Class . :Round a owl:Class .
            :Report a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (:Red :Round) ] .
        """,
            ),
            "ontology",
        )["graph"]
        solver = self.publish(
            component(
                "sensor",
                provides=":Measured",
                properties="""
            :Measured a owl:Class ; rdfs:subClassOf :Red, :Round .
        """,
            )
        )["graph"]
        checked = self.checked(goal=self.goal(), ontology_graphs=[taxonomy])
        self.assertEqual(checked["status"], "ready", checked)
        self.assertTrue({taxonomy, solver} <= set(checked["semantic_check"]["source_graphs"]))

    def test_broken_alternative_is_isolated_but_pin_and_submission_are_mandatory(self):
        bad = self.publish(component("bad", properties=":x a :A, :B . :A owl:disjointWith :B ."))[
            "graph"
        ]
        good = self.publish(component("good"))["graph"]
        goal = self.goal()
        response = self.result("propose", goal=goal)
        self.assertEqual(response["status"], "proposed", response)
        (candidate,) = response["candidates"]
        self.assertEqual(candidate["calls"][0]["graph"], good)
        self.assertEqual(response["semantic_check"]["conflicts"][0]["graphs"], [bad])
        self.assertNotIn(bad, response["semantic_check"]["source_graphs"])
        rejected = self.result(
            "check-plan", goal=goal, candidate=[{"component": BASE + "bad", "graph": bad}]
        )
        self.assertEqual(rejected["status"], "inconsistent")
        pinned = self.goal(f"n:requires :Report ; n:usesGraph <{bad}>", name="pinned")
        self.assertEqual(self.result("propose", goal=pinned)["status"], "inconsistent")

    def test_reverse_lookup_keeps_an_unrelated_inconsistency_outside_the_query(self):
        source = self.publish(component("source", provides=":Reading"))["graph"]
        report = self.publish(component("report", properties=":report n:requires :Reading ."))[
            "graph"
        ]
        unrelated = self.publish(
            component(
                "broken", provides=":Unused", properties=":x a :A, :B . :A owl:disjointWith :B ."
            )
        )["graph"]
        proposal = self.result("propose", goal=self.goal())
        self.assertEqual(proposal["status"], "proposed", proposal)
        scope = proposal["semantic_check"]
        self.assertTrue({source, report} <= set(scope["source_graphs"]))
        self.assertNotIn(unrelated, scope["source_graphs"])
        self.assertEqual(self.result("classify", graphs=[unrelated])["status"], "inconsistent")

    def test_withdrawing_losing_candidate_does_not_change_selected_scope(self):
        losing = self.publish(self.constant_component("losing", 1))["graph"]
        winning = self.publish(self.constant_component("winning", 2))["graph"]
        goal = self.goal()
        proposal = self.result(
            "propose",
            goal=goal,
            knowledge_graphs=[losing, winning],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        self.assertGreaterEqual(len(proposal["candidates"]), 2)
        selected = proposal["candidates"][0]
        selected_graph = selected["calls"][0]["graph"]
        losing_graph = next(graph for graph in (losing, winning) if graph != selected_graph)
        with open_workspace(self.project_workspace) as dataset:
            optimal_scope = checked_semantic_scope(
                dataset,
                goal,
                selected["calls"],
                knowledge_graph_iris=[losing, winning],
                ontology_graph_iris=ONTOLOGY_GRAPHS,
                optimality=True,
            )
            self.assertIn(losing_graph, optimal_scope.comparison_graphs)
        del dataset

        checked = self.result(
            "check-plan",
            goal=goal,
            candidate=selected["calls"],
            knowledge_graphs=[losing, winning],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        self.assertEqual(checked["status"], "ready", checked)
        plan = checked["plan_graph"]
        semantic_sources = set(checked["semantic_check"]["source_graphs"])
        self.assertIn(selected_graph, semantic_sources)
        self.assertNotIn(losing_graph, semantic_sources)

        self.result(
            "disposition",
            graph=losing_graph,
            state="withdrawn",
            reason="losing candidate retired",
            request=BASE + "withdraw-losing",
        )
        with open_workspace(self.project_workspace) as dataset:
            scope = checked_semantic_scope(
                dataset,
                goal,
                selected["calls"],
                knowledge_graph_iris=[losing, winning],
                ontology_graph_iris=ONTOLOGY_GRAPHS,
            )
            self.assertIn(selected_graph, scope.required_graphs)
            self.assertNotIn(losing_graph, scope.required_graphs)
            self.assertNotIn(losing_graph, scope.comparison_graphs)
            self.assertNotIn(selected_graph, unavailable_graphs(dataset))
            optimal_scope = checked_semantic_scope(
                dataset,
                goal,
                selected["calls"],
                knowledge_graph_iris=[losing, winning],
                ontology_graph_iris=ONTOLOGY_GRAPHS,
                optimality=True,
            )
            self.assertNotIn(losing_graph, optimal_scope.graphs)
        del dataset

        completed = self.result("run", plan=plan, execution=BASE + "run-after-loser-withdrawal")
        self.assertEqual(completed["status"], "completed")

        self.result(
            "disposition",
            graph=selected_graph,
            state="withdrawn",
            reason="selected candidate retired",
            request=BASE + "withdraw-selected",
        )
        with open_workspace(self.project_workspace) as dataset:
            scope = checked_semantic_scope(
                dataset,
                goal,
                selected["calls"],
                knowledge_graph_iris=[losing, winning],
                ontology_graph_iris=ONTOLOGY_GRAPHS,
            )
            self.assertIn(selected_graph, scope.required_graphs)
            self.assertIn(selected_graph, unavailable_graphs(dataset))
        del dataset
        self.assertIn(plan, self.result("impact", graph=selected_graph)["plans"])
        blocked = self.result(
            "check-plan",
            goal=goal,
            candidate=selected["calls"],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["near_matches"][0]["reason"], "unavailable_revision")

    def test_proposals_classify_explicit_model_graphs(self):
        component_graph = self.publish(self.constant_component("model-solver", 1))["graph"]
        goal = self.goal()
        (candidate,) = self.result(
            "propose",
            goal=goal,
            knowledge_graphs=[component_graph],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )["candidates"]
        model_graph = self.publish(
            document(
                BASE + "contradictory-proposal-model",
                ":thing a :A, :B . :A owl:disjointWith :B .",
            ),
            "model",
        )["graph"]

        proposal = self.result(
            "propose",
            goal=goal,
            knowledge_graphs=[component_graph, model_graph],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        self.assertEqual(proposal["status"], "inconsistent")
        self.assertIn(model_graph, proposal["semantic_check"]["source_graphs"])
        self.assertIn("candidates", proposal)
        self.assertIn("near_matches", proposal)

        checked = self.result(
            "check-plan",
            goal=goal,
            candidate=candidate["calls"],
            knowledge_graphs=[component_graph, model_graph],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        self.assertEqual(checked["status"], "inconsistent")
        self.assertEqual(checked["submitted_calls"], candidate["calls"])
        self.assertIn(model_graph, checked["semantic_check"]["source_graphs"])
        implicit = self.checked(goal=goal)
        self.assertEqual(implicit["status"], "ready")
        self.assertNotIn(model_graph, implicit["semantic_check"]["source_graphs"])

    def test_model_graph_is_in_checked_scope_and_can_make_classification_inconsistent(self):
        component_graph = self.publish(self.constant_component("solver", 1))["graph"]
        goal = self.goal()
        proposal = self.result(
            "propose",
            goal=goal,
            knowledge_graphs=[component_graph],
            ontology_graphs=ONTOLOGY_GRAPHS,
        )
        (candidate,) = proposal["candidates"]
        model_graph = self.publish(
            document(
                BASE + "contradictory-model",
                """
                :thing a :A, :B .
                :A owl:disjointWith :B .
                """,
            ),
            "model",
        )["graph"]
        with open_workspace(self.project_workspace) as dataset:
            scope = checked_semantic_scope(
                dataset,
                goal,
                candidate["calls"],
                knowledge_graph_iris=[component_graph, model_graph],
                ontology_graph_iris=ONTOLOGY_GRAPHS,
            )
            self.assertIn(model_graph, scope.required_graphs)
            result = classify(dataset, scope.graphs)
            self.assertEqual(result["status"], "inconsistent")
            self.assertIn(model_graph, result["source_graphs"])
        del dataset

    def test_checked_scope_keeps_axiom_graphs_used_for_typed_connections(self):
        taxonomy = BASE + "taxonomy"
        self.publish(
            document(
                taxonomy,
                """
                :taxonomy a owl:Ontology .
                :Specific a owl:Class ; rdfs:subClassOf :Report .
                :Report a owl:Class .
                """,
            ),
            "ontology",
        )
        component_graph = self.publish(
            document(
                BASE + "typed-solver",
                """
                :claim n:scope :bench ; n:statement "Supply a typed value" ; n:verificationMethod "Check the typed fixture" .
                :solver a n:Component ; n:version "1" ; n:scope :bench ;
                    n:claim :claim ; n:provides :Specific ; n:entry :entry ;
                    n:outputPort [ a n:Port ; n:portName "value" ; n:concept :Specific ] .
                :entry a n:Final .
                """,
            )
        )["graph"]
        goal_ports = self.publish(
            document(
                BASE + "goal-port-declarations",
                ':reportPort a n:Port ; n:portName "report" ; n:concept :Report .',
            )
        )["graph"]
        goal = self.goal(
            f"n:requires :Report ; n:requiredPort :reportPort ; n:usesGraph <{goal_ports}>"
        )
        ontology_scope = [*ONTOLOGY_GRAPHS, taxonomy]
        proposal = self.result(
            "propose",
            goal=goal,
            knowledge_graphs=[component_graph, goal_ports],
            ontology_graphs=ontology_scope,
        )
        self.assertEqual(proposal["status"], "proposed", proposal)
        (candidate,) = proposal["candidates"]
        checked = self.result(
            "check-plan",
            goal=goal,
            candidate=candidate["calls"],
            knowledge_graphs=[component_graph, goal_ports],
            ontology_graphs=ontology_scope,
        )
        self.assertEqual(checked["status"], "ready", checked)
        self.assertIn(taxonomy, checked["semantic_check"]["source_graphs"])
        output = checked["candidates"][0]["outputs"][0]
        self.assertEqual(output["path"][0][-1], taxonomy)
