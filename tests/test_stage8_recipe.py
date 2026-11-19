"""Persistent planner acceptance for a three-component calibrated clamp."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from kernal.autonomous_method import AutonomousResearchMethod
from kernal.state import ResearchCore


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
NS = "http://noema.local/knowledge"
GOAL = "http://noema.local/stage8?CalibratedClamp?"
FACT = "http://noema.local/stage8?Planning?"
CHANNEL_MAP = [(41, 107), (53, 101), (67, 103), (71, 109)]


class CompositionMethods(AutonomousResearchMethod):
    """Register the two component-based alternatives with the normal planner."""

    def describe(self):
        capability = super().describe()
        return replace(capability, planning_operations=tuple(
            op for op in capability.planning_operations if op.operation_id in {"compose", "replay"}
        ))


def write_table(directory, name, table):
    """Publish a unary MMT component with its exact finite input domain."""
    def choices(values):
        first, *rest = values
        return first if not rest else f"or ({first}) ({choices(rest)})"

    domain = choices([f"int_eq x {code}" for code, _ in table])
    body = str(table[-1][1])
    for code, value in reversed(table[:-1]):
        body = f"ite (int_eq x {code}) {value} ({body})"
    theory = f"{NS}?{name}"
    contract = "http://noema.local/discovery?Contract?"
    path = directory / "source" / f"{name}.mmt"
    path.write_text(f"""namespace {NS}❚
import core http://noema.local/arith❚
theory {name} : http://cds.omdoc.org/urtheories?LF =
 include core?Ints_Core ❙
 domain : Int ⟶ Bool ❘ = [x : Int] {domain} ❙
 body : Int ⟶ Int ❘ = [x : Int] {body} ❘
 tag {contract}integer_function ❘
 link {contract}precondition {theory}?domain ❘
 link {contract}postcondition {theory}?value ❙
 value : Int ⟶ Int ⟶ Bool ❘ = [x : Int, y : Int] int_eq y (body x) ❙
