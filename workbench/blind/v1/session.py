"""Prepare a blind task workspace, record public requests, or calibrate the rubric."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from .score import TASKS
from workbench.environment import activate, inventory
from workbench.runner import connect, discover_system, read_scenario, run_case

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


async def prepare(directory, actor, model, calibrate):
    directory.mkdir(parents=True, exist_ok=False)
    env_file = directory / "environment.json"
    env_file.write_text(json.dumps(inventory(), sort_keys=True, indent=2))
    (directory / "session.json").write_text(
        json.dumps(
            {"actor": actor, "model": model, "started": datetime.now(timezone.utc).isoformat()},
            indent=2,
        )
    )
    for name, spec in TASKS.items():
        site = directory / name
        site.mkdir()
        # Bootstrap and grading are operator work, outside the participant's call log.
        async with connect("mcp", site, ROOT / ".venv/bin") as client:
            catalog = await client.request("discover", {}, mode="describe")
            (site / "starting-snapshot.json").write_text(json.dumps(catalog["registry_key"]))
            systems = {}
            for system in ("water", "scale"):
                scenario = read_scenario(system)
                root, goal, package = await discover_system(client, scenario)
                systems[system] = root, goal
                result = await client.request("register", {"package_ref": package}, mode="qualify")
                if result["status"] != "passed":
                    raise ValueError(f"{system}: {result}")
            (site / "calls.jsonl").rename(site / "preparation.jsonl")
            if not calibrate:
                continue
            system = spec["scenario_dir"]
            scenario = read_scenario(system)
            root, goal = systems[system]
            await client.request("discover", {"output_type": spec["output"]}, mode="search")
            materials = HERE / name / "materials"
            paths = {
                port_name: str(materials / filename)
                for port_name, filename in spec["nominal_files"].items()
            }
            await run_case(client, system, scenario, root, goal, paths, handoff=True)
            for filename, port_name in spec["negative"].items():
                await run_case(
                    client,
                    system,
                    scenario,
                    root,
                    goal,
                    paths | {port_name: str(materials / filename)},
                    expected="failed",
                )
            print(f"{name}: recorded deterministic nominal and negative calls", flush=True)


async def capture(site, request):
    async with connect("cli", site, ROOT / ".venv/bin") as client:
        # Preserve the participant's message, including idempotency keys and errors.
        reply = await client.send(request)
        with (site / "calls.jsonl").open("a", encoding="utf8") as stream:
            stream.write(
                json.dumps({"request": request, "response": reply}, ensure_ascii=False) + "\n"
            )
        print(json.dumps(reply, ensure_ascii=False))
        return int("error" in reply)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    prepare_cmd = commands.add_parser("prepare")
    prepare_cmd.add_argument("directory", type=Path)
    prepare_cmd.add_argument("--model", required=True)
    commands.add_parser("calibrate").add_argument("directory", type=Path)
    record = commands.add_parser("call")
    record.add_argument("directory", type=Path)
    record.add_argument("case", choices=TASKS)
    args = cli.parse_args()
    activate()
    if args.command == "call":
        return asyncio.run(capture(args.directory.resolve() / args.case, json.load(sys.stdin)))
    real = args.command == "prepare"
    asyncio.run(
        prepare(
            args.directory.resolve(),
            "external_ai" if real else "deterministic",
            args.model if real else None,
            not real,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
