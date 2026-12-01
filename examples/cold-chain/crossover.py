"""Prepare a counterbalanced comparison and grade participant-supplied products."""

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
    for index, (variant, method) in enumerate(ORDER, 1):
        site = directory / str(index)
        site.mkdir()
        write(
            site / "record.json",
            {
                "actor": None,
                "session_id": None,
                "variant": variant,
                "method": method,
                "authoring_s": None,
                "execution_s": None,
                "rework_s": None,
                "calls": None,
                "tokens": None,
            },
        )
    return {"status": "unmeasured", "order": ORDER}


def grade(directory):
    report = []
    variants = read(HERE / "variant-b.json")
    score = run_path(str(HERE.parents[1] / "scripts" / "accept_projects.py"))["score"]

    sessions = set()
    for index, (variant, method) in enumerate(ORDER, 1):
        site = directory / str(index)
        row = read(site / "record.json")
        if (row.get("variant"), row.get("method")) != (variant, method):
            raise ValueError(f"Round {index} has a different scheduled method or task")
        if not row.get("session_id"):
            report.append({"round": index, "status": "unmeasured"})
            continue
        if not row.get("actor") or row["session_id"] in sessions:
            raise ValueError("Supply actor/version and a separate fresh session ID per round")
        sessions.add(row["session_id"])
        transcript = (site / "transcript.jsonl").read_bytes()
        if not transcript.strip() or not all(
            isinstance(json.loads(line), dict) for line in transcript.splitlines() if line.strip()
        ):
            raise ValueError(f"Round {index} needs actual JSONL interaction records")
        for key in ("authoring_s", "execution_s", "rework_s", "calls", "tokens"):
            value = row[key]
            if value is not None and (
                type(value) not in {float, int} or not math.isfinite(value) or value < 0
            ):
                raise ValueError(f"Invalid {key} for round {index}")
        with TemporaryDirectory() as temporary:
            fixture = Path(temporary)
            for name in (
                "project.json",
                "reference.json",
                "readings.json",
                "clock.json",
                "policy.json",
                "heldout.json",
            ):
                if variant == "B" and name in variants:
                    write(fixture / name, variants[name])
                else:
                    copyfile(HERE / name, fixture / name)
            try:
                science = score(read(site / "outputs.json"), fixture)
            except (ValueError, KeyError, IndexError, TypeError, FileNotFoundError) as exc:
                science = {"passed": False, "error": str(exc)}
        report.append(
            {
                **row,
                "round": index,
                "status": "recorded",
                "science": science,
                "transcript_sha256": sha256(transcript).hexdigest(),
            }
        )
    status = (
        "complete" if len(sessions) == len(ORDER) else ("partial" if sessions else "unmeasured")
    )
    result = {
        "status": status,
        "scored_at": datetime.now(timezone.utc).isoformat(),
        "rounds": report,
    }
    actors = sorted({r["actor"] for r in report if r["status"] == "recorded"})
    result["actors"] = actors
    if status == "complete" and len(actors) == 1 and all(r["science"]["passed"] for r in report):
        by_variant = {}
        for variant in ("A", "B"):
            durations = {}
            for row in (r for r in report if r["variant"] == variant):
                times = [row[k] for k in ("authoring_s", "execution_s", "rework_s")]
                durations[row["method"]] = sum(times) if None not in times else None
            by_variant[variant] = durations
        result["correct_delivery_seconds"] = by_variant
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
