"""Measure paired first-use and reuse deliveries in a counterbalanced comparison."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
from runpy import run_path
from shutil import copyfile
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ORDER = [("A", "noema"), ("B", "python"), ("A", "python"), ("B", "noema")]


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")


def issue(directory):
    directory.mkdir(parents=True, exist_ok=False)
    variants = read(HERE / "variant-b.json")
    project = read(HERE / "project.json")
    for variant in ("A", "B"):
        dest = directory / variant
        dest.mkdir()
        for material in project["materials"].values():
            filename = material["file"]
            if variant == "B":
                write(dest / filename, variants[filename])
            else:
                copyfile(HERE / filename, dest / filename)
        copyfile(HERE / "brief.md", dest / "brief.md")
        design = next(s for s in project["steps"] if s["id"] == "design")
        write(
            dest / "task.json",
            {
                "target": project["target"],
                "products": project["outputs"],
                "period_ticks": design["parameters"]["period_ticks"],
                "alarm_rule": "Alarm when measured Celsius minus absolute error exceeds threshold_c.",
                "registered_leaves": ["celsius_point_to_kelvin", "device_ticks_to_utc"],
            },
        )
    write(directory / "session.json", {"status": "unmeasured", "order": ORDER})
    for _, phase, variant, method, folder in schedule(directory):
        folder.mkdir()
        write(folder / "record.json", {
            "actor": None, "session_id": None, "participation": None, "phase": phase,
            "variant": variant, "method": method, "base_work_sha256": None,
            "authoring_s": None, "execution_s": None, "rework_s": None, "calls": None,
            "tokens": None,
        })
    return {"status": "unmeasured", "order": ORDER}


def schedule(directory):
    for number, (variant, method) in enumerate(ORDER, 1):
        site = directory / str(number)
        yield number, "first", variant, method, site
        yield number, "reuse", "B" if variant == "A" else "A", method, site / "reuse"


def score_product(outputs, variant, variants, score):
    with TemporaryDirectory() as temporary:
        fixture = Path(temporary)
        for name in ("project.json", "reference.json", "readings.json", "clock.json",
                     "policy.json", "heldout.json"):
            if variant == "B" and name in variants:
                write(fixture / name, variants[name])
            else:
                copyfile(HERE / name, fixture / name)
        try:
            return score(read(outputs), fixture)
        except (ValueError, KeyError, IndexError, TypeError, FileNotFoundError) as exc:
            return {"passed": False, "error": str(exc)}


def grade(directory):
    report = []
    sessions = {}
    variants = read(HERE / "variant-b.json")
    score = run_path(str(HERE.parents[1] / "scripts" / "accept_projects.py"))["score"]
    for number, phase, variant, method, site in schedule(directory):
        row = read(site / "record.json")
        if (row["phase"], row["variant"], row["method"]) != (phase, variant, method):
            raise ValueError(f"Round {number}/{phase} differs from its scheduled task")
        entry = dict(row, round=number, status="unmeasured", total_s=None, science=None)
        report.append(entry)
        if not row.get("session_id"):
            entry.update(authoring_s=None, execution_s=None, rework_s=None, calls=None, tokens=None)
            continue
        identity = (row["session_id"], row["actor"], row["participation"])
        if not row["actor"] or row["participation"] not in {"independent", "implementation_participant"}:
            raise ValueError("Identify the participant/version and their role")
        if phase == "first":
            if any(identity[0] == seen[0] for seen in sessions.values()):
                raise ValueError("Use a fresh session for each first delivery")
            sessions[number] = identity
        else:
            if sessions.get(number) != identity:
                raise ValueError("The paired reuse delivery needs the same participant and session")
            base = site.parent / "solution.tar"
            if not base.is_file() or sha256(base.read_bytes()).hexdigest() != row["base_work_sha256"]:
                raise ValueError("Reuse must identify the first delivery's retained solution.tar")

        transcript = (site / "transcript.jsonl").read_bytes()
        if not transcript.strip() or not all(
            isinstance(json.loads(line), dict) for line in transcript.splitlines() if line.strip()
        ):
            raise ValueError(f"Round {number}/{phase} needs actual JSONL interaction records")
        for key in ("authoring_s", "execution_s", "rework_s", "calls", "tokens"):
            value = row[key]
            valid_types = (int,) if key in {"calls", "tokens"} else (int, float)
            if value is not None and (
                type(value) not in valid_types or not math.isfinite(value) or value < 0
            ):
                raise ValueError(f"Invalid {key} for round {number}/{phase}")
        times = [row[k] for k in ("authoring_s", "execution_s", "rework_s")]
        entry.update(
            status="recorded", total_s=sum(times) if None not in times else None,
            science=score_product(site / "outputs.json", variant, variants, score),
            transcript_sha256=sha256(transcript).hexdigest(),
        )
    measured = [r for r in report if r["status"] == "recorded"]
    status = "complete" if len(measured) == len(report) else "partial" if measured else "unmeasured"
    result = {"status": status, "scored_at": datetime.now(timezone.utc).isoformat(),
              "rounds": report, "actors": sorted({r["actor"] for r in measured})}
    write(directory / "comparison.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "score"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = (issue if args.command == "prepare" else grade)(args.directory.resolve())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
