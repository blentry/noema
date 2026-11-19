"""JSON command-line interface for the local research core."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .mmt_runtime import setup_runtime
from .native_method import NativeResearchMethod
from .adoption import AdoptionMethod
from .autonomous_method import AutonomousResearchMethod
from .quantity_method import QuantityResearchMethod
from .revision_method import ModelRevisionMethod
from .revision_methods import QuantityTaskMethod, AffineEstimationMethod, ResidualFeasibilityMethod
from .nonlinear_research import NonlinearResearchMethod, NonlinearTaskMethod
from .state import ResearchCore, ResearchError


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ResearchError(message)


def _read_request(source: str) -> tuple[dict[str, Any], Path]:
    if source == "-":
        raw = sys.stdin.read()
        base_dir = Path.cwd()
    else:
        path = Path(source).resolve()
        raw = path.read_text(encoding="utf-8")
        base_dir = path.parent
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ResearchError("request must be a JSON object")
    return value, base_dir


def main(argv: list[str] | None = None) -> int:
    sys.set_int_max_str_digits(0)
    parser = JsonArgumentParser(prog="kernal")
    parser.add_argument("--data-dir", default=".kernal/current")
    parser.add_argument("--knowledge-dir", default=".kernal/knowledge")
    commands = parser.add_subparsers(
        dest="command", required=True, parser_class=JsonArgumentParser
    )
    setup = commands.add_parser("setup")
    setup.add_argument("--offline", action="store_true")
    setup.add_argument("--force", action="store_true")
    for name in ("submit", "advance", "inspect", "run"):
        command = commands.add_parser(name)
        command.add_argument("--input", required=True)

    try:
        args = parser.parse_args(argv)
        if args.command == "setup":
            print(json.dumps(setup_runtime(offline=args.offline, force=args.force),
                             ensure_ascii=False, separators=(",", ":")))
            return 0
        request, base_dir = _read_request(args.input)
        if args.command == "submit" and any(k in request for k in ("formal_input", "root_input", "declarations", "condition_claims")):
            raise ResearchError("submit accepts goal/context and an MMT native query; JSON mathematical AST and internal bindings are not public inputs")
        with ResearchCore(args.data_dir, methods=(ModelRevisionMethod(), QuantityTaskMethod(), AffineEstimationMethod(),
                          ResidualFeasibilityMethod(), NonlinearResearchMethod(), NonlinearTaskMethod(),
                          QuantityResearchMethod(), AutonomousResearchMethod(), AdoptionMethod(), NativeResearchMethod()),
                          knowledge_dir=args.knowledge_dir, readonly=args.command == "inspect") as core:
            if args.command == "submit":
                result = core.submit(request, base_dir=base_dir)
            elif args.command == "advance":
                result = core.advance(request)
            elif args.command == "run":
                result = core.run(request)
            else:
                result = core.inspect(request)
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (ResearchError, json.JSONDecodeError, UnicodeError) as exc:
        print(json.dumps({"error": {"code": "bad_request", "message": str(exc)}}))
        return 2
    except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
        print(json.dumps({"error": {"code": "local_error", "message": str(exc)}}))
        return 1
