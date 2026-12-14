"""Only checked, actually produced deliveries can leave an execution frame."""

from tests.support.vocabulary import BASE, ProtocolCase, document


class HistoricalDeliveries(ProtocolCase):
    def prepare(self, *, simulation=False):
        source = self.upload("meter.py", b"def run(d,p): return {'reading':d['raw']+1, 'scratch':73}")
        pack = self.upload("pack.py", b"def run(d,p): return {'report':{'number':d['local']}}")
        charge = self.upload("cost.py", b"def run(d,p): return {'bill':d['number']*d['rate']}")
        revision = BASE + "meter/v1"
        self.publish(document(revision, f'''
            :meter a n:Component ; n:version "1" ; n:scope :lab ; n:claim :accuracy ;
                n:entry :measure ; n:requiresCheck :inspect ; n:requires :Raw ; n:provides :Reading ;
                n:inputPort [ n:portName "raw" ; n:concept :Raw ] ;
                n:outputPort :out .
            :out n:concept :Reading ; n:portName "reading" ; n:valueType "integer" .
            :accuracy n:scope :lab ; n:statement "Reading" ; n:verificationMethod "Check value" .
            :measure a n:Bound ; n:source <urn:noema:blob:{source}> ; n:next :inspect .
            :inspect a n:Check ; n:guardKey "reading" ; n:equals 5 ; n:next :done .
            :capture a n:Component ; n:version "1" ; n:scope :lab ; n:claim :packing ;
                n:entry :nested ; n:requiresCheck :valid ; n:requires :Raw ; n:provides :Report, :Number ;
                n:inputPort [ n:concept :Raw ; n:portName "raw" ] ; n:outputPort :record, :view .
            :record n:concept :Report ; n:portName "report" ; n:valueType "object" .
            :view n:concept :Number ; n:portName "number" ; n:projectFrom :record ;
                n:pointer "/number" ; n:valueType "integer" .
            :packing n:scope :lab ; n:statement "Emit a report" ; n:verificationMethod "Check record" .
            :nested a n:Invoke ; n:invokes :meter ; n:next :pack ;
                n:input [ n:portName "raw" ; n:dataKey "raw" ] ;
                n:output [ n:portName "reading" ; n:dataKey "local" ] .
            :pack a n:Bound ; n:source <urn:noema:blob:{pack}> ; n:next :valid .
            :valid a n:Check ; n:guardKey "report" ; n:equals '{{"number":5}}'^^rdf:JSON ; n:next :done .
            :charge a n:Component ; n:version "1" ; n:scope :lab ; n:claim :pricing ;
                n:entry :cost ; n:requiresCheck :priced ; n:requires :Number, :Rate ; n:provides :Bill ;
                n:inputPort [ n:concept :Number ; n:portName "number" ; n:preferGiven true ],
                    [ n:concept :Rate ; n:portName "rate" ] ;
                n:outputPort [ n:concept :Bill ; n:portName "bill" ] .
            :pricing n:scope :lab ; n:statement "Compute bill" ; n:verificationMethod "Check charge" .
            :cost a n:Bound ; n:source <urn:noema:blob:{charge}> ; n:next :priced .
            :priced a n:Check ; n:guardKey "bill" ; n:equals 15 ; n:next :done .
            :done a n:Final .
        '''))
        goal = self.result("draft-goal", goal=BASE + "first", requires=[BASE + "Bill"],
                           simulation=simulation, available=[
                               {"concept": BASE + "Raw", "value": 4},
                               {"concept": BASE + "Rate", "value": 3}])
        checked = self.result("check-plan", goal=self.publish(goal["document"], "goal")["graph"],
                              candidate=[{"component": BASE + name, "graph": revision}
                                         for name in ("capture", "charge")])
        self.assertEqual(checked["status"], "ready", checked)
        return dict(plan=checked["plan_graph"], execution=BASE + "original", inputs=goal["inputs"])

    def history(self, name):
        return self.result("discover", output=BASE + name)["history"]

    def test_final_bill_does_not_hide_nested_result_or_checked_view(self):
        job = self.prepare()
        result = self.result("run", **job)
        self.assertTrue(result["accepted"], result)
        self.assertNotIn("local", result["data"])
        self.assertEqual(result["data"][BASE + "Bill"], 15)
        self.assertEqual(len(self.history("Reading")), 1)
        reading, = self.history("Reading")
        report, = self.history("Report")
        number, = self.history("Number")
        self.assertEqual(number["key"], BASE + "Number")
        self.assertEqual(report["source_event"], number["source_event"])
        self.assertNotEqual(reading["source_event"], report["source_event"])
        self.assertEqual(self.history("Raw"), [])
        self.assertEqual(self.history("scratch"), [])
        self.assertEqual(self.result("run", **job), result)
        self.assertEqual(self.history("Reading"), [reading])
        for row in (reading, report, number):
            self.assertEqual(row["execution"], job["execution"])
            self.assertEqual(row["judgment"], result["judgment"])
            self.assertTrue(self.ask(job["execution"], f'''
                <{row['source_event']}> n:returnedBy ?return ; n:returnedOutput [ n:artifact <{row['artifact']}> ] .
            '''))
        draft = self.result("draft-goal", goal=BASE + "next", requires=[BASE + "Reading"],
                            available=[dict(name=BASE + "saved", concept=reading["concept"],
                                            execution=reading["execution"], key=reading["key"])])
        plan = self.result("check-plan", goal=self.publish(draft["document"], "goal")["graph"],
                           candidate=[])
        self.assertEqual(plan["status"], "ready", plan)
        later = self.result("run", plan=plan["plan_graph"], execution=BASE + "later")
        self.assertEqual(later["data"], {BASE + "saved": 5})
        self.assertTrue(later["accepted"], later)
        self.assertEqual(self.history("Reading"), [reading])
        self.assertTrue(self.ask(later["execution"], f'''
            :later n:inherited [ n:dataKey "{BASE}saved" ; n:invocation <{reading['source_event']}> ;
                n:evidence <{reading['evidence'][0]}> ] .
            FILTER NOT EXISTS {{ ?e n:returnedBy ?return }}
        '''))
        again = self.result("check-plan", goal=self.goal("n:requires :Reading", name="again"),
                            previous_execution=later["execution"], candidate=[])
        final = self.result("run", plan=again["plan_graph"], execution=BASE + "last")
        self.assertTrue(final["accepted"], final)
        self.assertTrue(self.ask(final["execution"], f'''
            :last n:inherited [ n:fromExecution :original ; n:invocation <{reading['source_event']}> ] .
        '''))

    def test_mixed_output_cannot_borrow_a_sibling_positions_evidence(self):
        job = self.prepare()
        self.assertTrue(self.result("run", **job)["accepted"])
        bill = BASE + "Bill"
        draft = self.result("draft-goal", goal=BASE + "mixed", requires=[bill, BASE + "Extra"],
                            available=[dict(concept=bill, execution=job["execution"], key=bill),
                                       dict(concept=BASE + "Extra", value=15)])
        plan = self.result("check-plan", goal=self.publish(draft["document"], "goal")["graph"],
                           candidate=[])
        result = self.result("run", plan=plan["plan_graph"], execution=BASE + "mixed-run")
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["accepted"])

    def test_rate_change_reuses_reading_not_bill_and_a_later_tie_does_not_rebind(self):
        job = self.prepare(simulation=True)
        self.assertTrue(self.result("run", **job)["accepted"])
        number, = self.history("Number")
        bill, = self.history("Bill")
        self.assertEqual(set(number["dependencies"]), {BASE + "Raw"})
        self.assertEqual(set(bill["dependencies"]), {BASE + "Raw", BASE + "Rate"})
        self.assertTrue(number["simulation"])
        draft = self.result("draft-goal", goal=BASE + "changed", revises=BASE + "first",
                            inherit=True, available=[{"concept": BASE + "Rate", "value": 7}])
        goal = self.publish(draft["document"], "goal")["graph"]
        candidate = [{"component": BASE + "charge", "graph": BASE + "meter/v1"}]
        plan = self.result("check-plan", goal=goal, candidate=candidate)
        self.assertEqual(plan["status"], "ready", plan)
        self.assertTrue(self.ask(plan["plan_graph"], '''
            ?plan n:stageInput [ n:fromExecution :original ; n:fromKey :Number ] .
            FILTER NOT EXISTS { ?plan n:stageInput [ n:fromKey :Bill ] }
        '''))
        self.result("run", **(job | {"execution": BASE + "repeat"}))
        self.assertEqual(self.result("check-plan", goal=goal, candidate=candidate)["status"], "blocked")
        later = self.result("run", plan=plan["plan_graph"], execution=BASE + "later")
        self.assertEqual(later["data"]["bill"], 35)
        self.assertEqual(later["status"], "rejected")
        self.assertNotIn(later["execution"], {item["execution"] for item in self.history("Bill")})

    def test_new_supply_invalidates_only_the_default_and_its_consumers(self):
        job = self.prepare()
        self.assertTrue(self.result("run", **job)["accepted"])
        draft = self.result("draft-goal", goal=BASE + "given", revises=BASE + "first",
                            inherit=True, available=[{"name": BASE + "manual",
                                                      "concept": BASE + "Number", "value": 20}])
        goal = self.publish(draft["document"], "goal")["graph"]
        self.assertEqual(self.result("check-plan", goal=goal, candidate=[])["status"], "blocked")
        report = self.result("draft-goal", goal=BASE + "other", revises=goal,
                             inherit=True, requires=[BASE + "Report"], remove=[BASE + "Bill"])
        checked = self.result("check-plan", goal=self.publish(report["document"], "goal")["graph"],
                              candidate=[])
        self.assertEqual(checked["status"], "ready", checked)
        self.assertTrue(self.ask(checked["plan_graph"], '''
            ?plan n:stageInput [ n:fromKey :Report ] .
            FILTER NOT EXISTS { ?plan n:stageInput [ n:fromKey :Number ] }
        '''))
