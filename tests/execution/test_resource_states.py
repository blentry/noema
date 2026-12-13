"""P17: a failed acceptance check does not uncut the sheet."""

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from pyoxigraph import Literal, NamedNode, Quad, Store

from noema import resources
from noema.project import project_workspace
from noema.route import check_plan, propose
from noema.workflow import run
from tests.support.planning import RouteFixture, call, iri, n
from tests.support.workflow import digest


class ResourceStates(RouteFixture):
    def paper(self, *, source=b"def run(d, p): return {'width': d['raw'] - 2}"):
        self.args = dict(
            inputs={iri("sheet").value: 100}, load_blob={digest(source): source}.__getitem__
        )
        self.lib = self.load(
            "paper",
            f"""
            :trim a n:Component ; n:requires :sheet ; n:provides :result ; n:entry :cut ;
                n:inputPort [ n:concept :sheet ; n:portName "raw" ; n:subjectVariable :s ;
                    n:resource "consumable" ; n:resourceState :untrimmed ] ;
                n:outputPort [ n:concept :result ; n:portName "width" ; n:subjectVariable :s ;
                    n:resourceState :trimmed ; n:min 98 ; n:max 98 ] .
            :cut a n:Bound ; n:source <urn:noema:blob:{digest(source)}> ; n:next :inspect .
            :inspect a n:Check ; n:guardKey "width" ; n:equals 98 ; n:next :end .
            :end a n:Final .
        """,
        )

    def stock(self, name, *, state="untrimmed", requires="result", simulation=False):
        return self.load(
            name,
            f"""
            :{name} a n:Goal ; n:requires :{requires} ; n:available :sheet ;
                n:simulation {str(simulation).lower()} ;
                n:availablePort [ n:concept :sheet ; n:portName "stock" ;
                    n:subjectInstance :P17 ; n:resourceState :{state} ] .
        """,
        )

    def ready(self, goal, *names):
        graph, report = check_plan(
            self.db, goal, [self.lib], candidate=[call(name, "paper") for name in names]
        )
        self.assertEqual(report["status"], "ready", report["near_matches"])
        self.db.extend(graph)
        return NamedNode(report["plan_graph"])

    def test_trim_preserves_identity_not_old_state_or_an_earlier_delivery_plan(self):
        self.paper()
        goal = self.stock("order")
        stale = self.ready(self.stock("old", requires="sheet"))
        plan = self.ready(goal, "trim")
        cut = run(self.db, plan, iri("first"), **self.args)
        self.assertIs(cut["accepted"], True, cut)
        self.assertEqual(cut["data"][iri("result").value], 98)
        self.assertEqual(run(self.db, plan, iri("first")), cut)
        self.assertEqual(propose(self.db, goal, [self.lib])[1]["status"], "blocked")
        old = run(self.db, stale, iri("stale"), **self.args)
        self.assertEqual((old["status"], old["reason"]), ("rejected", "resource_consumed"))
        delivery = self.ready(self.stock("new", state="trimmed", requires="sheet"))
        result = run(self.db, delivery, iri("deliver"), inputs={iri("sheet").value: 98})
        self.assertEqual(result["status"], "completed", result)

    def test_failed_cut_cannot_be_repeated_by_changing_execution(self):
        source = b"def run(d, p): return {'width': 97}"
        goal = self.goal(
            "n:requires :result ; n:available :sheet ; n:availablePort [ n:concept :sheet ; "
            'n:portName "sheet" ; n:subjectInstance :paper ; n:resource "consumable" ]'
        )
        lib = self.load(
            "lib",
            f"""
            :trim a n:Component ; n:requires :sheet ; n:provides :result ; n:entry :cut ;
                n:outputPort [ n:concept :result ; n:portName "width" ] .
            :cut a n:Bound ; n:effect "device" ; n:source <urn:noema:blob:{digest(source)}> ;
                n:next :inspect .
            :inspect a n:Check ; n:guardKey "width" ; n:equals 98 ; n:next :end .
            :end a n:Final .
        """,
        )
        calls = [call("trim", "lib")]
        graph, checked = check_plan(self.db, goal, [lib], candidate=calls)
        self.assertEqual(checked["status"], "ready", checked)
        self.db.extend(graph)
        args = dict(
            inputs={iri("sheet").value: 100}, load_blob={digest(source): source}.__getitem__
        )
        plan = checked["plan_graph"]
        first = run(self.db, plan, iri("first"), **args)
        self.assertEqual((first["status"], first["actions_used"]), ("rejected", 1))
        second = run(self.db, plan, iri("second"), **args)
        self.assertEqual((second["status"], second["actions_used"]), ("rejected", 0))
        _, stale = check_plan(self.db, goal, [lib], candidate=calls)
        self.assertEqual(stale["status"], "blocked", stale)

    def test_lost_receipt_keeps_paper_unavailable_even_with_a_replay_key(self):
        self.paper(source=b"def run(d, p, *, action_key): raise OSError('lost receipt')")
        self.db.add(Quad(iri("cut"), n("replay"), Literal("idempotent"), self.lib))
        order = self.stock("order")
        plan = self.ready(order, "trim")
        pending = run(self.db, plan, iri("first"), **self.args)
        self.assertEqual((pending["status"], pending["reason"]), ("waiting", "outcome_unknown"))
        self.assertEqual(run(self.db, plan, iri("first"), **self.args), pending)
        blocked = run(self.db, plan, iri("other"), **self.args)
        self.assertEqual((blocked["reason"], blocked["actions_used"]), ("resource_occupied", 0))
        _, other = propose(self.db, self.stock("other-order"), [self.lib])
        self.assertIn("resource_occupied", {r["reason"] for r in other["near_matches"]})
        observation = {"action_key": pending["action_key"], "outputs": {"width": 97}}
        failed = run(self.db, plan, iri("first"), observed_action=observation)
        self.assertEqual((failed["status"], failed["actions_used"]), ("rejected", 1))
        self.assertEqual(run(self.db, plan, iri("first"), observed_action=observation), failed)
        for state in ("untrimmed", "trimmed", "invented"):
            goal = self.stock("after-" + state, state=state, requires="sheet")
            self.assertEqual(check_plan(self.db, goal, [], candidate=[])[1]["status"], "blocked")

    def test_simulations_share_neither_consumption_nor_reservations_with_reality(self):
        self.paper()
        real = self.ready(self.stock("order"), "trim")
        branch = self.ready(self.stock("model", simulation=True), "trim")
        paused = run(self.db, branch, iri("branch1"), max_steps=1, **self.args)
        self.assertEqual(paused["status"], "limit")
        for plan, name in [(branch, "branch2"), (real, "cut"), (branch, "branch1")]:
            result = run(self.db, plan, iri(name), **self.args)
            self.assertIs(result["accepted"], True, result)
        self.ready(self.stock("again", simulation=True), "trim")
        blocked = run(self.db, real, iri("second"), **self.args)
        self.assertEqual(blocked["reason"], "resource_consumed")

    def test_exclusive_measurement_blocks_a_cut_but_not_reading_an_old_record(self):
        self.paper()
        for role in ("information", "exclusive"):
            self.load(
                "paper",
                f'''
                :{role} a n:Component ; n:requires :sheet ; n:provides :report ;
                    n:inputPort [ n:concept :sheet ; n:portName "raw" ; n:resource "{role}" ] ;
                    n:outputPort [ n:concept :report ; n:portName "raw" ] ; n:entry :end .
            ''',
            )
        report = self.stock("record", requires="report")
        read, measure = (self.ready(report, role) for role in ("information", "exclusive"))
        trim = self.ready(self.stock("order"), "trim")
        hold = run(self.db, measure, iri("measure"), max_steps=1, **self.args)
        self.assertEqual(hold["status"], "limit")
        for plan, name in ((measure, "overlap"), (trim, "premature")):
            blocked = run(self.db, plan, iri(name), **self.args)
            self.assertEqual((blocked["reason"], blocked["actions_used"]), ("resource_occupied", 0))
        self.assertEqual(run(self.db, read, iri("read"), **self.args)["status"], "completed")
        self.assertEqual(run(self.db, measure, iri("measure"))["status"], "completed")
        self.assertEqual(run(self.db, trim, iri("trim"), **self.args)["status"], "completed")
        self.assertEqual(run(self.db, read, iri("history"), **self.args)["status"], "completed")

    def test_two_projects_cannot_spend_the_same_sheet_even_after_reopening(self):
        self.paper(source=b"def run(d, p): raise OSError('response lost')")
        goal = self.stock("order")
        plan = self.ready(goal, "trim")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            a, b = uuid4().urn, uuid4().urn
            for project in (a, b):
                path = project_workspace(root, project)
                path.mkdir(parents=True)
                db = Store(path / "dataset")
                db.extend(self.db)
                db.flush()
                del db
            with resources.workspace(root, a):
                db = Store(project_workspace(root, a) / "dataset")
                pending = run(db, plan, iri("cut"), **self.args)
                self.assertEqual(pending["reason"], "outcome_unknown")
                del db
            with resources.workspace(root, b):
                db = Store(project_workspace(root, b) / "dataset")
                denied = run(db, plan, iri("cut"), **self.args)
                self.assertEqual(
                    (denied["reason"], denied["actions_used"]), ("resource_occupied", 0)
                )
                del db
            with resources.workspace(root, a):
                db = Store(project_workspace(root, a) / "dataset")
                receipt = {"action_key": pending["action_key"], "outputs": {"width": 98}}
                done = run(db, plan, iri("cut"), observed_action=receipt)
                self.assertIs(done["accepted"], True)
                del db
            with resources.workspace(root, b):
                db = Store(project_workspace(root, b) / "dataset")
                _, report = check_plan(db, goal, [self.lib], candidate=[call("trim", "paper")])
                self.assertIn("resource_consumed", {r["reason"] for r in report["near_matches"]})
                other = run(db, plan, iri("second"), **self.args)
                self.assertEqual((other["reason"], other["actions_used"]), ("resource_consumed", 0))
