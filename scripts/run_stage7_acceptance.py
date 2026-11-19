"""Run public CLI revision scenarios and save actual inputs, results and evidence."""

import argparse
from copy import deepcopy
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

import cvc5

ROOT = Path(__file__).resolve().parents[1]


def run(directory):
    directory = directory.resolve()
    if directory.exists():
        raise RuntimeError("acceptance requires a new directory")
    previous = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (ROOT / ".kernal").rglob("research.sqlite3")}
    directory.mkdir(parents=True)
    report = {"executed_at": datetime.now(UTC).isoformat(),
              "versions": {"python": platform.python_version(), "cvc5": cvc5.__version__},
              "scope": "forward affine model revision / finite sample claims / scoped fresh holdout",
              "data_origin": "synthetic illustrations; NIST numeric reference is tested separately; no real instrument validation",
              "cases": {}}
    author = ROOT / "examples/quantity/author"

    def cli(workspace, operation, value, knowledge=None):
        completed = subprocess.run([sys.executable, "-m", "kernal", "--data-dir", str(workspace),
            "--knowledge-dir", str(knowledge or directory / "no-author"), operation, "--input", "-"],
            input=json.dumps(value), text=True, capture_output=True, cwd=ROOT, timeout=240)
        if completed.returncode:
            raise RuntimeError(completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def example(name):
        value = json.loads((ROOT / "examples" / (name + ".json")).read_text())
        for archive in value["quantity"]["archives"]:
            archive["path"] = str(ROOT / "examples" / archive["path"])
        for role in ("development", "final_validation"):
            for batch in value["quantity"].get(role, []):
                batch["path"] = str(ROOT / "examples" / batch["path"])
        return value

    def finish(name, workspace, submitted, expected, inputs, knowledge=None):
        result = cli(workspace, "run", {"study_ref": submitted["study_ref"], "budget": {
            "max_method_calls": 64, "method_timeout_ms": 20000, "total_timeout_ms": 180000}}, knowledge)
        assert result["root_status"] == expected, (name, result["stop_reason"])
        inspection = cli(workspace, "inspect", {"ref": result["state_ref"]}, knowledge)
        records = [cli(workspace, "inspect", {"ref": ref}, knowledge)
                   for step in result["steps"] for ref in step["evidence_refs"]]
        outputs = [cli(workspace, "inspect", {"ref": ref}, knowledge) for ref in result["accepted_result_refs"]]
        report["cases"][name] = {"input": inputs, "submitted": submitted, "run": result,
                                  "inspection": inspection, "records": records, "outputs": outputs}
        print(name, result["root_status"], result["budget_used"], flush=True)
        return result

    workspace = directory / "main"
    goal = example("model_revision")
    first = finish("existing_model_revision", workspace, cli(workspace, "submit", goal, author), "answered", goal, author)
    model = cli(workspace, "inspect", {"ref": first["accepted_result_refs"][0]})["content"]
    assert model["reuse_contract"]["parameter_origin"] == "estimated"
    reuse = example("model_revision_reuse")
    finish("historical_nominal_reuse", workspace, cli(workspace, "submit", reuse), "answered", reuse)
    uncertain = deepcopy(reuse)
    uncertain["quantity"]["uncertainty"].pop("coefficient_treatment")
    finish("parameter_uncertainty_not_silently_zero", workspace,
           cli(workspace, "submit", uncertain), "open", uncertain)

    def arithmetic_goal(kind):
        value = example("model_revision")
        q = value["quantity"]
        q["domain"] = ["0", "2"]
        q.pop("output_range")
        q["input_port"] = q["output_port"] = "http://noema.local/measurement?Types?celsius_point"
        q["validation"]["tolerance"] = "4/5" if kind == "residual" else "1/2"
        for role, suffix in (("development", "development"), ("final_validation", "validation")):
            batch = q[role][0]
            batch["batch_id"] = kind + "-" + suffix
            batch["path"] = str(ROOT / "examples/model_revision" / (kind + "_" + suffix + ".csv"))
        if kind == "weighted":
            q["development"][0]["precision"] = {"relative_variance": {
                "weighted-development-0": "1", "weighted-development-1": "1", "weighted-development-2": "1/4"},
                "scale": "one common illustrative response-variance scale", "basis": "Specified relative precision; no noise-bound assertion."}
        return value

    for kind in ("residual", "weighted"):
        target = arithmetic_goal(kind)
        space = directory / kind
        finish(kind + "_research", space, cli(space, "submit", target), "answered", target)

    pending_goal = example("model_revision")
    development = pending_goal["quantity"].pop("development")
    final = pending_goal["quantity"].pop("final_validation")
    pending_goal["quantity"].update(development=[], final_validation=[])
    space = directory / "supplement"
    submitted = cli(space, "submit", pending_goal)
    initial = finish("missing_development", space, submitted, "open", pending_goal)
    root_ref = initial["research"]["root_problem_ref"]
    dev_request = {"study_ref": submitted["study_ref"], "supplement": {"development": development}}
    cli(space, "submit", dev_request)
    finish("missing_final_material", space, submitted, "open", dev_request)
    final_request = {"study_ref": submitted["study_ref"], "supplement": {"final_validation": final}}
    cli(space, "submit", final_request)
    done = finish("same_root_after_supplement", space, submitted, "answered", final_request)
    assert done["research"]["root_problem_ref"] == root_ref

    measured = example("model_revision")
    measured["quantity"]["validation"]["require_measured"] = True
    space = directory / "evidence"
    finish("synthetic_is_not_measurement", space, cli(space, "submit", measured), "open", measured)

    multi = arithmetic_goal("residual")
    multi["quantity"]["validation"]["tolerance"] = "3/5"
    space = directory / "multiple-rounds"
    def material(name, role, points):
        path = directory / (name + ".csv")
        path.write_text("id,x,y\n" + "".join(f"{name}-{i},{x},{y}\n" for i, (x, y) in enumerate(points)))
        template = deepcopy(multi["quantity"][role][0])
        template.update(batch_id=name, path=str(path))
        return template
    multi["quantity"]["development"] = [material("round-one-development", "development", [(0, 0), (2, 2)])]
    multi["quantity"]["final_validation"] = [material("round-one-final", "final_validation", [(1, "27/10")])]
    submitted = cli(space, "submit", multi)
    rejected = finish("first_round_counterexample", space, submitted, "open", multi)
    retained_root = rejected["research"]["root_problem_ref"]
    extra = {"study_ref": submitted["study_ref"], "supplement": {"development": [
        material("round-two-development", "development", [(1, "27/10")] * 5)]}}
    cli(space, "submit", extra)
    waiting = finish("revised_candidate_needs_fresh_material", space, submitted, "open", extra)
    assert waiting["stop_reason"] == "waiting_for_fresh_validation"
    extra = {"study_ref": submitted["study_ref"], "supplement": {"final_validation": [
        material("round-two-final", "final_validation", [(1, "27/10")])]}}
    cli(space, "submit", extra)
    accepted = finish("second_round_retains_old_requirements", space, submitted, "answered", extra)
    assert accepted["research"]["root_problem_ref"] == retained_root
    final_model = cli(space, "inspect", {"ref": accepted["accepted_result_refs"][0]})["content"]
    assert len(final_model["revision_evidence"]["required_batches"]) == 2

    report["archive_bytes_unchanged"] = all(Path(p).is_file() and hashlib.sha256(Path(p).read_bytes()).hexdigest() == h
                                              for p, h in previous.items())
    assert report["archive_bytes_unchanged"]
    destination = directory / "report.json"
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True, type=Path)
    run(parser.parse_args().data_dir)
