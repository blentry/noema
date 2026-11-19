"""Run the Misra1a research chain through separate public CLI processes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/nonlinear/misra1a.json"
EXPECTED_TASKS = {"fit_misra1a", "nist_reference_fit", "evaluate_partition",
                  "revise_model_family", "reuse_subdomain"}


def cli(workspace: Path, command: str, request: dict) -> dict:
    result = subprocess.run(
        [sys.executable, "-B", "-m", "kernal", "--data-dir", str(workspace),
         "--knowledge-dir", str(workspace / "knowledge"), command, "--input", "-"],
        cwd=ROOT, input=json.dumps(request), text=True, capture_output=True, timeout=180,
    )
    if result.returncode:
        raise RuntimeError(f"{command} failed ({result.returncode})\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def run(data_dir: Path) -> dict:
    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=False)
    workspace = data_dir / "misra1a"
    request = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    request["nonlinear_quantity"]["archives"][0]["path"] = str(EXAMPLE.parent)
    request["nonlinear_quantity"]["data_path"] = str(EXAMPLE.parent / "Misra1a.csv")

    submitted = cli(workspace, "submit", request)
    study = submitted["study_ref"]
    first = cli(workspace, "advance", {"study_ref": study,
        "budget": {"max_method_calls": 1, "method_timeout_ms": 30000}})
    if len(first["attempt_refs"]) != 1 or first["open_problem_refs"] == []:
        raise AssertionError("first process did not publish one recoverable stage-nine task")

    resumed = cli(workspace, "run", {"study_ref": study,
        "budget": {"max_method_calls": 24, "method_timeout_ms": 30000, "total_timeout_ms": 240000}})
    if resumed["root_status"] != "answered":
        raise AssertionError(f"stage-nine root remained open: {resumed['stop_reason']}")
    model_ref, = resumed["accepted_result_refs"]
    model = cli(workspace, "inspect", {"ref": model_ref})["content"]
    if model.get("role") != "NonlinearQuantityModel" or model.get("parameter_origin") != "estimated":
        raise AssertionError("accepted result is not an estimated nonlinear model")
    if model.get("interval_or_coverage_claimed") is not False:
        raise AssertionError("parameter covariance was promoted to interval coverage")
    evidence_ref, = resumed["steps"][-1]["evidence_refs"]
    evidence = cli(workspace, "inspect", {"ref": evidence_ref})["content"]

    final_state = cli(workspace, "inspect", {"ref": resumed["state_ref"]})
    tasks = []
    for member in final_state["members"]:
        if member["role"] != "problem":
            continue
        content = cli(workspace, "inspect", {"ref": member["ref"]})["content"]
        if content.get("role") == "ResearchTask":
            tasks.append(content["operation"])
    if set(tasks) != EXPECTED_TASKS:
        raise AssertionError(f"unexpected stage-nine task set: {tasks}")

    report = {
        "study_ref": study,
        "state_ref": resumed["state_ref"],
        "root_status": resumed["root_status"],
        "stop_reason": resumed["stop_reason"],
        "method_calls": resumed["budget_used"]["method_calls"],
        "task_operations": tasks,
        "accepted_model_ref": model_ref,
        "native_model_ref": model["native_model_ref"],
        "parameters": model["model"]["estimated_parameters"],
        "parameter_standard_deviations": model["parameter_standard_deviations"],
        "parameter_correlation": model["parameter_correlation"],
        "nist_reference_check": next(check for check in evidence["checks"]
                                      if check["role"] == "NIST_full_data_reference"),
    }
    path = data_dir / "report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"report": str(path), **{key: report[key] for key in (
        "study_ref", "state_ref", "root_status", "stop_reason", "method_calls", "task_operations")}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True,
                        help="new directory for the study and acceptance report")
    print(json.dumps(run(parser.parse_args().data_dir), indent=2, ensure_ascii=False))
