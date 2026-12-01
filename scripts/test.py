"""Run offline tests by cost. Engineering acceptance requires the installed workbench tools."""

import argparse
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
FAST = {
    "test_affine_estimation",
    "test_empirical",
    "test_equation",
    "test_formal_execution",
    "test_protocol_contracts",
    "test_quantity_math",
    "test_qualification_scope",
}


def engineering(module):
    return (
        module.startswith("test_lab_")
        or module.startswith("test_workbench_")
        or module in {"test_blind_workbench", "test_water_component"}
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=("fast", "core", "engineering"))
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    if args.tier == "engineering":
        from workbench.environment import activate

        activate()
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        name = path.stem
        if args.tier == "fast" and name not in FAST:
            continue
        if engineering(name) != (args.tier == "engineering"):
            continue
        suite.addTests(loader.loadTestsFromName(f"tests.{name}"))
    result = unittest.TextTestRunner().run(suite)
    for case, reason in result.skipped:
        print(f"Incomplete: {case}: {reason}", file=sys.stderr)
    if not result.testsRun or not result.wasSuccessful() or result.skipped:
        return 1
    if args.tier == "core":
        for script in ("acceptance.py", "accept_semantic_transforms.py", "accept_projects.py"):
            subprocess.run([sys.executable, ROOT / "scripts" / script], cwd=ROOT, check=True)
    if args.tier == "engineering":
        subprocess.run(
            [sys.executable, ROOT / "scripts/accept_library_projects.py"], cwd=ROOT, check=True
        )
        for options in [["doctor"], ["run", "--transport", "both"]]:
            subprocess.run(
                [sys.executable, ROOT / "scripts/setup-workbench.py", *options],
                cwd=ROOT,
                check=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
