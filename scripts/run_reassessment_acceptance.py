"""Run real, staged condition discharge through the public JSON CLI."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import subprocess
import sys

import cvc5
import sympy


ROOT = Path(__file__).resolve().parents[1]


def run(directory: Path, timeout_ms: int) -> dict:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)

    def cli(command: str, value: dict) -> dict:
        process = subprocess.run(
            [sys.executable, "-m", "kernal", "--data-dir", str(directory),
             command, "--input", "-"],
            input=json.dumps(value), text=True, capture_output=True,
            timeout=timeout_ms / 1000 + 20, cwd=ROOT,
        )
        result = json.loads(process.stdout)
        if process.returncode:
            raise RuntimeError(f"{command}: {result}; {process.stderr}")
        return result

    def inspect(ref):
        return cli("inspect", {"ref": ref})

    cases = {}
    for label, initial_steps in (("identity", 1), ("organized_clamp", 4)):
        request = json.loads((ROOT / "examples" / f"conditional_{label}.json").read_text())
        submitted = cli("submit", request)
        root = submitted["problem_refs"][0]
        root_content = inspect(root)["content"]
        advance_request = {"study_ref": submitted["study_ref"],
                           "budget": {"max_method_calls": 1, "method_timeout_ms": timeout_ms}}
        initial = [cli("advance", advance_request) for _ in range(initial_steps)]
        conditional = initial[-1]
        if conditional["problem_changes"][0]["effect"] != "conditional_result":
            raise AssertionError("initial source must retain unresolved premises")
        candidate_ref = conditional["result_refs"][0]
        prior_judgment_ref = conditional["judgment_refs"][0]
        original_source = inspect(candidate_ref)["content"]
        original_judgment = inspect(prior_judgment_ref)["content"]
        historical = inspect(conditional["state_ref"])
        prior_root = next(item for item in historical["research_overview"]["problems"]
                          if item["problem_ref"] == root)
        submissions, reassessments, states = [], [], []
        for name in ("upper_condition", "lower_condition"):
            statement = {"study_ref": submitted["study_ref"], "condition_claims": [{
                "problem_ref": root, "condition_ref": submitted["local_refs"][name],
            }]}
            added = cli("submit", statement)
            result = cli("advance", advance_request)
            state = inspect(result["state_ref"])
            submissions.append(added)
            reassessments.append(result)
            states.append(state)
            if result["result_refs"] != [candidate_ref]:
                raise AssertionError("reassessment must return the exact existing source")
            if result["created_problem_refs"] or result["continuation_refs"]:
                raise AssertionError("reassessment must not recreate research structure")
            repeated = cli("advance", advance_request)
            if repeated["state_ref"] != result["state_ref"]:
                raise AssertionError("derived checks triggered another attempt")
            if result["open_problem_refs"]:
                duplicate = cli("submit", statement)
                if (duplicate["state_ref"] != result["state_ref"]
                        or duplicate["condition_claim_refs"] != added["condition_claim_refs"]):
                    raise AssertionError("duplicate claims should be idempotent for an open root")

        partial, finished = reassessments
        if partial["open_problem_refs"] != [root] or finished["open_problem_refs"]:
            raise AssertionError("root progress must wait for all conditions and final checking")
        partial_queries = [inspect(ref)["content"] for ref in partial["evidence_refs"]]
        if any(item["role"] == "root_reassessment_query" for item in partial_queries):
            raise AssertionError("partial support must not recheck source")
        partial_root = next(item for item in states[0]["research_overview"]["problems"]
                            if item["problem_ref"] == root)
        final_root = next(item for item in states[-1]["research_overview"]["problems"]
                          if item["problem_ref"] == root)
        if partial_root["established_condition_refs"] != [submitted["local_refs"]["upper_condition"]]:
            raise AssertionError("partial support was not exposed")
        if partial_root["unresolved_condition_refs"] != [submitted["local_refs"]["lower_condition"]]:
            raise AssertionError("partial progress lost the remaining condition")
        if final_root["unresolved_condition_refs"] or len(final_root["established_condition_refs"]) != 2:
            raise AssertionError("final scope did not retain both established conditions")
        if final_root["continuation_ref"] != prior_root["continuation_ref"]:
            raise AssertionError("reassessment changed the original route")
        final_queries = [inspect(ref)["content"] for ref in finished["evidence_refs"]]
        source_check = next(item["query"] for item in final_queries if item["role"] == "root_reassessment_query")
        final_spec = next(item["content"] for item in request["declarations"] if item["local_id"] == "spec")
        if (source_check["result"] != "unsat" or source_check["adopted_assumptions"]
                or source_check["source"] != original_source["source"]
                or source_check["precondition"] != final_spec["precondition"]):
            raise AssertionError("new source judgment must use the unchanged domain without supplementary assumptions")
        if inspect(root)["content"] != root_content or inspect(candidate_ref)["content"] != original_source:
            raise AssertionError("root or candidate was rewritten")
        if inspect(prior_judgment_ref)["content"] != original_judgment:
            raise AssertionError("original conditional judgment was overwritten")
        if inspect(conditional["state_ref"]) != historical:
            raise AssertionError("later support leaked into the historical view")
        final_state = states[-1]
        objects = [inspect(item["ref"]) for item in final_state["members"]]
        condition_queries = [item["content"] for item in objects
                             if item["kind"] == "evidence" and item["content"].get("role") == "condition_query"]
        domain_queries = [item["content"] for item in objects
                          if item["kind"] == "evidence" and item["content"].get("role") == "root_domain_query"]
        if len(domain_queries) != 1 or domain_queries[0]["result"] != "sat":
            raise AssertionError("domain satisfiability should be checked once and reused")
        if len(condition_queries) != 2 or any(item["result"] != "unsat" for item in condition_queries):
            raise AssertionError("both conditions need separate successful checks without recomputation")
        (directory / f"{label}.py").write_text(original_source["source"] + "\n", encoding="utf-8")
        cases[label] = {
            "input": request, "submission": submitted, "initial_advances": initial,
            "candidate_ref": candidate_ref, "original_judgment_ref": prior_judgment_ref,
            "claim_submissions": submissions, "reassessments": reassessments,
            "states": states, "historical_state": historical, "objects": objects,
            "source": original_source["source"], "root_check": source_check,
            "domain_results": [item["result"] for item in domain_queries],
            "condition_results": [item["result"] for item in condition_queries],
        }
    report = {"executed_at": datetime.now(timezone.utc).isoformat(),
              "versions": {"python": platform.python_version(), "cvc5": cvc5.__version__, "sympy": sympy.__version__},
              "scope": "Root-scoped integer condition checks and reassessment of the exact existing candidate",
              "cases": cases}
    target = directory / "report.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"report": str(target), "versions": report["versions"], "cases": {
        name: {"study_ref": case["submission"]["study_ref"], "candidate_ref": case["candidate_ref"],
               "condition_results": case["condition_results"], "root_check": case["root_check"]["result"],
               "open_problem_refs": case["reassessments"][-1]["open_problem_refs"]}
        for name, case in cases.items()
    }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".kernal" / "reassessment-acceptance")
    parser.add_argument("--timeout-ms", type=int, default=15000)
    options = parser.parse_args()
    print(json.dumps(run(options.data_dir, options.timeout_ms), ensure_ascii=False, indent=2))
