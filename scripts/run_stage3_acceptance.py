"""Real CLI acceptance, with fresh workspaces and self-contained evidence reports."""

from __future__ import annotations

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


def cli(directory, operation, payload):
    p = subprocess.run(
        [
            sys.executable,
            "-m",
            "kernal",
            "--data-dir",
            str(directory),
            operation,
            "--input",
            "-",
        ],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=60,
    )
    if p.returncode:
        raise RuntimeError(p.stdout + p.stderr)
    return json.loads(p.stdout)


def run(directory):
    directory = directory.resolve()
    if directory.exists():
        raise RuntimeError(
            "acceptance requires a new directory; prior reports remain unchanged"
        )
    directory.mkdir(parents=True)
    archives = {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (ROOT / ".kernal").glob("*/research.sqlite3")
        if p.parent != directory
    }
    report = {
        "executed_at": datetime.now(UTC).isoformat(),
        "versions": {
            "python": platform.python_version(),
            "cvc5": cvc5.__version__,
            "sympy": sympy.__version__,
        },
        "scope": "MMT v27 / canonical LF / Int-Bool QF-LIA / local linear integer equations",
        "cases": {},
    }
    for name in (
        "native_clamp",
        "native_equation",
        "native_organized_clamp",
        "native_identity",
    ):
        value = json.loads((ROOT / "examples" / f"{name}.json").read_text())
        for archive in value["query"]["archives"]:
            archive["path"] = str(ROOT / "examples" / archive["path"])
        submitted = cli(directory, "submit", value)
        request = {
            "study_ref": submitted["study_ref"],
            "budget": {"max_method_calls": 1, "method_timeout_ms": 20000},
        }
        advances = [cli(directory, "advance", request)]
        if name == "native_organized_clamp":
            for _ in range(3):
                advances.append(cli(directory, "advance", request))
            assert len(advances[0]["created_problem_refs"]) == 2
        if name == "native_identity":
            for condition in value["query"]["conditions"]:
                advances.append(
                    cli(
                        directory,
                        "advance",
                        request | {"condition_checks": [condition]},
                    )
                )
            assert all(a["result_refs"] == advances[0]["result_refs"] for a in advances)
            assert advances[0]["open_problem_refs"] and advances[1]["open_problem_refs"]
        assert not advances[-1]["open_problem_refs"], advances[-1]
        records = [
            cli(directory, "inspect", {"ref": a["evidence_refs"][0]}) for a in advances
        ]
        candidate = cli(directory, "inspect", {"ref": advances[-1]["result_refs"][0]})
        report["cases"][name] = {
            "input": value,
            "submitted": submitted,
            "advances": advances,
            "records": records,
            "candidate": candidate,
            "inspection": cli(directory, "inspect", {"ref": advances[-1]["state_ref"]}),
        }
    report["archive_bytes_unchanged"] = all(
        hashlib.sha256(Path(p).read_bytes()).hexdigest() == digest
        for p, digest in archives.items()
    )
    assert report["archive_bytes_unchanged"]
    (directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                "report": str(directory / "report.json"),
                "cases": list(report["cases"]),
                "archive_bytes_unchanged": True,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    run(parser.parse_args().data_dir)
