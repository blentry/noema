"""Run contract tests and the installed-wheel check, or explicitly select engineering replays."""

import argparse
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]

# These tests actually fit published measurements, simulate the released plants,
# or execute distributed engineering cases. Inventory and synthetic checks stay in unit.
ENGINEERING = {
    "tests.test_affine_estimation.AffineEstimationTests.test_nist_norris_certified_numerical_reference",
    "tests.test_graph_library.GraphLibraryTests.test_four_engineering_assets_with_their_independent_cases",
    "tests.test_graph_library.GraphLibraryTests.test_changed_oracle_rejects_an_otherwise_successful_solver",
    "tests.test_science.ScientificNumericalControls.test_closed_loop_models_and_reversed_sensor",
    "tests.test_science.ScientificNumericalControls.test_misra_reference_and_measurement_direction",
}


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def run_tests(tier):
    sys.path.insert(0, str(ROOT))
    # tests/ is a namespace package. Qualified names preserve cross-test fixture imports.
    modules = [
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for path in sorted((ROOT / "tests").rglob("test_*.py"))
    ]
    loader = unittest.TestLoader()
    discovered = list(cases(loader.loadTestsFromNames(modules)))
    if loader.errors:
        raise SystemExit("\n".join(loader.errors))
    missing = ENGINEERING - {case.id() for case in discovered}
    if missing:
        raise SystemExit("Engineering tests missing from discovery: " + ", ".join(sorted(missing)))
    selected = [
        case for case in discovered if (case.id() in ENGINEERING) == (tier == "engineering")
    ]
    if not selected:
        raise SystemExit(f"No tests selected for {tier}")
    print(f"{tier}: selected {len(selected)} of {len(discovered)} tests.", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(selected))
    return result.wasSuccessful()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "tier",
        nargs="?",
        default="all",
        choices=("all", "unit", "wheel", "engineering"),
        help="all runs unit then wheel (default)",
    )
    tier = parser.parse_args().tier
    if tier != "wheel" and not run_tests("unit" if tier == "all" else tier):
        return 1
    if tier in {"all", "wheel"}:
        subprocess.run(
            [sys.executable, ROOT / "scripts/verify_distribution.py"], cwd=ROOT, check=True
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
