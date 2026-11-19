from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from kernal.autonomous_input import FAMILY
from kernal.autonomous_method import AutonomousResearchMethod
from kernal.methods import MethodRequest, PlanningOperation
from kernal.semantic_session import digest
from kernal.state import Ref, ResearchCore, ResearchError


ROOT = Ref("root", 1)
OBLIGATIONS = dict.fromkeys(("coverage", "consistency", "non_augmentation"), "established")


def proposal(branch, body, revision=1):
    return {
        "ref": Ref("proposal-" + branch, revision).json(),
        "content": {
            "role": "ResearchCandidate", "interpretation_id": branch, "body": body,
            "files": [], "assessment": "supported", "open_conditions": [],
        },
        "judgment_refs": [Ref("judgment-" + branch, revision).json()],
        "evidence_refs": [Ref("evidence-" + branch, revision).json()],
    }


def operationalize(session, spec, record, branch):
    if branch["id"] == "open":
        return {"reason": "parameter_constraints_unknown"}
    return {
        "names": ["x"], "domain_status": "sat", "obligations": OBLIGATIONS,
        "equations": [], "refinements": [],
    }


def check_candidate(session, body, target, record, files):
    if body == "malformed":
        raise ResearchError("malformed candidate")
    if body not in ("shared", target["interpretation_id"]):
        return None
    return {
        "role": "python_function", "source": body, "source_identity": digest(body),
        "mmt_lambda": "term-" + body, "autonomous_contract": {"target": target},
    }


