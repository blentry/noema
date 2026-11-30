"""Runtime identity recorded in executions and qualification evidence."""

from importlib import metadata
import platform


def runtime_environment():
    return {
        "python": platform.python_version(),
        "packages": {p: metadata.version(p) for p in ("cvc5", "scipy", "sympy", "numpy")},
    }
