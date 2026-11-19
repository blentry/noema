"""Exercise the public quantity CLI and preserve actual inputs and evidence."""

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
        raise RuntimeError("acceptance requires a fresh directory")
    previous = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (ROOT / ".kernal").rglob("research.sqlite3")}
    directory.mkdir(parents=True)
    report = {"executed_at": datetime.now(UTC).isoformat(),
              "versions": {"python": platform.python_version(), "cvc5": cvc5.__version__},
              "scope": "typed affine quantities / deterministic model comparison / affine covariance / finite imported data",
              "data_origin": "synthetic illustrative observations; no real sensor validation claimed",
              "cases": {}}
    workspace = directory / "workspace"
    author = ROOT / "examples/quantity/author"

    def cli(operation, value, knowledge=author):
        completed = subprocess.run([sys.executable, "-m", "kernal", "--data-dir", str(workspace),
                                    "--knowledge-dir", str(knowledge), operation, "--input", "-"],
                                   input=json.dumps(value), text=True, capture_output=True, cwd=ROOT, timeout=180)
        if completed.returncode:
            raise RuntimeError(completed.stdout + completed.stderr)
        return json.loads(completed.stdout)

    def example(name):
        value = json.loads((ROOT / "examples" / (name + ".json")).read_text())
        for archive in value["quantity"]["archives"]:
            archive["path"] = str(ROOT / "examples" / archive["path"])
        if "observations" in value["quantity"]:
            value["quantity"]["observations"]["path"] = str(ROOT / "examples" / value["quantity"]["observations"]["path"])
        return value

    def case(name, value, expected, knowledge=author):
        submitted = cli("submit", value, knowledge)
        result = cli("run", {"study_ref": submitted["study_ref"],
                              "budget": {"max_method_calls": 24, "method_timeout_ms": 20000,
                                         "total_timeout_ms": 120000}}, knowledge)
        assert result["root_status"] == expected, (name, result)
        inspection = cli("inspect", {"ref": result["state_ref"]}, knowledge)
        records = [cli("inspect", {"ref": ref}, knowledge)
                   for step in result["steps"] for ref in step["evidence_refs"]]
        outputs = [cli("inspect", {"ref": ref}, knowledge) for ref in result["accepted_result_refs"]]
        report["cases"][name] = {"input": value, "submitted": submitted, "run": result,
                                  "inspection": inspection, "records": records, "results": outputs}
        return result

    case("quantity_data_and_covariance", example("quantity"), "answered")
    case("historical_quantity_reuse", example("quantity_reuse"), "answered", directory / "no-author")
    case("deterministic_approximation", example("quantity_approximation"), "answered")
    rejected = deepcopy(example("quantity_approximation"))
    rejected["quantity"]["reference"]["max_error"] = "0.01"
    case("approximation_too_large", rejected, "open")
    measured = deepcopy(example("quantity"))
    measured["quantity"]["observations"]["require_measured"] = True
    case("synthetic_is_not_measured", measured, "open")
    report["archive_bytes_unchanged"] = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == h
                                             for p, h in previous.items())
    assert report["archive_bytes_unchanged"]
    path = directory / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"report": str(path), "cases": list(report["cases"]),
                      "archive_bytes_unchanged": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    run(parser.parse_args().data_dir)
