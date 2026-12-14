"""The facts behind a result, not the name or final value, authorize automatic reuse."""

import unittest

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat

from noema import catalog, context, history, stages, workflow
from noema.graph_workspace import KIND, REGISTRY
from noema.knowledge import n
from tests.support.workflow import BLOB, EXEC, KNOWLEDGE, PLAN, PREFIX, chart, digest


def execution(*, plan_terms="", port_terms="", checked="amount", after="", limit=1000):
    code = b"def run(d, p): return {'amount': d['units'] * d['rate']}"
    db = chart(f'''
        :charge n:provides :Bill ; n:entry :compute ; n:requiresCheck :inspect ; n:outputPort :out .
        :out n:concept :Bill ; n:portName "amount" ; n:valueType "integer" . {port_terms}
        :compute a n:Bound ; n:source <{BLOB + digest(code)}> ; n:next :inspect .
        :inspect a n:Check ; n:guardKey "{checked}" ; n:equals {35 if checked == 'amount' else 5} ;
            n:next {':again' if after else ':done'} . {after}
        :done a n:Final .
    ''', header=plan_terms + '''
        :plan a n:Plan ; n:status n:ready ; n:usesGraph :goal ; n:goal :request ; n:goalGraph :goal .
        :start a n:Invoke ; n:invokes :charge ; n:next :done ;
            n:input [ n:portName "units" ; n:dataKey :units ], [ n:portName "rate" ; n:dataKey :rate ] ;
            n:output [ n:portName "amount" ; n:dataKey :price ] .
    ''')
    db.load(input=PREFIX + '''
        :goal {
            :request a n:Goal ; n:available :units, :rate ; n:availablePort :q, :r ;
                n:inputValues '{"urn:test:units":{"value":5,"source":"meter","parameter":false},"urn:test:rate":{"value":7,"source":"supplier","parameter":false}}'^^<http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON> .
            :q n:concept :units ; n:portName "units" . :r n:concept :rate ; n:portName "rate" .
        }
        :branch { :branch a n:Goal ; n:inherit true ; n:revises :goal . }
    ''', format=RdfFormat.TRIG)
    for iri, kind in [(PLAN, "plan"), ("urn:test:goal", "goal"), ("urn:test:branch", "goal")]:
        db.add(Quad(NamedNode(iri), KIND, Literal(kind), REGISTRY))
    workflow.run(db, PLAN, EXEC, load_blob=lambda _: code, max_steps=limit)
    return db


