"""Run Noema's behavior tests and distribution checks."""

import argparse
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parent.parent
GROUPS = (
    "knowledge",
    "semantics",
    "planning",
    "execution",
    "evidence",
    "interfaces",
)


def test_modules(group):
    base = ROOT / "tests" / group if group else ROOT / "tests"
    return [
        ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for path in sorted(base.rglob("test_*.py"))
    ]


def run_group(group):
    modules = test_modules(None if group == "all" else group)
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(modules)
    if loader.errors:
        raise SystemExit("\n".join(loader.errors))
    count = suite.countTestCases()
    if not count:
        raise SystemExit(f"No tests discovered for {group}")
    print(f"Running {count} {group} tests.", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def run_release():
    subprocess.run(
        [sys.executable, ROOT / "tests" / "release" / "verify_distribution.py"],
        cwd=ROOT,
        check=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "scope",
        nargs="?",
        default="all",
        choices=("all", "release", *GROUPS),
        help="all runs behavior tests and release checks, release checks archives only",
    )
    scope = parser.parse_args().scope
    if scope == "release":
        run_release()
        return 0
    if not run_group(scope):
        return 1
    if scope == "all":
        run_release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
