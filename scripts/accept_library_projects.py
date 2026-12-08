"""Publish and plan the distributed science examples in a local workspace."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.runner import connect, plan_example  # noqa: E402


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--transport", choices=("cli", "mcp"), default="cli")
    args = parser.parse_args()
    async with connect(args.transport, args.directory, Path(sys.executable).parent) as client:
        reports = {
            p.name: await plan_example(client, p)
            for p in sorted((ROOT / "examples/science").glob("*.goal.json"))
        }
        print(json.dumps(reports, ensure_ascii=False, indent=2))
        return int(any(report["status"] != "ready" for report in reports.values()))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
