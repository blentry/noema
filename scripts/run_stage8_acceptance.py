"""Exercise Stage 8 through independent public CLI processes in a new directory."""

import argparse
import json
from pathlib import Path
import subprocess
import sys


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
JOINT = "stage8_joint_parameters.json"
INTERPRETATIONS = "stage8_interpretations.json"


def cli(workspace, command, request):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "kernal", "--data-dir", str(workspace),
         "--knowledge-dir", str(workspace / "knowledge"), command, "--input", "-"],
        cwd=workspace.parent, input=json.dumps(request), text=True,
        capture_output=True, timeout=210,
    )
    if result.returncode:
        raise RuntimeError(f"{workspace.name} {command} failed ({result.returncode})\n"
                           f"{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def run_phase(workspace, study, calls):
    budget = {"max_method_calls": calls, "method_timeout_ms": 30000, "total_timeout_ms": 180000}
    result = cli(workspace, "run", {"study_ref": study, "budget": budget})
    ref = result["state_ref"]
    state = cli(workspace, "inspect", {"ref": ref})
    overview = state["research_overview"]["autonomous"]
    if (state["content"]["study_ref"] != study or overview["root_status"] != result["root_status"]
            or overview["accepted_result_refs"] != result["accepted_result_refs"]):
        raise ValueError(f"{workspace.name} inspected state disagrees with run")
    return result, {
        "state_ref": ref,
        "root_ref": overview["root_problem_ref"],
        "root_status": overview["root_status"],
        "stop_reason": result["stop_reason"],
        "method_calls": result["budget_used"]["method_calls"],
        "interpretations": {item["id"]: item["status"] for item in overview["interpretations"]},
    }


def exercise(workspace, example, underdetermined=False, selected=None):
    goal = json.loads((EXAMPLES / example).read_text(encoding="utf-8"))
    spec = goal["autonomous"]
    for archive in spec["archives"]:
        archive["path"] = str(EXAMPLES / archive["path"])
    if underdetermined:
        spec["facts"] = [fact for fact in spec["facts"] if fact["ref"].endswith("?sum_constraint")]
    if selected:
        spec["selected_interpretation"] = selected

    submitted = cli(workspace, "submit", goal)
    study = submitted["study_ref"]
    first, checkpoint = run_phase(workspace, study, 1)
    case = {"example": example, "study_ref": study, "checkpoint": checkpoint}
    if selected:
        case["selected_interpretation"] = selected
    else:
        evidence_ref, = first["steps"][0]["evidence_refs"]
        record = cli(workspace, "inspect", {"ref": evidence_ref})["content"]
        joint, = (item for item in record["method_results"] if item["role"] == "joint_parameter_constraints")
        case["solver"] = {key: joint[key] for key in (
            "result", "solution_status", "uniqueness_result", "require_unique_parameters",
            "model", "alternative_model", "property_refs", "version",
        )}
        case["solver"]["evidence_ref"] = evidence_ref

    resumed, case["resumed"] = run_phase(workspace, study, 16)
    case["artifacts"] = []
    for ref in resumed["accepted_result_refs"]:
        artifact = cli(workspace, "inspect", {"ref": ref})["content"]
        case["artifacts"].append({"ref": ref, "interpretation_id": artifact["interpretation_id"],
                                  "source": artifact["source"]})
    return case


def expect(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, observed {actual!r}")


def verify(cases):
    for name, case in cases.items():
        first = case["checkpoint"]
        resumed = case["resumed"]
        expect((first["method_calls"], first["root_status"]), (1, "open"), f"{name} first run")
        expect(resumed["root_ref"], first["root_ref"], f"{name} resumed root")
        expect(resumed["state_ref"]["id"], first["state_ref"]["id"], f"{name} resumed state")

    unique = cases["joint_unique"]
    multiple = cases["joint_underdetermined"]
    for case, status, blocked_result, facts in (
        (unique, "unique", "unsat", {"sum_constraint", "difference_constraint"}),
        (multiple, "multiple", "sat", {"sum_constraint"}),
    ):
        solver = case["solver"]
        expect({uri.rsplit("?", 1)[-1] for uri in solver["property_refs"]}, facts, "joint constraints")
        expect(set(solver["require_unique_parameters"]), {"p", "q"}, "required uniqueness")
        expect((solver["result"], solver["solution_status"], solver["uniqueness_result"]),
               ("sat", status, blocked_result), "joint solver checks")
    expect(unique["solver"]["model"], {"p": "4", "q": "3"}, "unique witness")
    model, other = multiple["solver"]["model"], multiple["solver"]["alternative_model"]
    expect(model != other, True, "distinct witnesses")
    for witness in (model, other):
        expect(int(witness["p"]) + int(witness["q"]), 7, "sum witness")
    expect((multiple["resumed"]["root_status"], multiple["resumed"]["stop_reason"], multiple["artifacts"]),
           ("open", "parameter_not_uniquely_established", []), "underdetermined root")

    selection = cases["explicit_selection"]
    expect(selection["checkpoint"]["interpretations"], {"identity": "ready", "shifted_absolute": "not_selected"},
           "selected branch after one call")
    expect(selection["resumed"]["interpretations"], {"identity": "accepted", "shifted_absolute": "not_selected"},
           "selected branch after resume")
    for case, branch in ((unique, "default"), (selection, "identity")):
        expect(case["resumed"]["root_status"], "answered", f"{branch} root")
        expect(case["resumed"]["state_ref"]["revision"] > case["checkpoint"]["state_ref"]["revision"],
               True, f"{branch} resume advanced")
        expect([item["interpretation_id"] for item in case["artifacts"]], [branch], "delivered branch")


def run(directory):
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    cases = {}
    for name, example, options in (
        ("joint_unique", JOINT, {}),
        ("joint_underdetermined", JOINT, {"underdetermined": True}),
        ("explicit_selection", INTERPRETATIONS, {"selected": "identity"}),
    ):
        cases[name] = exercise(directory / name, example, **options)
        print(name, cases[name]["resumed"]["root_status"], cases[name]["resumed"]["stop_reason"], flush=True)
    report = directory / "report.json"
    report.write_text(json.dumps(cases, indent=2) + "\n", encoding="utf-8")
    print(report, flush=True)
    verify(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path, help="new directory for studies and report.json")
    run(parser.parse_args().data_dir)
