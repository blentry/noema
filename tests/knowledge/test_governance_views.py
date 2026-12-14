"""Each published revision and the plans that use it remain independently inspectable."""

from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from noema.governance import (
    disposition,
    impact,
    revoked_prerequisites,
    unavailable,
    unavailable_graphs,
)
from noema.graph_workspace import KIND, REGISTRY, jsonld, publish
from noema.rdf import NOEMA
from noema.workflow import run
from tests.support.vocabulary import BASE, ProtocolCase, component, document


class GovernanceViewsTests(ProtocolCase):
    def test_new_revision_preserves_old_plan_and_discovery_returns_both_pins(self):
        v1 = self.publish(self.constant_component("meter", 1))
        goal = self.goal()
        plan = self.checked(goal=goal)["plan_graph"]
        v2 = self.publish(self.constant_component("meter", 2, version="2"))
        self.assertNotEqual(v1["digest"], v2["digest"])
        cards = self.result("discover", output=BASE + "Report")["candidates"]
        self.assertEqual(
            {(c["graph"], tuple(c["version"])) for c in cards},
            {(v1["graph"], ("1",)), (v2["graph"], ("2",))},
        )
        self.assertEqual(len(self.result("propose", goal=goal)["candidates"]), 2)
        execution = self.result("run", plan=plan, execution=BASE + "run")
        self.assertEqual(
            (execution["status"], execution["data"][BASE + "Report"]), ("completed", 1)
        )
        self.assertTrue(self.ask(BASE + "run", f"?run n:usesGraph <{v1['graph']}> ."))
        self.assertFalse(self.ask(BASE + "run", f"?run n:usesGraph <{v2['graph']}> ."))
        duplicate = document(
            BASE + "duplicate",
            ":meter a n:Component ; n:scope :bench ; n:claim :claim ; n:version '1' .",
        )
        self.assertIn("error", self.request("publish", kind="knowledge", document=duplicate))
        self.assertNotIn(BASE + "duplicate", self.result("inspect")["graphs"])

        decision = {
            "graph": v1["graph"],
            "state": "withdrawn",
            "reason": "Uncertain calibration",
            "request": BASE + "withdraw-v1",
        }
        receipt = self.result("disposition", **decision)
        report = self.result("impact", graph=v1["graph"])
        self.assertEqual(report["events"], [receipt])
        self.assertIn(plan, report["plans"])
        self.assertEqual(report["executions"], [BASE + "run"])
        self.assertTrue(
            self.ask(BASE + "run", f"?run n:executesPlan <{plan}> ; n:status 'completed' .")
        )
        self.assertIn("error", self.request("run", plan=plan, execution=BASE + "fresh"))
        replacement = self.checked(goal=goal)
        self.assertEqual(replacement["status"], "ready")
        self.assertTrue(self.ask(replacement["plan_graph"], f"?plan n:usesGraph <{v2['graph']}> ."))
        self.result(
            "disposition",
            **{
                **decision,
                "state": "active",
                "reason": "Calibrated",
                "request": BASE + "restore-v1",
            },
        )
        self.assertEqual(self.result("disposition", **decision), receipt)
        fresh = self.result("run", plan=plan, execution=BASE + "fresh")
        self.assertEqual(fresh["data"][BASE + "Report"], 1)

    def test_publication_preview_reports_a_reusable_component_and_its_evidence(self):
        old = self.publish(
            component(
                "instrument",
                properties="""
            :instrument n:evidence :checked ; rdfs:label "Bench instrument" .
        """,
            )
        )
        proposed = component("alternative", properties=":alternative n:requires :Missing .")
        preview = self.preview_admission(proposed)
        (card,) = preview["reuse_candidates"]
        self.assertEqual(
            (card["component"], card["graph"], card["evidence"]),
            (BASE + "instrument", old["graph"], [BASE + "checked"]),
        )
        self.assertEqual(card["witnesses"][0]["path"], [])
        self.assertIn(preview["graph"], self.result("inspect")["graphs"])

    def test_paused_execution_records_answer_then_requires_active_prerequisites(self):
        revision = self.publish(
            component(
                "meter",
                states="""
                    :meter-entry-1 a n:External ; n:resultKey :Report ; n:next :end ;
                        n:question "Read the meter" ; n:respondentRole "author" ;
                        n:acceptanceBasis "Instrument reading" ; n:onUnable "reject" ;
                        n:answerPort :reading .
                    :reading a n:Port ; n:portName "meter" ; n:concept :Report ; n:valueType "number" .
                    :end a n:Final .
                """,
            )
        )["graph"]
        plan = self.checked(goal=self.goal())["plan_graph"]
        job = {"plan": plan, "execution": BASE + "job"}
        waiting = self.result("run", **job)
        self.assertEqual(waiting["status"], "waiting")
        self.result(
            "disposition", graph=revision, state="withdrawn", reason="recall", request=BASE + "stop"
        )
        paused = self.result("resume", **job, answer={
            "request": waiting["request"], "value": 3, "respondent": BASE + "observer",
            "role": "author", "basis": "Local reading", "conditions": [],
        })
        self.assertEqual((paused["status"], paused["reason"]), ("recheck_required",) * 2)
        self.assertEqual(self.result("resume", **job)["status"], "recheck_required")
        self.assertTrue(self.ask(job["execution"], "?receipt a n:ActionReceipt ."))
        self.result(
            "disposition", graph=revision, state="active", reason="verified", request=BASE + "go"
        )
        finished = self.result("resume", **job)
        self.assertEqual((finished["status"], finished["data"][BASE + "Report"]), ("completed", 3))
        self.assertEqual(finished["actions_used"], waiting["actions_used"])


