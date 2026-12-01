"""Discover the published library and run representative registered calculations as projects."""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "library/kernal_library"
sys.path.insert(0, str(ROOT))
from workbench import environment  # noqa: E402
from workbench.runner import connect  # noqa: E402


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def examples():
    for folder, names in (
        ("integer_solver", ["solve_integer"]),
        ("integer_programs", ["verify_function", "synthesize_function"]),
        ("affine_calibration", ["fit_affine", "bound_affine_error", "evaluate_observations"]),
        ("value_conversion", ["celsius_point_to_kelvin", "device_ticks_to_utc"]),
        ("misra", ["misra1a"]),
        ("sampled_feedback", ["cartpole", "line_follower"]),
    ):
        domain = LIBRARY / folder
        cases = {c["id"]: c for c in read(domain / "cases.json")}
        for name in names:
            case = cases[name]
            materials = {i["port"]["name"]: (domain / i["path"], i["port"]) for i in case["inputs"]}
            oracle = (
                domain / "reference.py"
                if (domain / "reference.py").exists()
                else LIBRARY / "reference.py"
            )
            yield name, case["component_id"], materials, case["reference"], oracle
    for folder in ("thermostatic_loop", "beam_scale"):
        domain = LIBRARY / folder
        assembly = read(domain / "assembly.json")
        suite = read(domain / "qualification.json")
        root = next(case for case in suite["cases"] if case["call"] == "root")
        materials = {
            name: (
                domain / "fixtures" / suite["materials"][name]["file"],
                suite["materials"][name]["port"],
            )
            for name in assembly["inputs"]
        }
        yield folder, assembly["id"], materials, root["reference"], domain / "reference.py"


async def cards_in_snapshot(client):
    page = await client.request("discover", {}, mode="list")
    cards = list(page["cards"])
    snapshot = json.loads(await client.artifact(page["registry_key"]))
    while cursor := page.get("next_cursor"):
        page = await client.request("discover", {"cursor": cursor}, mode="list")
        cards.extend(page["cards"])
    published = {row["ref"] for row in snapshot["components"] if row["status"] == "published"}
    if len(cards) != len(published) or {card["ref"] for card in cards} != published:
        raise ValueError(
            "Paged discovery must cover all published component versions in the snapshot"
        )
    return {card["id"]: card for card in cards}


def prepare(directory, definition, materials, reference, oracle):
    (result_port,) = definition["interface"]["outputs"]
    output = result_port["name"]
    project_materials = {}
    inputs = {}
    for port in definition["interface"]["inputs"]:
        name = port["name"]
        path, source_port = materials[name]
        kind = "project_" + name
        inputs[name] = kind
        project_materials[name] = {
            "type": dict(source_port, type=kind),
            "file": str(path),
            "encoding": "json" if path.suffix == ".json" else "bytes",
        }
    write(directory / "reference.json", reference)
    # Use the scientific domain's existing independent oracle, with the actual project materials.
    (directory / "check.py").write_text(
        "from .oracle import check\n\n"
        "def verify(values, parameters):\n"
        f"    return check({{{output!r}: values['output']}}, "
        "{'inputs': values['materials'], 'reference': parameters['reference']})\n"
    )
    write(
        directory / "project.json",
        {
            "schema": "noema.project/1",
            "target": definition["title"],
            "outputs": ["delivery"],
            "materials": project_materials,
            "steps": [
                {
                    "id": "produce",
                    "inputs": inputs,
                    "outputs": {output: "delivery"},
                    "component": definition["id"],
                }
            ],
            "checks": [
                {
                    "id": "reference",
                    "output": "delivery",
                    "source": "check.py",
                    "function": "verify",
                    "modules": {"oracle": str(oracle), "reference": str(LIBRARY / "reference.py")},
                    "reference": "reference.json",
                }
            ],
            "budget": {"expansions": 500, "trials": 3, "wall_ms": 120000},
        },
    )


async def run(directory, binaries, transport):
    directory.mkdir(parents=True, exist_ok=False)
    environment.activate()
    async with connect(transport, directory, binaries) as client:
        cards = await cards_in_snapshot(client)
        results = {}
        for name, identifier, materials, ref, oracle in examples():
            site = directory / name
            site.mkdir()
            card = cards[identifier]
            entry = await client.request("discover", {"ref": card["ref"]}, mode="describe")
            prepare(site, entry["component"], materials, ref, oracle)
            result = await client.request("run", {"project": str(site)})
            write(site / "result.json", result)
            if result["status"] != "succeeded" or [j["verdict"] for j in result["judgments"]] != [
                "supported"
            ]:
                raise ValueError(f"{name}: {result}")
            (execution_ref,) = result["attempts"][0]["executions"]
            trace = await client.request(
                "inspect", {"execution_ref": execution_ref}, projection="trace"
            )
            if trace["trace"]["component_ref"] != card["ref"]:
                raise ValueError(f"{name}: actual component differs from the discovered version")
            results[name] = {
                "project_ref": result["project_ref"],
                "component_ref": card["ref"],
                "execution_ref": execution_ref,
                "judgments": result["judgments"],
            }
            print(f"{transport} {name}: supported", flush=True)
    write(directory / "summary.json", {"published_components": len(cards), "projects": results})
    print(
        f"Passed {len(results)} projects and discovered {len(cards)} published components. {directory}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--transport", choices=["cli", "mcp"], default="mcp")
    parser.add_argument("--bin-dir", type=Path, default=Path(sys.executable).parent)
    args = parser.parse_args()
    directory = args.output or ROOT / ".workbench-runs" / (
        "library-projects-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    asyncio.run(run(directory.resolve(), args.bin_dir.resolve(), args.transport))


if __name__ == "__main__":
    main()