class HistoricalBranches(unittest.TestCase):
    def test_index_filters_inputs_and_output_concepts_before_opening_the_journal(self):
        db = execution()
        facts = context.for_plan(db, PLAN)
        facts["urn:test:rate"]["value"] = 10
        catalog.reset_metrics()
        self.assertEqual(history.candidates(db, "urn:test:branch", facts=facts, read=None,
                                           inactive=set()), {})
        self.assertEqual(list(history.records(db, read=None, concepts={"urn:test:other"}, inactive=set())), [])
        self.assertEqual(catalog.metrics()["history_reviews"], 0)
        (bill,) = history.records(db, read=None, concepts={"urn:test:Bill"}, inactive=set())
        self.assertEqual(bill["value"], 35)
        self.assertEqual(catalog.metrics()["history_reviews"], 1)

    def test_the_index_can_be_reconstructed_from_the_checked_return(self):
        db = execution()
        rows = history.index_rows(db, EXEC)
        self.assertEqual({q.predicate for q in rows}, {n("historyAnchor"), n("inputDependencies"), n("actualConcept")})
        self.assertTrue(all(q in db for q in rows))
        for quad in rows:
            db.remove(quad)
        self.assertEqual(history.index_rows(db, EXEC), rows)
        self.assertFalse(any(q in db for q in rows))
        db.extend(rows)
        self.assertEqual(len(list(history.records(db, read=None, inactive=set()))), 1)

    def test_citing_the_simulated_event_as_a_fact_does_not_change_its_origin(self):
        db = execution(plan_terms=":plan n:simulation true .")
        (bill,) = history.records(db, read=None, inactive=set())
        for source in (EXEC, bill["source_event"]):
            facts = {"amount": {"source": source}}
            with self.assertRaisesRegex(ValueError, "simulated"):
                history.check_sources(db, facts, False)
            history.check_sources(db, facts, True)

    def test_unmarked_or_outdated_run_cannot_qualify_as_a_checked_record(self):
        db = execution()
        run = NamedNode(EXEC)
        for prop in ("simulation", "rulesDigest"):
            (quad,) = db.quads_for_pattern(run, n(prop), None, run)
            db.remove(quad)
            self.assertFalse(list(history.records(db, read=None, inactive=set())))
            db.add(quad)
        self.assertTrue(list(history.records(db, read=None, inactive=set())))

    def test_simulated_information_cannot_supply_a_real_delivery_either(self):
        db = execution(plan_terms=":plan n:simulation true .")
        (bill,) = history.records(db, read=None, inactive=set())
        self.assertIsNone(bill["material"])
        with self.assertRaisesRegex(ValueError, "simulated"):
            history.check_mode(bill, False)

    def test_every_actual_input_including_its_contract_and_attribution_must_still_hold(self):
        db = execution()
        facts = context.for_plan(db, PLAN)
        def reusable(current):
            return history.candidates(db, "urn:test:branch", facts=current, read=None, inactive=set())

        chosen = reusable(facts)
        self.assertEqual(chosen["urn:test:price"]["value"], 35)
        self.assertEqual(chosen["urn:test:price"]["execution"], EXEC)
        key = "urn:test:rate"
        self.assertEqual(reusable({"urn:test:units": facts["urn:test:units"]}), {})
        for change in ({"source": "other"}, {"contract": "other"}, {"value": 7.0},
                       {"parameter": True}, {"value": 3}):
            with self.subTest(change=change):
                self.assertEqual(reusable(facts | {key: facts[key] | change}), {})

    def test_only_checks_on_the_returned_material_are_evidence(self):
        code = b"def run(d, p): return {'amount': d['units'] * d['rate']}"
        for db in [execution(checked="units"), execution(after=f'''
                :again a n:Bound ; n:source <{BLOB + digest(code)}> ; n:next :done .''')]:
            self.assertTrue(workflow.run(db, PLAN, EXEC)["accepted"])
            self.assertEqual(list(history.records(db, read=None, inactive=set())), [])
        pending = execution(limit=4)
        self.assertEqual(list(history.records(pending, read=None, inactive=set())), [])
        self.assertTrue(workflow.run(pending, PLAN, EXEC)["accepted"])
        self.assertEqual(len(list(history.records(pending, read=None, inactive=set()))), 1)
        self.assertEqual(list(history.records(pending, read=None, inactive={PLAN})), [])

    def test_missing_evidence_cannot_be_replaced_with_the_global_judgment(self):
        db = execution()
        check, = db.quads_for_pattern(None, n("testedBinding"), None, NamedNode(EXEC))
        db.remove(check)
        self.assertEqual(list(history.records(db, read=None, inactive=set())), [])

    def test_condition_survives_renaming_and_never_qualifies_automatically(self):
        db = execution(plan_terms=':plan n:condition "pending approval" .')
        record, = history.records(db, read=None, inactive=set())
        self.assertEqual(record["conditions"], ["pending approval"])
        self.assertFalse(history.candidates(db, "urn:test:branch", read=None, inactive=set(),
                                            facts=context.for_plan(db, PLAN)))
        db.load(input=PREFIX + f'''
          :next {{ :next n:usesGraph <{KNOWLEDGE}>, :next-goal ; n:entry :stop ;
              n:goal :target ; n:goalGraph :next-goal ;
              n:resultBinding [ n:dataKey :saved ; n:concept :Bill ; n:actualConcept :Bill ] ;
              n:stageInput [ n:fromExecution :execution ; n:fromKey :price ; n:dataKey :saved ;
                 n:actualConcept :Bill ; n:portGraph <{KNOWLEDGE}> ; n:sourcePort :out ] .
              :stop a n:Final . }}
          :next-goal {{ :target a n:Goal ; n:requires :Bill . }}
        ''', format=RdfFormat.TRIG)
        data = stages.inputs(db, NamedNode("urn:test:next"), None, read=None, inactive=set())
        job = workflow.run(db, "urn:test:next", "urn:test:later", inputs=data)
        self.assertIsNone(job["accepted"])
        self.assertEqual(job["output_conditions"], {"urn:test:saved": ["pending approval"]})

    def test_a_simulated_intermediate_material_cannot_enter_a_real_branch(self):
        db = execution(plan_terms=':plan n:simulation true .',
                       port_terms=':out n:resource "exclusive" ; n:subjectInstance :invoice .')
        db.load(input=PREFIX + '''
            :branch { :branch n:available :Bill ; n:availablePort [ n:concept :Bill ;
                       n:portName "saved" ; n:fromExecution :execution ;
                       n:fromKey :price ] . }
        ''', format=RdfFormat.TRIG)
        with self.assertRaisesRegex(ValueError, "simulated material"):
            stages.context(db, "urn:test:branch", None, None, read=None, inactive=set())
