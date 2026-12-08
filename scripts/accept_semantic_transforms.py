"""Inspect native transformation graphs and their input/output concepts."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.runner import connect  # noqa: E402


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    async with connect("cli", args.directory, Path(sys.executable).parent) as client:
        cards = (await client.request("discover", query="ncap://local.noema/transforms/"))[
            "candidates"
        ]
        if not cards:
            raise ValueError("No installed value conversions found")
        for card in cards:
            graph = await client.request("inspect", graph=card["graph"])
            if not graph["document"] or not card["provides"]:
                raise ValueError(f"Empty transformation: {card['graph']}")
        print(json.dumps(cards, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
