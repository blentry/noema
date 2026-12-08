"""Prepare the cold-chain graph or score a supplied product against the original independent oracle."""

import argparse
import asyncio
from fractions import Fraction
import json
from pathlib import Path
from runpy import run_path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workbench.runner import connect  # noqa: E402

EXAMPLE = ROOT / "examples" / "cold-chain"


def read(name, directory=EXAMPLE):
    return json.loads((directory / name).read_bytes())


def score(outputs, directory=EXAMPLE):
    checks = run_path(str(EXAMPLE / "reference.py"))
    project = read("task.json", directory)
    materials = {k: read(s, directory) for k, s in project["materials"].items()}
    history, configuration = outputs["history"], outputs["configuration"]
    context = {
        "reference": read("reference.json", directory),
        "parameters": {"design": {"period_ticks": configuration["period_ticks"]}},
    }
    observed = checks["history"]({"output": history, "materials": materials}, context)
    design = checks["configuration"]({"output": configuration, "materials": materials}, context)
    heldout = checks["heldout"](configuration, read("heldout.json", directory), materials["spec"])
    parameters = project["period_ticks"]
    choices = []

    policy = materials["spec"]
    for period, cost in zip(parameters["choices"], parameters["costs"], strict=True):
        gap = (
            Fraction(str(policy["maximum_tick_s"]))
            * period
            * (1 + policy["maximum_consecutive_drops"])
        )
        if (
            gap < policy["event_duration_s"]
            and gap + policy["alarm_latency_s"] <= policy["alarm_deadline_s"]
        ):
            choices.append((cost, period))
    cheapest = min((cost for cost, _ in choices), default=None)
    gates = {
        "historical_reference": observed is True,
        "conditional_alarm_proof": isinstance(design, dict) and design["verdict"] == "conditional",
        "lowest_feasible_cost": configuration["period_ticks"]
        in {period for cost, period in choices if cost == cheapest},
        "heldout_event": heldout["passed"],
    }
    return {"passed": all(gates.values()), "gates": gates, "heldout": heldout}


async def prepare(client):
    from importlib.resources import files

    for path in [
        *(EXAMPLE / f for f in ("analysis.py", "reference.py", "chart.py", "heldout.json")),
        files("kernal_library.value_conversion").joinpath("convert.py"),
    ]:
        await client.request("blob", file=str(path))
    await client.request("publish", kind="knowledge", file=str(EXAMPLE / "project.json"))
    from workbench.runner import plan_example

    return await plan_example(client, EXAMPLE / "goal.json")


async def main():
    parser = argparse.ArgumentParser(description="Prepare and plan the native cold-chain example.")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--transport", choices=("cli", "mcp"), default="cli")
    args = parser.parse_args()
    async with connect(args.transport, args.directory, Path(sys.executable).parent) as client:
        result = await prepare(client)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result["status"] != "ready")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
