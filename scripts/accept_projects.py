"""Run both project transports and a plain Python baseline against the same cold-chain task."""

import argparse
import asyncio
from datetime import datetime, timezone
from fractions import Fraction
import json
from pathlib import Path
from runpy import run_path
from shutil import copytree, ignore_patterns
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from workbench.runner import connect  # noqa: E402

EXAMPLE = ROOT / "examples" / "cold-chain"


def read(name, directory=EXAMPLE):
    return json.loads((directory / name).read_bytes())


def score(outputs, directory=EXAMPLE):
    checks = run_path(str(EXAMPLE / "reference.py"))
    project = read("project.json", directory)
    materials = {k: read(s["file"], directory) for k, s in project["materials"].items()}
    history, configuration = outputs["history"], outputs["configuration"]
    context = {
        "reference": read("reference.json", directory),
        "parameters": {"design": {"period_ticks": configuration["period_ticks"]}},
    }
    observed = checks["history"]({"output": history, "materials": materials}, context)
    design = checks["configuration"]({"output": configuration, "materials": materials}, context)
    heldout = checks["heldout"](configuration, read("heldout.json", directory), materials["spec"])
    parameters = next(step for step in project["steps"] if step["id"] == "design")["parameters"][
        "period_ticks"
    ]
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
    cheapest = min(cost for cost, _ in choices)
    gates = {
        "historical_reference": observed is True,
        "conditional_alarm_proof": isinstance(design, dict) and design["verdict"] == "conditional",
        "lowest_feasible_cost": configuration["period_ticks"]
        in {period for cost, period in choices if cost == cheapest},
        "heldout_event": heldout["passed"],
    }
    return {"passed": all(gates.values()), "gates": gates, "heldout": heldout}


async def scenario(transport, output, binaries):
    site = output / transport
    site.mkdir()
    project = copytree(EXAMPLE, site / "project", ignore=ignore_patterns("__pycache__"))
    started = monotonic()
    async with connect(transport, site, binaries) as client:
        preview = await client.request("plan", {"project": str(project)})
        if not any(gap["kind"] == "missing_capability" for gap in preview["gaps"]):
            raise ValueError(f"Planning did not identify the missing capability: {preview}")
        result = await client.request("run", {"project": str(project)})
        ref = result["project_ref"]
        if not result["gaps"] or "missing_ticks" not in json.dumps(result["gaps"]):
            raise ValueError(f"Expected a missing sampling-gap capability: {result}")
        await client.request("submit", {"project_ref": ref, "step": read("handoff.json", project)})
        finished = await client.request("resume", {"project_ref": ref})
        if finished["project_ref"] != ref or set(finished.get("outputs", {})) != {
            "history",
            "configuration",
        }:
            raise ValueError(f"Resumption did not yield the requested products: {finished}")
        products = {
            name: json.loads(await client.artifact(value))
            for name, value in finished["outputs"].items()
        }
        if finished["status"] != "succeeded" or finished.get("optimal") is not True:
            raise ValueError(f"Project did not establish the lowest feasible cost: {finished}")
        holdout = next((j for j in finished["judgments"] if j["claim"] == "heldout-alarm"), None)
        if not holdout or holdout["verdict"] != "supported" or not holdout["reference_ref"]:
            raise ValueError("The winning project lacks an independently scored holdout judgment")
        winning = next(a for a in finished["attempts"] if a["outputs"] == finished["outputs"])
        registered_components = []
        for execution_ref in winning["executions"]:
            trace = await client.request(
                "inspect", {"execution_ref": execution_ref}, projection="trace"
            )
            registered_components.append(trace["trace"]["component_id"])
        expected = {
            "ncap://local.noema/transforms/celsius_point_to_kelvin",
            "ncap://local.noema/transforms/device_ticks_to_utc",
        }
        if set(registered_components) != expected:
            raise ValueError(
                f"Expected registered temperature and clock transformations: {registered_components}"
            )
        result = {
            "project_ref": ref,
            "registered_components": registered_components,
            "initial_gaps": result["gaps"],
            "result": finished,
            "elapsed_s": monotonic() - started,
            "outputs": products,
            "public_requests": client.calls,
            "science": score(products),
        }
    return result


async def run(directory, binaries, transports):
    directory.mkdir(parents=True, exist_ok=False)
    direct = run_path(str(EXAMPLE / "direct.py"))["solve"](EXAMPLE)
    direct["science"] = score(direct["outputs"])
    result = {
        "actor": "deterministic",
        "authoring_time_s": None,
        "direct_python": direct,
        "transports": {},
    }
    for transport in transports:
        result["transports"][transport] = await scenario(transport, directory, binaries)
    result["passed"] = direct["science"]["passed"] and all(
        record["science"]["passed"] and record["outputs"] == direct["outputs"]
        for record in result["transports"].values()
    )
    report = directory / "comparison.json"
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"passed": result["passed"], "report": str(report)}, ensure_ascii=False))
    return int(not result["passed"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transport", choices=("cli", "mcp", "both"), default="both")
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    directory = args.output or ROOT / ".workbench-runs" / (
        "cold-chain-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    return asyncio.run(
        run(
            directory.resolve(),
            args.bin_dir.resolve(),
            ["cli", "mcp"] if args.transport == "both" else [args.transport],
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
