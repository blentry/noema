"""Position, science and occurrence identity must survive compilation and execution."""

from hashlib import sha256

from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri
from tests.support.vocabulary import BASE, ProtocolCase


class PositionTests(RouteFixture):
    def test_same_source_tracks_one_occurrence_not_just_one_revision(self):
        goal = self.goal('n:requires :Result')
        lib = self.load('lib', '''
            :source a n:Component ; n:provides :Reading, :Time ; n:entry :done .
            :both a n:Component ; n:requires :Reading, :Time ; n:provides :Result ;
                n:entry :done ; n:inputPort :r, :t .
            :r n:concept :Reading ; n:portName "r" ; n:sameSourceAs :t .
            :t n:concept :Time ; n:portName "t" . :done a n:Final .''')
        source, both = call('source', 'lib'), call('both', 'lib')
        first = source | {"outputs": {iri('Reading').value: iri('r1').value, iri('Time').value: iri('t1').value}}
        second = source | {"outputs": {iri('Reading').value: iri('r2').value, iri('Time').value: iri('t2').value}}
        for time, status in (("t1", "ready"), ("t2", "blocked")):
            last = both | {"inputs": {"r": iri("r1").value, "t": iri(time).value}}
            report = check_plan(self.db, goal, [lib], candidate=[first, second, last])[1]
            self.assertEqual(report['status'], status, report)

    def test_declared_reordering_reads_the_original_fields_simultaneously(self):
        goal = self.goal('''n:requires :Pair ; n:available :Pair ; n:availablePort :raw ; n:requiredPort :swap .
            :raw n:concept :Pair ; n:portName "pair" ; n:valueType "object" ;
               n:field [n:pointer "/x" ; n:role "width"], [n:pointer "/y" ; n:role "height"] .
            :swap n:concept :Pair ; n:portName "pair" ; n:valueType "object" ;
               n:field [n:pointer "/x" ; n:role "height" ; n:sourcePointer "/y"],
                       [n:pointer "/y" ; n:role "width" ; n:sourcePointer "/x"]''')
        graph, plan = check_plan(self.db, goal, [], candidate=[])
        self.assertEqual(plan["status"], "ready", plan)
        self.db.extend(graph)
        key = plan['candidates'][0]['outputs'][0]['mapped_key']
        result = run(self.db, plan['plan_graph'], iri('pair'), inputs={iri('Pair').value: {'x': 2, 'y': 5}})
        self.assertEqual(result['data'][key], {'x': 5, 'y': 2})

    def test_root_constraint_applies_to_each_stage_and_cumulative_spend(self):
        root = self.goal('''n:requires :result ; n:hardConstraint :tested,
            [ n:metric :expense ; n:max 10 ]''')
        stage = self.load("stage", ":s a n:Goal ; n:requires :partial .")
        lib = self.load("lib", '''
            :expense n:aggregate n:sum .
            :step a n:Component ; n:provides :partial ; n:entry :end ; :expense 6 .
            :end a n:Final .''')
        params = dict(candidate=[call("step", "lib")], stage={"root_goal": root.value})
        def checked():
            return check_plan(self.db, stage, [lib, root], **params)
        self.assertEqual(checked()[1]["status"], "blocked")
        self.load("lib", ":step n:satisfies :tested .")
        plan, result = checked()
        self.assertEqual(result["status"], "ready")
        self.db.extend(plan)
        params["stage"].update(previous_execution=iri("first").value, previous_stage_plan=result["plan_graph"])
        report = checked()[1]
        self.assertEqual(report["status"], "blocked")
        self.assertIn("constraint_violation", {r["reason"] for r in report["near_matches"]})

    def test_matching_a_pair_is_not_a_field_name_comparison(self):
        goal = self.goal('''n:requires :Report ; n:available :Quantity ; n:availablePort :a, :b .
            :a n:concept :Quantity ; n:dataKey :one ; n:portName "a" ; n:subjectInstance :first .
            :b n:concept :Quantity ; n:dataKey :two ; n:portName "b" ; n:subjectInstance :second''')
        lib = self.load("lib", '''
            :compare a n:Component ; n:requires :Quantity ; n:provides :Report ; n:entry :done ;
                n:inputPort :left, :right . :done a n:Final .
            :left n:concept :Quantity ; n:portName "l" ; n:differentFromPort :right .
            :right n:concept :Quantity ; n:portName "r" .''')
        _, p = propose(self.db, goal, [lib])
        self.assertEqual(len(p["candidates"]), 2)
        self.assertIsNone(p["selected"])
        for option in p["candidates"]:
            self.assertEqual(len(set(option["calls"][0]["inputs"].values())), 2)
            _, plan = check_plan(self.db, goal, [lib], candidate=option["calls"])
            self.assertEqual(plan["selected"], option["id"])

    def test_two_positions_and_one_exact_conversion(self):
        goal = self.goal('''n:requires :Power ; n:requiredPort :actual, :target ;
            n:available :Power ; n:availablePort :p, :q .
            :actual n:concept :Power ; n:portName "actual" ; n:dataKey :actual ; n:unitCode "W" ;
                n:role "injected" ; n:quantityKind :active .
            :target n:concept :Power ; n:portName "target" ; n:dataKey :target ; n:role "commanded" .
            :p n:concept :Power ; n:portName "p" ; n:dataKey :p ; n:valueType "number" ;
                n:unitCode "kW" ; n:role "injected" ; n:quantityKind :active .
            :q n:concept :Power ; n:portName "q" ; n:dataKey :q ; n:role "commanded"''')
        self.assertEqual(check_plan(self.db, goal, [], candidate=[])[1]["status"], "blocked")
        rules = self.load("units", '''
            :scale a n:ExactConversion ; n:fromUnit "kW" ; n:toUnit "W" ; n:quantityKind :active ;
                n:role "injected" ; n:multiplier 1000 .''')
        graph, result = check_plan(self.db, goal, [rules], candidate=[])
        self.assertEqual(result["status"], "ready", result)
        keys = {o["goal_key"]: o for o in result["candidates"][0]["outputs"]}
        self.assertEqual(keys[iri("target").value]["data_key"], iri("q").value)
        self.db.extend(graph)
        output = run(self.db, result["plan_graph"], iri("r"),
                     inputs={iri("p").value: 1.234, iri("q").value: 40})
        self.assertEqual(output["data"][keys[iri("actual").value]["mapped_key"]], 1234)

    def test_declared_report_view_carries_activity_and_checked_origin(self):
        goal = self.goal('''n:requires :Model ; n:requiredPort :wanted ; n:available :Model .
            :wanted n:concept :Model ; n:requireActivity true ; n:portName "fresh"''')
        self.assertEqual(check_plan(self.db, goal, [], candidate=[])[1]["status"], "blocked")
        code = b"def run(d,p): return {'report':{'value':{'model':42}}}"
        ref = "sha256:" + sha256(code).hexdigest()
        lib = self.load("lib", f'''
            :s a n:Component ; n:provides :Report, :Model ; n:entry :work ; n:outputPort :o, :v .
            :o n:concept :Report ; n:portName "report" .
            :v n:concept :Model ; n:portName "model" ; n:projectFrom :o ; n:pointer "/value/model" .
            :work a n:Bound ; n:source <urn:noema:blob:{ref}> ; n:next :ok . :ok a n:Final .''')
        graph, result = check_plan(self.db, goal, [lib], candidate=[call("s", "lib")])
        self.assertEqual(result["status"], "ready", result)
        self.db.extend(graph)
        out = run(self.db, result["plan_graph"], iri("test"), inputs={iri("Model").value: 1},
                  load_blob={ref: code}.__getitem__)
        self.assertEqual(out["data"][result["candidates"][0]["outputs"][0]["data_key"]], 42)

    def test_open_breakdown_reports_each_missing_position(self):
        goal = self.goal('n:requires :Report')
        lib = self.load("lib", '''
            :compare a n:Component ; n:requires :Cost ; n:provides :Report ; n:inputPort :left, :right .
            :left n:portName "left" ; n:concept :Cost . :right n:portName "right" ; n:concept :Cost .''')
        _, result = propose(self.db, goal, [lib])
        self.assertNotIn("entry", result)
        self.assertEqual({r["path"][-1] for r in result["positions"] if r["concept"] == iri("Cost").value},
                         {"left", "right"})


