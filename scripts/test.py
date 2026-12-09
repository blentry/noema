"""Run the kernel contract tests and the installed-wheel check."""

import argparse
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def run_tests():
    sys.path.insert(0, str(ROOT))
    # tests/ is a namespace package. Qualified names preserve cross-test fixture imports.
    modules = [
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for path in sorted((ROOT / "tests").rglob("test_*.py"))
    ]
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(modules)
    if loader.errors:
        raise SystemExit("\n".join(loader.errors))
    count = suite.countTestCases()
    if not count:
        raise SystemExit("No kernel tests discovered")
    print(f"Running {count} kernel tests.", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "tier",
        nargs="?",
        default="all",
        choices=("all", "unit", "wheel"),
        help="all runs unit then wheel (default)",
    )
    tier = parser.parse_args().tier
    if tier != "wheel" and not run_tests():
        return 1
    if tier in {"all", "wheel"}:
        subprocess.run(
            [sys.executable, ROOT / "scripts/verify_distribution.py"], cwd=ROOT, check=True
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