def release(db, name, pins=()):
    # All revisions deliberately share the stable identity :sensor.
    iri = BASE + name
    declarations = " ".join(f":sensor n:usesGraph <{pin}> ." for pin in pins)
    graph = document(
        iri,
        f"""
        :spec n:scope :lab ; n:statement "Sensor" ; n:verificationMethod "Compare readings" .
        :sensor a n:Component ; n:scope :lab ; n:claim :spec ; n:version "{name}" .
        {declarations}
    """,
    )
    return publish(db, jsonld(graph), "knowledge")["graph"]


def load(db, graph, body):
    db.load(
        input=f"@prefix n: <{NOEMA}> . @prefix : <{BASE}> . " + body,
        format=RdfFormat.TURTLE,
        to_graph=NamedNode(graph),
    )


class DispositionTests(unittest.TestCase):
    def test_partial_reuse_follows_selected_revisions_without_inheriting_other_failures(self):
        db = Store()
        kept, lost = release(db, "kept"), release(db, "lost")
        for name, kind, body in [
            ("initial", "plan", ":initial a n:Plan ; n:usesGraph :kept, :lost ."),
            ("old", None, ":old a n:WorkflowRun ; n:executesPlan :initial ."),
            ("question", "goal", ":port n:fromExecution :old ; n:fromKey :reading ."),
            ("later", "plan", """:later a n:Plan ; n:goalGraph :question ;
                n:stageInput [ n:fromExecution :old ; n:fromKey :reading ; n:usesGraph :kept ] ."""),
            ("proof", "plan", """:proof a n:Plan ;
                n:proofSource [ n:fromExecution :old ; n:usesGraph :kept ] ."""),
            ("whole", "plan", ":whole a n:Plan ; n:stageInput [ n:fromExecution :old ] ."),
            ("receipt", None, ":receipt a n:Receipt ; n:usesGraph :old, :later, :proof ."),
        ]:
            load(db, BASE + name, body)
            if kind:
                db.add(Quad(NamedNode(BASE + name), KIND, Literal(kind), REGISTRY))
        disposition(db, lost, "withdrawn", "invalid", BASE + "remove-one")
        affected = unavailable_graphs(db)
        self.assertEqual(affected, {lost, *(BASE + k for k in ("initial", "old", "whole", "receipt"))})
        disposition(db, kept, "withdrawn", "invalid", BASE + "remove-two")
        self.assertTrue(impact(db, BASE + "question")["unavailable"])
        for plan in (BASE + "later", BASE + "proof"):
            self.assertEqual(revoked_prerequisites(db, plan), {kept})
            self.assertIn(plan, impact(db, kept)["plans"])

    def test_import_by_unique_ontology_identity_excludes_copied_headers(self):
        db = Store()
        source, importer = BASE + "observations-v1", BASE + "derived-units"
        header = ":observations a owl:Ontology ; owl:versionIRI :edition-one ."
        publish(db, jsonld(document(source, header)), "ontology")
        publish(
            db,
            jsonld(document(importer, ":units a owl:Ontology ; owl:imports :observations .")),
            "ontology",
        )
        db.extend(jsonld(document(BASE + "premises", header)))
        model = BASE + "model"
        publish(db, jsonld(document(model, f":model owl:imports <{importer}> .")), "model")
        paths = {importer: [source, importer], model: [source, importer, model]}
        self.assertEqual(impact(db, source)["paths"], paths)
        disposition(db, source, "withdrawn", "incorrect units", BASE + "recall")
        self.assertEqual(impact(db, source)["paths"], paths)
        self.assertEqual(unavailable(db), {source, importer, model})
        disposition(db, source, "active", "correction verified", BASE + "restore")
        self.assertEqual(unavailable(db), set())
        self.assertEqual(impact(db, source)["paths"], paths)
        publish(
            db,
            jsonld(document(BASE + "observations-v2", ":observations a owl:Ontology .")),
            "ontology",
        )
        self.assertEqual(impact(db, source)["paths"], {})
        self.assertEqual(impact(db, BASE + "observations-v2")["paths"], {})

    def test_selected_evidence_and_call_pins_exclude_unused_candidates_and_states(self):
        db = Store()
        plan, assessment, other = [BASE + name for name in ("plan", "assessment", "other")]
        for graph in (assessment, other):
            load(db, graph, f"<{graph}> a n:Assessment .")
            db.add(Quad(NamedNode(graph), KIND, Literal("assessment"), REGISTRY))
        part, impl, declaration, unused = [
            release(db, name) for name in ("part", "impl", "spec", "unused")
        ]
        load(
            db,
            plan,
            """
            :plan a n:Plan ; n:entry :start ; n:evidenceGraph :assessment ;
                n:selected :chosen ; n:candidate :chosen, :considered .
            :chosen n:usesGraph :spec .
            :considered n:usesGraph :unused ; n:evidenceGraph :other .
            :start a n:Step ; n:next :call .
            :call a n:Invoke ; n:usesGraph :part ; n:invokes :binding ; n:next :end .
            :binding a n:ImplementationBinding ; n:componentGraph :spec ; n:implementationGraph :impl .
            :end a n:Final .
            :unused-call a n:Invoke ; n:usesGraph :unused ; n:invokes :unused-callee .
        """,
        )
        db.add(Quad(NamedNode(plan), KIND, Literal("plan"), REGISTRY))
        for used in (assessment, part, impl, declaration):
            with self.subTest(used=used):
                self.assertEqual(impact(db, used)["plans"], [plan])
        for ignored in (other, unused):
            self.assertEqual(impact(db, ignored)["plans"], [])
            disposition(db, ignored, "withdrawn", "outdated", ignored + "/recall")
        self.assertNotIn(plan, unavailable(db))
        disposition(db, assessment, "unavailable", "checking", BASE + "review")
        self.assertIn(plan, unavailable(db))
        disposition(db, assessment, "active", "verified", BASE + "verified")
        self.assertNotIn(plan, unavailable(db))

    def test_stage_dependencies_cross_prior_execution_and_keep_journals(self):
        db = Store()
        root, stage, previous, prior_plan, plan, execution = [
            BASE + key for key in ("goal", "stage", "previous", "prior-plan", "plan", "execution")
        ]
        part = release(db, "part")
        for graph, kind, body in [
            (root, "goal", ":root a n:Goal ; n:requires :Report ."),
            (prior_plan, "plan", ":prior-plan a n:Plan ; n:usesGraph :part ."),
            (stage, "goal", ":stage-root a n:Goal ; n:requires :Report ."),
            (
                plan,
                "plan",
                """:plan a n:Plan ; n:goalGraph :stage ; n:rootGoalGraph :goal ;
                  n:previousExecution :previous ; n:previousStagePlan :prior-plan .""",
            ),
        ]:
            load(db, graph, body)
            db.add(Quad(NamedNode(graph), KIND, Literal(kind), REGISTRY))
        for job, source in [(previous, prior_plan), (execution, plan)]:
            load(
                db,
                job,
                f'<{job}> a n:WorkflowRun ; n:executesPlan <{source}> ; n:status "completed" .',
            )
        history = {
            g: set(db.quads_for_pattern(None, None, None, NamedNode(g)))
            for g in (previous, execution)
        }
        from_part = impact(db, part)
        self.assertEqual(from_part["paths"][execution], [part, prior_plan, plan, execution])
        self.assertIn({"dependency": previous, "user": plan}, from_part["edges"])
        self.assertEqual(impact(db, root)["paths"][execution], [root, plan, execution])
        disposition(db, part, "unavailable", "service", BASE + "service")
        disposition(db, root, "withdrawn", "correction", BASE + "correction")
        self.assertEqual(unavailable(db), {part, root, prior_plan, plan})
        self.assertEqual(unavailable_graphs(db), unavailable(db) | {previous, execution})
        self.assertEqual(revoked_prerequisites(db, execution), {part, root})
        disposition(db, root, "active", "corrected", BASE + "corrected")
        self.assertEqual(revoked_prerequisites(db, plan), {part})
        disposition(db, part, "active", "repaired", BASE + "repaired")
        self.assertEqual(revoked_prerequisites(db, execution), set())
        self.assertEqual(unavailable(db), set())
        for job, before in history.items():
            self.assertEqual(before, set(db.quads_for_pattern(None, None, None, NamedNode(job))))

    def test_request_replay_after_reactivation_and_database_reopen(self):
        with TemporaryDirectory() as directory:
            db = Store(directory)
            g = release(db, "r1")
            other = release(db, "r2")
            original = set(db.quads_for_pattern(None, None, None, NamedNode(g)))
            request = BASE + "req"
            reason = 'Misread "K" as "Cel".\nCheck calibration.'
            quads, first = disposition(db, NamedNode(g), "withdrawn", reason, request)
            event = NamedNode(first["event"])
            self.assertEqual({q.graph_name for q in quads}, {event})
            self.assertEqual(set(quads), set(db.quads_for_pattern(None, None, None, event)))
            self.assertIn(
                Quad(event, NamedNode(NOEMA + "request"), NamedNode(request), event), quads
            )
            self.assertIn(Quad(event, NamedNode(NOEMA + "reason"), Literal(reason), event), quads)
            self.assertEqual(first["sequence"], 1)
            self.assertEqual(unavailable(db), {g})
            _, active = disposition(db, g, "active", "Calibration verified", BASE + "restore")
            self.assertEqual(active["sequence"], 2)
            self.assertEqual(unavailable(db), set())
            size = len(db)
            del db
            db = Store(directory)
            again, replay = disposition(db, g, "withdrawn", reason, NamedNode(request))
            self.assertEqual((set(again), replay), (set(quads), first))
            for graph, state, why in [
                (g, "active", reason),
                (other, "withdrawn", reason),
                (g, "withdrawn", "another reason"),
            ]:
                with self.assertRaisesRegex(ValueError, "different arguments"):
                    disposition(db, graph, state, why, request)
            report = impact(db, g)
            self.assertEqual(report["events"], [first, active])
            self.assertEqual((report["state"], report["unavailable"]), ("active", False))
            self.assertEqual(original, set(db.quads_for_pattern(None, None, None, NamedNode(g))))
            self.assertEqual(len(db), size)
            del db

    def test_invalid_requests_leave_no_governance_facts(self):
        db = Store()
        g = release(db, "valid")
        ordinary = BASE + "unpublished"
        load(db, ordinary, ":unpublished n:state n:active .")
        size = len(db)
        for args in [
            (ordinary, "withdrawn", "bad", BASE + "1"),
            (BASE + "missing", "active", "ok", BASE + "2"),
            (g, "withdrawn", " ", BASE + "3"),
            (g, "bogus", "why", BASE + "4"),
            (g, "active", "why", "relative"),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                disposition(db, *args)
        self.assertEqual(len(db), size)
        self.assertEqual(impact(db, g)["events"], [])
        with self.assertRaisesRegex(ValueError, "Unknown graph"):
            impact(db, BASE + "missing")

    def test_overlapping_withdrawals_reverse_transitive_pins_across_a_cycle(self):
        db = Store()
        leaf, second = release(db, "leaf"), release(db, "second")
        left = release(db, "left", [leaf, BASE + "assembly"])
        right = release(db, "right", [leaf, second])
        assembly = release(db, "assembly", [left, right])
        another = release(db, "replacement")
        _, event = disposition(db, leaf, "unavailable", "repair", BASE + "req1")
        self.assertEqual(unavailable(db), {leaf, left, right, assembly})
        report = impact(db, leaf)
        self.assertEqual(report["events"], [event])
        self.assertEqual(set(report["publications"]), {left, right, assembly})
        self.assertNotIn(another, report["paths"])
        self.assertEqual(report["paths"][assembly], [leaf, left, assembly])
        self.assertEqual(
            {(e["dependency"], e["user"]) for e in report["edges"]},
            {(leaf, left), (leaf, right), (left, assembly), (right, assembly), (assembly, left)},
        )
        disposition(db, second, "withdrawn", "incorrect reference", BASE + "req2")
        disposition(db, leaf, "active", "repaired", BASE + "req3")
        self.assertEqual(unavailable(db), {second, right, assembly, left})
        self.assertEqual(
            (impact(db, left)["state"], impact(db, left)["unavailable"]), ("active", True)
        )
        disposition(db, second, "active", "corrected", BASE + "req4")
        self.assertEqual(unavailable(db), set())

    def test_real_executions_remain_inspectable_and_only_selected_pins_count(self):
        db = Store()
        part, alternative = release(db, "part"), release(db, "alternative")
        parent = release(db, "parent", [part])
        plan, check = BASE + "plan", BASE + "check"
        load(
            db,
            plan,
            f"""
            :plan a n:Plan ; n:usesGraph <{parent}> ; n:entry :check ; n:requiresCheck :check ;
                 n:candidate :chosen, :considered ; n:selected :chosen .
            :considered n:usesGraph <{alternative}> .
            :chosen n:usesGraph <{parent}> .
            :check a n:Check ; n:guardKey "ok" ; n:equals true ; n:next :end .
            :end a n:Final .
        """,
        )
        db.add(Quad(NamedNode(plan), KIND, Literal("plan"), REGISTRY))
        runs = {k: BASE + k for k in ("passed", "failed", "paused", "case")}
        for key, execution in runs.items():
            run(
                db,
                plan,
                execution,
                inputs={"ok": key != "failed"},
                max_steps=1 if key == "paused" else 10,
            )
        assessment = BASE + "assessment"
        load(
            db,
            assessment,
            f""":assessment a n:Assessment ; n:usesGraph <{parent}> ;
            <http://www.w3.org/ns/prov#used> <{runs["case"]}> .""",
        )
        db.add(Quad(NamedNode(assessment), KIND, Literal("assessment"), REGISTRY))
        historical = {
            g: set(db.quads_for_pattern(None, None, None, NamedNode(g)))
            for g in [plan, *runs.values(), assessment]
        }
        disposition(db, part, "withdrawn", "precision changed", BASE + "stop")
        self.assertEqual(unavailable(db), {part, parent, plan, assessment})
        report = impact(db, part)
        self.assertEqual(report["plans"], [plan])
        self.assertEqual(report["executions"], sorted(runs.values()))
        self.assertEqual(report["assessments"], [assessment])
        self.assertEqual(report["paths"][plan], [part, parent, plan])
        self.assertIn({"dependency": plan, "user": runs["passed"]}, report["edges"])
        usage = report["usage"]
        self.assertEqual(usage["by_status"], {"completed": 2, "rejected": 1, "limit": 1})
        self.assertEqual(usage["assessment_executions"], 1)
        self.assertEqual(usage["accepted_project_executions"], 1)
        details = {record["execution"]: record for record in usage["runs"]}
        self.assertTrue(details[runs["passed"]]["accepted"])
        self.assertFalse(details[runs["failed"]]["accepted"])
        self.assertIsNone(details[runs["paused"]]["accepted"])
        self.assertEqual(impact(db, alternative)["executions"], [])
        for g, before in historical.items():
            self.assertEqual(before, set(db.quads_for_pattern(None, None, None, NamedNode(g))))
        self.assertTrue(
            next(
                db.quads_for_pattern(
                    None, NamedNode(NOEMA + "state"), NamedNode(check), NamedNode(runs["passed"])
                ),
                None,
            )
        )

    def test_concurrent_requests_have_one_history_and_stable_receipts(self):
        db = Store()
        g = release(db, "concurrent")
        requests = [BASE + f"req{i}" for i in range(8)]

        def submit(request):
            return disposition(db, g, "unavailable", "calibration review", request)[1]

        with ThreadPoolExecutor(max_workers=6) as pool:
            receipts = list(pool.map(submit, requests + requests[::-1]))
        history = impact(db, g)["events"]
        self.assertEqual([r["sequence"] for r in history], list(range(1, 9)))
        self.assertEqual({r["request"] for r in history}, set(requests))
        self.assertEqual(receipts[:8], receipts[8:][::-1])

    def test_ontology_version_import_and_plan_semantic_basis_are_revision_specific(self):
        db = Store()
        first, second, importer = [BASE + k for k in ("ontology-v1", "ontology-v2", "extension")]
        for index, graph in enumerate((first, second), 1):
            doc = document(
                graph, f":calibration a owl:Ontology ; owl:versionIRI :release-{index} ."
            )
            publish(db, jsonld(doc), "ontology")
        publish(
            db,
            jsonld(document(importer, ":extension a owl:Ontology ; owl:imports :release-1 .")),
            "ontology",
        )
        result = BASE + "classification"
        load(db, result, ":classification a n:ReasoningResult ; n:usesGraph :extension .")
        plan = BASE + "plan"
        load(db, plan, ":plan a n:Plan ; n:semanticBasis :classification .")
        db.add(Quad(NamedNode(plan), KIND, Literal("plan"), REGISTRY))
        _, event = disposition(db, first, "withdrawn", "changed units", BASE + "withdraw")
        self.assertEqual(unavailable(db), {first, importer, plan})
        self.assertEqual(impact(db, second)["paths"], {})
        self.assertEqual(impact(db, first)["paths"][plan], [first, importer, result, plan])
        self.assertEqual(
            impact(db, plan)["blocked_by"],
            [
                {
                    "graph": first,
                    "event": event["event"],
                    "state": "withdrawn",
                    "path": [first, importer, result, plan],
                }
            ],
        )