class ExtractionTests(ProtocolCase):
    def test_revised_goal_names_changed_inputs_without_adopting_an_old_selection(self):
        first = self.result('draft-goal', goal=BASE+'before', requires=[BASE+'Cost'],
                            available=[{'name': BASE+'rate', 'concept': BASE+'Price', 'value': 1}])
        before = self.publish(first['document'], 'goal')['graph']
        second = self.result('draft-goal', goal=BASE+'after', revises=before,
                             acceptance=[BASE+'minimum'], requires=[BASE+'Cost'],
                             available=[{'name': BASE+'rate', 'concept': BASE+'Price', 'value': 2}])
        change = second['revision']
        self.assertEqual(change['changed_inputs'], [BASE+'rate'])
        self.assertEqual(change['changes']['acceptance']['added'], [BASE+'minimum'])
        self.assertTrue(change['selection_requires_recheck'])
        self.assertNotIn('selection', second['document']['@graph'][0])

    def test_opening_one_step_recovers_an_independent_component(self):
        calls = []
        for name, before, after in (("first", "A", "B"), ("second", "B", "C")):
            source = self.upload("inc.py", b"def run(d,p): return {'y': d['x']+1}")
            spec = dict(component=BASE + name, version="1", scope="integers", promise="Increment",
                        verification="Compare the difference", inputs=[dict(name="x", concept=BASE+before, valueType="integer")],
                        outputs=[dict(name="y", concept=BASE+after, valueType="integer")],
                        execution=dict(mode="bound", function="run", source="urn:noema:blob:"+source))
            draft = self.result("draft-component", spec=spec)
            self.publish(draft["document"])
            calls.append({key: draft[key] for key in ("component", "graph")})
        old = self.result("draft-goal", goal=BASE+"old", requires=[BASE+"C"],
                          available=[{"concept":BASE+"A", "value":1}])
        plan = self.result("check-plan", goal=self.publish(old["document"], "goal")["graph"], candidate=calls)
        for i in (0, 1):
            key = BASE + ("A" if i == 0 else "B")
            draft = self.result("draft-component", from_plan=plan["plan_graph"], open_steps=list(range(i)))
            self.assertTrue(draft["recheck"])
            self.publish(draft["document"])
            goal = self.result("draft-goal", goal=BASE+"goal"+str(i), requires=[BASE+"C"],
                               available=[{"concept":key, "value":10}])
            checked = self.result("check-plan", goal=self.publish(goal["document"], "goal")["graph"],
                                  candidate=[{k:draft[k] for k in ("component", "graph")}])
            self.assertEqual(checked["status"], "ready", checked)
            result = self.result("run", plan=checked["plan_graph"], execution=BASE+"run"+str(i), inputs=goal["inputs"])
            self.assertEqual(result["data"][BASE+"C"], 12-i)