class RootScopeTests(unittest.TestCase):
    def setUp(self):
        self.method = AutonomousResearchMethod()
        self.enterContext(patch("kernal.autonomous_method.SemanticSession"))
        self.enterContext(patch("kernal.autonomous_method.operationalize", side_effect=operationalize))
        self.check = self.enterContext(
            patch("kernal.autonomous_method.final_candidate", side_effect=check_candidate)
        )

    def request(self, branches=("a", "b"), indexed=False, legacy=False):
        properties = [{"ref": "t?A?f", "arguments": ["x", "result"]}]
        raw = {"inputs": ["x"], "interpretations": [
            {"id": key, "properties": properties} for key in branches
        ]}
        if indexed:
            raw["interpretation_delivery"] = "per_interpretation"
        if legacy:
            raw = {"inputs": ["x"], "properties": [{"ref": "t?A?f", "arguments": ["x", "result"]}]}
        data = {
            "root": ROOT.json(), "previous": None, "diagnostics": [], "corpus_key": "v1",
            "planning_state_ref": Ref("state", 1).json(),
            "planning_operations": [
                {"method_id": "producer", "version": "1", "interpretation_id": key,
                 "operation": PlanningOperation("supply", ("candidate_generation",), ("target",), ("candidate",))}
                for key in branches
            ],
        }
        return MethodRequest(
            ROOT, FAMILY, {}, {"spec": {"input": raw, "files": [], "goal": {},
                                        "obligations": OBLIGATIONS}, "research": data},
            (), (), (), {}, {}, 1000, root_problem_ref=ROOT,
        )

    def advance(self, req):
        outcome = self.method.handle(req)
        self.assertEqual(outcome.status, "completed", outcome.explanation)
        items = {item["local_id"]: item for item in outcome.declarations}
        return outcome, items["record"]["content"], items

    def resume(self, req, record, *fresh, pool=()):
        research = {
            **req.contents["research"], "previous": {"ref": Ref("record", 1).json(), "content": record},
            "plans": [{"generation": 1, "ref": Ref("plan", 1).json()}], "replan_required": True,
        }
        return self.advance(replace(req, contents={
            **req.contents, "research": research, "focus_candidates": list(fresh), "candidate_pool": pool,
        }))

    def test_open_first_interpretation_retains_peer_route_and_root_obligation(self):
        req = self.request(("open", "ready"), indexed=True)
        _, initial, declarations = self.advance(req)
        self.assertEqual(initial["target"]["interpretation_id"], "ready")
        self.assertEqual(list(initial["targets"]), ["ready"])
        routes = [d["content"] for d in declarations.values() if d["kind"] == "problem"]
        self.assertEqual([route["interpretation_id"] for route in routes], ["ready"])
        root = next(n for n in declarations["plan_generation"]["content"]["nodes"] if n["id"] == "root_goal")
        self.assertIn("root_acceptance:open", root["members"])
        outcome, record, _ = self.resume(req, initial, proposal("open", "shared"), proposal("ready", "shared"))
        self.assertEqual(outcome.contribution, "inconclusive")
        self.assertEqual(list(record["accepted_interpretations"]), ["ready"])
        self.assertEqual(self.check.call_count, 1)
        # Missing status and stale target data also keep the required branch open.
        record["targets"]["open"] = record["target"]
        record["interpretations"] = [b for b in record["interpretations"] if b["id"] != "open"]
        outcome, _, _ = self.resume(req, record, proposal("open", "shared", 2))
        self.assertEqual(outcome.result_names, ())
        self.assertEqual(self.check.call_count, 1)

    def test_indexed_delivery_reuses_exact_checked_artifact_checks_and_revision(self):
        req = self.request(indexed=True)
        _, initial, _ = self.advance(req)
        first = proposal("a", "a")
        outcome, partial, _ = self.resume(req, initial, first)
        self.assertEqual(outcome.result_names, ())
        saved = deepcopy(partial["accepted_interpretations"]["a"])
        calls = self.check.call_count
        outcome, final, items = self.resume(req, partial, proposal("b", "b"), pool=[
            proposal("a", "malformed", 2), first,
        ])
        self.assertEqual(self.check.call_count, calls + 1)
        self.assertEqual(outcome.contribution, "answered")
        self.assertEqual(final["accepted_interpretations"]["a"], saved)
        self.assertEqual(saved["candidate_ref"], first["ref"])
        self.assertEqual(final["interpretation_evaluations"]["a"], saved["checks"])
        self.assertEqual(items["accepted_0"]["content"], saved["candidate"])
        self.assertEqual([items[k]["content"]["role"] for k in outcome.result_names], ["python_function"] * 2)
        self.assertNotIn("plan_generation", items)

    def test_incomplete_saved_checks_cannot_be_replaced_by_a_different_revision(self):
        req = self.request(indexed=True)
        _, initial, _ = self.advance(req)
        first = proposal("a", "a")
        _, partial, _ = self.resume(req, initial, first)
        del partial["accepted_interpretations"]["a"]["checks"]["coverage"]
        outcome, record, _ = self.resume(req, partial, proposal("b", "b"), pool=[proposal("a", "a", 2)])
        self.assertEqual(outcome.result_names, ())
        self.assertEqual(list(record["accepted_interpretations"]), ["b"])
        outcome, _, _ = self.resume(req, partial, proposal("b", "b"), pool=[first])
        self.assertEqual(outcome.contribution, "answered")

    def test_common_delivery_checks_one_body_against_every_required_target(self):
        req = self.request()
        _, initial, _ = self.advance(req)
        outcome, partial, _ = self.resume(req, initial, proposal("a", "a"), proposal("b", "b"))
        self.assertEqual(outcome.result_names, ())
        self.assertEqual(self.check.call_count, 4)
        outcome, final, items = self.resume(req, partial, proposal("b", "shared", 2))
        self.assertEqual(outcome.result_names, ("accepted",))
        self.assertEqual(items["accepted"]["content"]["source"], "shared")
        entries = final["accepted_interpretations"].values()
        self.assertEqual({e["source_identity"] for e in entries}, {digest("shared")})
        self.assertEqual({e["candidate_ref"]["revision"] for e in entries}, {2})

    def test_failed_candidate_is_scoped_and_later_candidate_can_complete(self):
        req = self.request(indexed=True)
        _, initial, _ = self.advance(req)
        bad = proposal("b", "malformed")
        outcome, record, _ = self.resume(req, initial, proposal("a", "a"), bad, proposal("b", "b", 2))
        self.assertEqual(outcome.contribution, "answered")
        self.assertEqual(record["diagnostics"][-1]["candidate_ref"], bad["ref"])

    def test_deadline_preserves_checked_branch_and_the_unattempted_candidate(self):
        req = self.request(indexed=True)
        _, initial, _ = self.advance(req)
        first, second = proposal("a", "a"), proposal("b", "b")
        with patch("kernal.autonomous_method.time.monotonic", side_effect=[0, 0, 2]):
            outcome, partial, _ = self.resume(req, initial, first, second)
        self.assertEqual(outcome.result_names, ())
        self.assertEqual(partial["evaluated_candidates"], [digest(first["ref"])])
        outcome, _, _ = self.resume(req, partial, second)
        self.assertEqual(outcome.contribution, "answered")

    def test_unwrapped_legacy_input_reaches_scoped_route_and_checked_result(self):
        req = self.request(("default",), legacy=True)
        _, initial, items = self.advance(req)
        self.assertEqual(items["route_0_spec"]["content"]["input"]["id"], "default")
        initial.pop("interpretations")
        initial.pop("targets")
        outcome, _, _ = self.resume(req, initial, proposal("default", "shared"))
        self.assertEqual(outcome.contribution, "answered")

    def test_conditions_uses_only_bound_inputs_of_the_route_interpretation(self):
        req = self.request()
        _, _, items = self.advance(req)
        spec = {**items["route_0_spec"]["content"], "route_kind": "conditions"}
        selected = proposal("a", "shared")
        unbound = proposal("a", "shared", 2)
        other = proposal("b", "shared")
        for item in (selected, unbound, other):
            item["content"]["assessment"] = "conditional"
        # A peer's incompatible file closure must not enter this route's session.
        other["content"]["files"] = [{}]
        data = {**req.contents["research"], "candidates": [other, unbound, selected]}
        inputs = {"conditional_candidate": [{"ref": selected["ref"]}, {"ref": other["ref"]}]}
        route = replace(req, problem_ref=Ref("route", 1), contents={
            "spec": spec, "research": data, "planning_inputs": inputs,
        })
        with patch.object(self.method, "_conditions", return_value=(None, "checked")) as consume:
            self.advance(route)
            self.assertEqual(consume.call_args.args[1], [selected])


