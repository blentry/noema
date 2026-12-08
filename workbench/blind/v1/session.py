"""Prepare a blind task workspace and record native public requests."""

import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from .score import TASKS
from workbench.environment import activate
from workbench.runner import connect

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


async def prepare(directory, model):
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "session.json").write_text(
        json.dumps(
            {
                "actor": "external_ai",
                "model": model,
                "started": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )
    for name in TASKS:
        site = directory / name
        async with connect("mcp", site, Path(sys.executable).parent) as client:
            catalog = await client.request("discover")
            (site / "starting-catalog.json").write_text(json.dumps(catalog, indent=2))
            (site / "calls.jsonl").rename(site / "preparation.jsonl")


async def capture(site, request):
    async with connect("cli", site, Path(sys.executable).parent) as client:
        reply = await client.call(request)
        print(json.dumps(reply, ensure_ascii=False))
        return int("error" in reply)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    prepare_cmd = commands.add_parser("prepare")
    prepare_cmd.add_argument("directory", type=Path)
    prepare_cmd.add_argument("--model", required=True)
    record = commands.add_parser("call")
    record.add_argument("directory", type=Path)
    record.add_argument("case", choices=TASKS)
    args = cli.parse_args()
    activate()
    if args.command == "call":
        return asyncio.run(capture(args.directory.resolve() / args.case, json.load(sys.stdin)))
    asyncio.run(prepare(args.directory.resolve(), args.model))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
