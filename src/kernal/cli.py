"""JSON commands for one local workspace."""

import argparse
import json
from pathlib import Path
import sys

from .api import ACTIONS, dispatch


def main(argv=None):
    parser = argparse.ArgumentParser(prog="kernal")
    parser.add_argument("--workspace", type=Path, default=Path(".kernal"))
    parser.add_argument("action", choices=ACTIONS)
    parser.add_argument("--input", default="-", help="JSON request file or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.input == "-":
            request = json.load(sys.stdin)
            base = Path.cwd()
        else:
            path = Path(args.input).resolve()
            request = json.loads(path.read_text(encoding="utf-8"))
            base = path.parent
        if not isinstance(request, dict) or request.get("action", args.action) != args.action:
            raise ValueError("Expected a request object for the selected action")
        result = dispatch(args.workspace, dict(request, action=args.action), base)
    except (OSError, ValueError) as error:
        result = {
            "action": args.action,
            "error": {"code": "invalid_request", "message": str(error), "path": ""},
        }
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return int("error" in result)