class NativeRootScopeTests(unittest.TestCase):
    def run_goal(self, raw):
        class ConstructOnly(AutonomousResearchMethod):
            def ready(self, request):
                return super().ready(request) and request.contents["spec"].get("route_kind") in (None, "construct")

        examples = Path(__file__).resolve().parents[1] / "examples"
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        knowledge = directory / "knowledge"
        shutil.copytree(examples / "knowledge", knowledge)
        core = self.enterContext(ResearchCore(directory / "workspace", methods=(ConstructOnly(),), knowledge_dir=knowledge))
        goal = json.loads((examples / "stage8_interpretations.json").read_text())
        goal["autonomous"] = raw
        submitted = core.submit(goal, base_dir=examples)
        result = core.run({
            "study_ref": submitted["study_ref"],
            "budget": {"max_method_calls": 8, "method_timeout_ms": 20000, "total_timeout_ms": 60000},
        })
        return core, result

    def raw(self):
        path = Path(__file__).resolve().parents[1] / "examples/stage8_interpretations.json"
        return json.loads(path.read_text())["autonomous"]

    def test_open_parameter_branch_keeps_root_open_while_identity_is_checked(self):
        raw = self.raw()
        branch = raw["interpretations"][0]
        branch["facts"].pop()
        branch["require_unique_parameters"] = ["p"]
        _, result = self.run_goal(raw)
        self.assertEqual(result["root_status"], "open")
        self.assertEqual(result["accepted_result_refs"], [])
        statuses = {b["id"]: b["status"] for b in result["research"]["interpretations"]}
        self.assertEqual(statuses, {"shifted_absolute": "open", "identity": "candidate_supported_root_open"})

    def test_common_python_source_has_a_native_root_check_for_each_interpretation(self):
        raw = self.raw()
        raw.pop("interpretation_delivery")
        identity = raw["interpretations"][1]
        raw["interpretations"] = [identity, {**identity, "id": "identity_again"}]
        core, result = self.run_goal(raw)
        self.assertEqual(result["root_status"], "answered", result["stop_reason"])
        ref, = result["accepted_result_refs"]
        artifact = core.inspect({"ref": ref})["content"]
        record = core.inspect({"ref": result["steps"][-1]["evidence_refs"][0]})["content"]
        self.assertEqual({r["interpretation_id"] for r in record["method_results"]
                          if r.get("role") == "final_source" and r["result"] == "unsat"},
                         {"identity", "identity_again"})
        for accepted in record["accepted_interpretations"].values():
            self.assertEqual(accepted["source_identity"], digest(artifact["source"]))