❚
""", encoding="utf-8")
    return path


def clamp_goal(*, joint=False, evidence="method_support"):
    def app(ref, *arguments):
        return {"ref": ref, "arguments": list(arguments)}

    target = {
        "name": "calibrate",
        "inputs": ["x"],
        "output": "result",
        "parameters": {"shift": "5", "bias": "9"},
        "domain": [app(GOAL + "calibrated", "x", "shift")],
        "properties": [
            app(GOAL + "within", "result", "bias"),
            app(GOAL + "interior", "x", "shift", "bias", "result"),
            app(GOAL + "exterior", "x", "shift", "bias", "result"),
        ],
        "archives": [{"path": "stage8", "sources": [
            "source/recipe_clamp.mmt", "source/planning.mmt",
        ]}],
    }
    if joint:
        target.update(
            parameters={"shift": None, "bias": None},
            require_unique_parameters=["shift", "bias"],
            facts=[app(FACT + name, "shift", "bias") for name in (
                "sum_constraint", "difference_constraint",
            )],
        )
    return {
        "goal": {"question": "Return the calibrated clamp reading.",
                 "acceptable_evidence": [evidence]},
        "context": {"object": "integer sensor reading"},
        "autonomous": target,
    }


def run(core, study, calls):
    return core.run({"study_ref": study["study_ref"], "budget": {
        "max_method_calls": calls, "method_timeout_ms": 30000, "total_timeout_ms": 180000,
    }})


def content(core, ref):
    return core.inspect({"ref": ref})["content"]


def records(core, result):
    for step in result["steps"]:
        for ref in step["evidence_refs"]:
            yield content(core, ref)


def reasons(result):
    return [s.get("method_outcome", {}).get("reason") for s in result["steps"]]


class RecipeRepairTests(unittest.TestCase):
    def assert_source_check(self, record, artifact):
        self.assertTrue(any(
            rpc["method"] == "document.parse"
            and rpc["params"].get("term") == artifact["mmt_lambda"]
            and rpc["response"]["alpha_equivalent"]
            for rpc in record["worker"]
        ))
        self.assertIn(("final_source", "unsat"), [
            (check["role"], check["result"]) for check in record["method_results"]
        ])

    def test_persistent_planned_middle_provider_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            knowledge = root / "knowledge"
            shutil.copytree(EXAMPLES / "knowledge/META-INF", knowledge / "META-INF")
            (knowledge / "source").mkdir()
            write_table(knowledge, "Encoder", [(0, 41), (1, 53), (2, 67), (3, 71)])
            original = write_table(knowledge, "Channel", CHANNEL_MAP)
            write_table(knowledge, "Decoder", [(101, 1), (103, 2), (107, 1), (109, 2)])

            def reopen():
                return ResearchCore(root / "db", knowledge_dir=knowledge, methods=(CompositionMethods(),))

            with reopen() as core:
                seed = core.submit(clamp_goal(), base_dir=EXAMPLES)
                first = run(core, seed, 48)
                self.assertEqual(first["root_status"], "answered", reasons(first))
                self.assertIn("verified_composition", reasons(first))
                recipe_ref, = first["research"]["recipe_refs"]
                old = content(core, recipe_ref)
                first_root = content(core, first["steps"][-1]["evidence_refs"][0])
                first_candidate = content(core, first_root["accepted_candidate"]["ref"])
                self.assertEqual(first_candidate["graph"], old["graph"])
                self.assertEqual(content(core, first_candidate["route_problem_ref"])["route_kind"], "compose")
                self.assertEqual([
                    old["providers"][n["provider"]]["source"]["query"]["function_ref"]
                    for n in old["graph"]["nodes"]
                ], [f"{NS}?{name}?body" for name in ("Encoder", "Channel", "Decoder")])
                for node, predecessor in zip(old["graph"]["nodes"], ("x", "n0", "n1")):
                    binding, = node["arguments"]
                    sources = [v for v, c in zip(binding["variables"], binding["coefficients"])
                               if c != "0"]
                    self.assertEqual(sources, [predecessor], node["id"])
                self.assertEqual(old["graph"]["output"]["variable"], "n2")
                self.assertEqual(old["parameters"], {"shift": "5", "bias": "9"})
                first_artifact = content(core, first["accepted_result_refs"][0])

            original.unlink()
            write_table(knowledge, "Restricted", CHANNEL_MAP[:-1])
            with reopen() as core:
                study = core.submit(clamp_goal(joint=True), base_dir=EXAMPLES)
                # Stop on the actual restricted trial, independent of provider enumeration order.
                for _ in range(24):
                    partial = run(core, study, 1)
                    self.assertEqual(partial["root_status"], "open", reasons(partial))
                    self.assertTrue(partial["steps"][0]["attempt_refs"], reasons(partial))
                    record, = records(core, partial)
                    trial = record.get("replay", {}).get("repair_trial")
                    if trial and record["progress"]["providers"][trial["provider"]]["theory"] == NS + "?Restricted":
                        break
                else:
                    self.fail("planner never tried the restricted channel")
                self.assertEqual(record["replay"]["recipe_ref"], recipe_ref)
                self.assertEqual(record["replay"]["missing_nodes"], ["n1"])
                self.assertEqual((trial["node"], trial["status"]), ("n1", "conditional"))
                coverage = next(c for c in record["method_results"] if c["role"] == "candidate_coverage")
                self.assertEqual((coverage["result"], coverage["model"]), ("sat", {"x": "-1"}))
                self.assertFalse(partial["accepted_result_refs"])
                solution = record["target"]["parameter_solution"]
                self.assertEqual(solution["status"], "unique")
                self.assertEqual(solution["model"], {"shift": "4", "bias": "3"})
                self.assertCountEqual(solution["property_refs"], [
                    FACT + "sum_constraint", FACT + "difference_constraint",
                ])
                equation, = record["target"]["equations"]
                self.assertEqual(equation["role"], "joint_parameter_constraints")
                self.assertEqual((equation["result"], equation["uniqueness_result"]), ("sat", "unsat"))

            write_table(knowledge, "Compatible", CHANNEL_MAP)
            with reopen() as core:
                second = run(core, study, 32)
                self.assertEqual(second["root_status"], "answered", reasons(second))
                repaired = next(r for r in records(core, second)
                                if r["outcome"]["reason"] == "recipe_locally_repaired")
                self.assertEqual(repaired["replay"]["repaired_node"], "n1")
                root_record = content(core, second["steps"][-1]["evidence_refs"][0])
                candidate = content(core, root_record["accepted_candidate"]["ref"])
                self.assertEqual(candidate["repair_of"], recipe_ref)
                route = content(core, candidate["route_problem_ref"])
                self.assertEqual(route["route_kind"], "replay")
                plan = second["research"]["plan_generations"][0]
                alternatives = next(n for n in plan["nodes"] if n["id"] == "candidate_generation")
                self.assertIn(route["plan_task_id"], alternatives["members"])
                self.assertTrue(any(n.get("operation_id") == "compose" for n in plan["nodes"]))

                # Whole-graph equality permits exactly the two new offsets and one new provider.
                expected = deepcopy(old["graph"])
                expected["nodes"][0]["arguments"][0]["offset"] = "4"
                expected["output"]["offset"] = "3"
                replacement = repaired["replay"]["repair_trial"]["provider"]
                self.assertEqual(candidate["providers"][replacement]["theory"], NS + "?Compatible")
                expected["nodes"][1]["provider"] = replacement
                self.assertEqual(candidate["graph"], expected)
                self.assertEqual(content(core, recipe_ref), old)
                checks = {c["role"]: c["result"] for c in repaired["method_results"]}
                for role in ("node_applicability:n0", "node_applicability:n1",
                             "node_applicability:n2", "candidate_coverage", "contract_bridge"):
                    self.assertEqual(checks[role], "unsat", role)
                artifact = content(core, second["accepted_result_refs"][0])
                self.assertNotEqual(first_artifact["source"], artifact["source"])
                self.assertNotEqual(first_artifact["mmt_lambda"], artifact["mmt_lambda"])
                self.assertEqual(artifact["autonomous_contract"]["target"]["parameters"], solution["model"])
                namespace = {}
                exec(artifact["source"], namespace)
                self.assertEqual([namespace["calibrate"](x) for x in range(-4, 0)], [4, 4, 5, 5])
                self.assert_source_check(repaired, artifact)
                self.assert_source_check(root_record, artifact)
                self.assertTrue(all(root_record["acceptance"].values()))

                proof = core.submit(clamp_goal(joint=True, evidence="formal_proof"), base_dir=EXAMPLES)
                for _ in range(32):
                    negative = run(core, proof, 1)
                    self.assertEqual(negative["root_status"], "open", reasons(negative))
                    self.assertFalse(negative["accepted_result_refs"])
                    self.assertTrue(negative["steps"][0]["attempt_refs"], reasons(negative))
                    record, = records(core, negative)
                    checks = record.get("interpretation_evaluations", {}).get("default", {})
                    if checks.get("final_source"):
                        break
                else:
                    self.fail("formal-proof study never evaluated a supported candidate")
                self.assertTrue(checks["conditions_discharged"])
                self.assertFalse(checks["evidence_accepted"])
                self.assertEqual(record["basis_type"], "method_support")
