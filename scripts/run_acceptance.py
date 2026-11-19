"""Run the real CLI acceptance and retain inspect records and generated source."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import cvc5
import sympy


ROOT = Path(__file__).resolve().parents[1]


def run(data_dir: Path, timeout_ms: int = 15000) -> dict:
    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    def cli(command: str, request: dict) -> dict:
        completed = subprocess.run(
            [sys.executable, "-m", "kernal", "--data-dir", str(data_dir),
             command, "--input", "-"], input=json.dumps(request), text=True,
            capture_output=True, timeout=timeout_ms / 1000 + 20, cwd=ROOT,
        )
        result = json.loads(completed.stdout)
        if completed.returncode:
            raise RuntimeError(f"{command} failed: {result}; {completed.stderr}")
        return result

    cases = {}
    for label, file, steps in (("clamp", "clamp.json", 1),
                               ("joint", "joint_clamp.json", 3),
                               ("organized_clamp", "organized_clamp.json", 4),
                               ("organized_floor", "organized_floor.json", 4)):
        request = json.loads((ROOT / "examples" / file).read_text())
        submitted = cli("submit", request)
        root = submitted["problem_refs"][0]
        initial_root = cli("inspect", {"ref": root})["content"]
        advances = []
        state_history = []
        for _ in range(steps):
            advances.append(cli("advance", {
                "study_ref": submitted["study_ref"],
                "budget": {"max_method_calls": 1, "method_timeout_ms": timeout_ms},
            }))
            state_history.append(cli("inspect", {"ref": advances[-1]["state_ref"]}))
        if any(len(step["attempt_refs"]) != 1 for step in advances):
            raise AssertionError(f"{label}: every step must select exactly one method")
        if advances[-1]["open_problem_refs"]:
            raise AssertionError(f"{label}: research remains open")
        if cli("inspect", {"ref": root})["content"] != initial_root:
            raise AssertionError("organizing or answering changed the root requirement")
        if label.startswith("organized_"):
            if len(submitted["problem_refs"]) != 1:
                raise AssertionError("organized inputs must not predeclare child problems")
            if (advances[0]["problem_changes"][0]["effect"] != "decomposed"
                    or len(advances[0]["created_problem_refs"]) != 2
                    or len(advances[0]["continuation_refs"]) != 1
                    or advances[0]["result_refs"] or advances[0]["judgment_refs"]):
                raise AssertionError("organization must publish one complete route without claiming an answer")
            if advances[-1]["problem_changes"][0]["problem_ref"] != root:
                raise AssertionError("continuation must answer the exact original root")
            if any(step["created_problem_refs"] or step["continuation_refs"] for step in advances[1:]):
                raise AssertionError("later steps duplicated the route")
        state = cli("inspect", {"ref": advances[-1]["state_ref"]})
        objects = [cli("inspect", {"ref": member["ref"]}) for member in state["members"]]
        root_result = cli("inspect", {"ref": advances[-1]["result_refs"][0]})
        source = root_result["content"]["source"]
        source_path = data_dir / f"{label}.py"
        source_path.write_text(source + "\n", encoding="utf-8")
        historical = cli("inspect", {"ref": submitted["state_ref"]})
        if historical["open_problem_refs"] != submitted["problem_refs"]:
            raise AssertionError("initial state was changed by later method outcomes")
        if label.startswith("organized_"):
            original_problems = historical["research_overview"]["problems"]
            if len(original_problems) != 1 or original_problems[0]["continuation_ref"] is not None:
                raise AssertionError("historical overview adopted a future route")
        idle = cli("advance", {
            "study_ref": submitted["study_ref"],
            "budget": {"max_method_calls": 1, "method_timeout_ms": timeout_ms},
        })
        if idle["state_ref"] != advances[-1]["state_ref"]:
            raise AssertionError("completed research manufactured an extra state")
        # Auxiliary examples supplement, and do not replace, the formal checks.
        namespace = {}
        exec(compile(source, str(source_path), "exec"), namespace)
        if label == "clamp":
            samples = [(-3, 0, 10), (5, 0, 10), (15, 0, 10), (0, 0, 10),
                       (10, 0, 10), (7, 4, 4), (-3, -5, -2),
                       (10**100, -10**101, 10**101)]
            auxiliary = [namespace["clamp"](*args) == max(args[1], min(args[0], args[2]))
                         for args in samples]
        elif label == "organized_floor":
            auxiliary = [namespace["floor_instance"](x) == max(x, -3)
                         for x in [-10**100, -4, -3, 0, 7, 10**100]]
        else:
            auxiliary = [namespace["clamp_instance"](x) == max(3, min(x, 7))
                         for x in [-10**100, -1, 3, 5, 7, 10**100]]
        if not all(auxiliary):
            raise AssertionError("generated source failed an auxiliary example")
        formal = [obj["content"]["query"]["verification"]["result"] for obj in objects
                  if obj["kind"] == "evidence"
                  and "verification" in obj["content"].get("query", {})]
        if formal != ["unsat"] * (1 if label == "clamp" else 2):
            raise AssertionError(f"{label}: final-source formal check was not unsat")
        applicability = [obj["content"]["query"]["applicability"]["result"] for obj in objects
                         if obj["kind"] == "evidence"
                         and "applicability" in obj["content"].get("query", {})]
        if applicability != ([] if label == "clamp" else ["unsat"]):
            raise AssertionError("source-domain applicability was not established")
        cases[label] = {
            "input": request, "submission": submitted, "advances": advances,
            "state_history": state_history,
            "state": state, "objects": objects, "historical_state": historical,
            "idle_advance": idle, "source": source, "source_file": str(source_path),
            "verification_results": formal, "applicability_results": applicability,
            "auxiliary_examples_passed": len(auxiliary),
        }
    report = {
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "versions": {"python": platform.python_version(), "cvc5": cvc5.__version__,
                     "sympy": sympy.__version__},
        "scope": "Local integer functions and equations; explicit and method-generated parameter-instantiation routes",
        "proof_limit": "Source checks use the same cvc5 implementation, not an independent proof checker.",
        "cases": cases,
    }
    path = data_dir / "report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"report": str(path), "versions": report["versions"], "cases": {
        name: {"study_ref": case["submission"]["study_ref"],
               "method_steps": len(case["advances"]),
               "verification_results": case["verification_results"],
               "applicability_results": case["applicability_results"],
               "open_problem_refs": case["advances"][-1]["open_problem_refs"],
               "source_file": case["source_file"]}
        for name, case in cases.items()
    }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".kernal" / "acceptance")
    parser.add_argument("--timeout-ms", type=int, default=15000)
    args = parser.parse_args()
    print(json.dumps(run(args.data_dir, args.timeout_ms), indent=2, ensure_ascii=False))
