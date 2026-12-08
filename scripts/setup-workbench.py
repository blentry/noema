"""Install, check and run the local software lab from a checkout or unpacked source distribution."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parents[1]


def save(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def main():
    sys.path.insert(0, str(ROOT))
    from workbench import environment

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install", help="Install the full native and Python toolchain")
    commands.add_parser("fetch", help="Fetch and verify source materials for offline replay")
    for name in ("doctor", "plan", "run"):
        cmd = commands.add_parser(name)
        cmd.add_argument(
            "--output", type=Path, help="New report directory (default: .workbench-runs/...)"
        )
        if name in {"plan", "run"}:
            cmd.add_argument("--transport", choices=("both", "cli", "mcp"), default="both")
            cmd.add_argument("--scenario", choices=("all", "water", "scale"), default="all")
    args = parser.parse_args()

    if args.command == "install":
        environment.install()
        return
    if args.command == "fetch":
        entries = environment.fetch()
        print(f"Verified {len(entries)} source records. Data cache: {environment.CACHE / 'data'}")
        return

    # Load native runtime paths before launching Python to run the compiled scientific packages.
    environment.activate()
    venv = ROOT / ".venv"
    if args.command in {"doctor", "run"} and Path(sys.prefix).resolve() != venv.resolve():
        interpreter = venv / "bin/python"
        if not interpreter.exists():
            parser.error("Run python3 scripts/setup-workbench.py install first")
        os.execv(interpreter, [str(interpreter), str(Path(__file__).resolve()), *sys.argv[1:]])

    if args.output is None:
        parent = ROOT / ".workbench-runs"
        parent.mkdir(exist_ok=True)
        directory = Path(mkdtemp(prefix=args.command + "-", dir=parent))
    else:
        directory = args.output.resolve()
        directory.mkdir(parents=True, exist_ok=False)
    print(f"Report directory: {directory}", flush=True)
    try:
        if args.command == "doctor":
            save(directory / "environment.json", environment.inventory())
            from workbench.benchmarks import suite
            from kernal_library.voltage_sampling import simulate as instrument
            from kernal_library.beam_scale import simulate as scale
            from kernal_library.thermostatic_loop import simulate as water

            results = {}
            for label, verify in (
                ("references", suite.doctor),
                ("instrument", instrument.doctor),
                ("water", water.doctor),
                ("scale", scale.doctor),
            ):
                save(directory / f"{label}.json", verify())
                results[label] = "pass"
                print(f"PASS {label}", flush=True)
        else:
            from workbench.runner import prepare, replay, connect

            transports = ("cli", "mcp") if args.transport == "both" else (args.transport,)
            scenarios = ("water", "scale") if args.scenario == "all" else (args.scenario,)

            async def exercise():
                if args.command == "plan":
                    return await prepare(
                        directory, transports, Path(sys.executable).parent, scenarios
                    )
                reports = {}
                for transport in transports:
                    async with connect(transport, directory / transport, venv / "bin") as client:
                        reports[transport] = {
                            name: await replay(client, name) for name in scenarios
                        }
                return reports

            results = asyncio.run(exercise())
        save(directory / "success.json", {"status": "passed", "checks": results})
    except Exception as error:
        save(
            directory / "failure.json",
            {"status": "failed", "error": str(error), "type": type(error).__name__},
        )
        raise


if __name__ == "__main__":
    main()
