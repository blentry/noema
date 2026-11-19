"""Run the real public CLI in a fresh workspace and preserve input/evidence records."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import cvc5
import sympy

ROOT = Path(__file__).resolve().parents[1]


def run(directory):
    directory = directory.resolve()
    if directory.exists():
        raise RuntimeError("acceptance requires a fresh directory")
    previous = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT / ".kernal").glob("*/research.sqlite3")
    }
    directory.mkdir(parents=True)
    report = {
        "executed_at": datetime.now(UTC).isoformat(),
        "versions": {
            "python": platform.python_version(),
            "cvc5": cvc5.__version__,
            "sympy": sympy.__version__,
        },
        "scope": "structured property goals / Int-Bool QF-LIA / local workspace",
        "cases": {},
    }

    def cli(operation, value, workspace):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "kernal",
                "--data-dir",
                str(workspace),
                "--knowledge-dir",
                str(ROOT / "examples/knowledge"),
                operation,
                "--input",
                "-",
            ],
            input=json.dumps(value),
            text=True,
            capture_output=True,
            cwd=ROOT,
            timeout=330,
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        return json.loads(result.stdout)

    for name in (
        "autonomous_clamp",
        "autonomous_equation_clamp",
        "autonomous_absolute",
    ):
        workspace = directory / name
        value = json.loads((ROOT / "examples" / (name + ".json")).read_text())
        for archive in value["autonomous"]["archives"]:
            archive["path"] = str(ROOT / "examples" / archive["path"])
        submitted = cli("submit", value, workspace)
        completed = cli("run", {"study_ref": submitted["study_ref"]}, workspace)
        assert completed["root_status"] == "answered", completed
        inspected = cli("inspect", {"ref": completed["state_ref"]}, workspace)
        record_refs = [
            ref for step in completed["steps"] for ref in step["evidence_refs"]
        ]
        records = [cli("inspect", {"ref": ref}, workspace) for ref in record_refs]
        result = cli(
            "inspect", {"ref": completed["accepted_result_refs"][0]}, workspace
        )
        report["cases"][name] = {
            "input": value,
            "submitted": submitted,
            "run": completed,
            "inspection": inspected,
            "records": records,
            "result": result,
        }
        assert all(r["content"]["files"] for r in records)
        assert result["content"]["adoption_contract"]["files"]
        # Reuse via the original public stage-four input, only for the clamp target.
        if name == "autonomous_clamp":
            reuse = json.loads((ROOT / "examples/native_adopt_clamp.json").read_text())
            for archive in reuse["query"]["archives"]:
                archive["path"] = str(ROOT / "examples" / archive["path"])
            study = cli("submit", reuse, workspace)
            reused = cli("run", {"study_ref": study["study_ref"]}, workspace)
            assert reused["root_status"] == "answered", reused
            report["cases"]["stage4_compatible_reuse"] = {
                "input": reuse,
                "submitted": study,
                "run": reused,
            }
    report["archive_bytes_unchanged"] = all(
        hashlib.sha256(Path(p).read_bytes()).hexdigest() == h
        for p, h in previous.items()
    )
    assert report["archive_bytes_unchanged"]
    path = directory / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "report": str(path),
                "cases": list(report["cases"]),
                "archive_bytes_unchanged": True,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    run(parser.parse_args().data_dir)
