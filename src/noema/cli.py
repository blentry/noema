"""JSON command interface to local engineering processes."""

import argparse
import json
import sys

from . import api


def main():
    parser = argparse.ArgumentParser(prog="noema")
    parser.add_argument("operation", choices=("open_project", "discover", "advance", "inspect", "operate"))
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--json", default="-", help="JSON arguments file, or - for standard input")
    args = parser.parse_args()
    try:
        if args.json == "-":
            raw = sys.stdin.read()
        else:
            with open(args.json, encoding="utf-8") as stream:
                raw = stream.read()
        parameters = json.loads(raw) if raw.strip() else {}
        result = getattr(api, args.operation)(args.project_root, **parameters)
    except Exception as error:
        json.dump({"error": {"type": type(error).__name__, "message": str(error),
                             "issues": getattr(error, "issues", [])}}, sys.stdout)
        sys.stdout.write("\n")
        raise SystemExit(1) from None
    json.dump(result, sys.stdout, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
