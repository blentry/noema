# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema==4.23.0"]
# ///
"""Validate all example suites offline, resolving only the published local schemas."""
import json
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[1]


def walk_refs(value):
    if isinstance(value, list):
        for item in value:
            yield from walk_refs(item)
    if isinstance(value, dict):
        if "$ref" in value:
            yield value["$ref"]
        for item in value.values():
            yield from walk_refs(item)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def visible_size(content):
    return len(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def fits_first_report(message):
    # These two projections include the complete application-visible MCP payload.
    mcp = {"content": [], "structuredContent": message, "isError": False}
    return max(visible_size(message), visible_size(mcp)) <= 4096


def main():
    schemas = {}
    for path in sorted((ROOT / "schemas").glob("*.schema.json")):
        schema = read(path)
        Draft202012Validator.check_schema(schema)
        if schema["$id"] in schemas:
            raise ValueError(f"Duplicate schema ID: {path}")
        schemas[schema["$id"]] = schema

    # Check references even in optional alternatives unused by the fixtures.
    for identifier, schema in schemas.items():
        for ref in walk_refs(schema):
            base, fragment = urldefrag(urljoin(identifier, ref))
            target = schemas[base]
            if fragment:
                for token in unquote(fragment).removeprefix("/").split("/"):
                    target = target[token.replace("~1", "/").replace("~0", "~")]

    registry = Registry().with_resources(
        (identifier, Resource.from_contents(schema)) for identifier, schema in schemas.items())
    passed = 0
    for identifier, schema in schemas.items():
        family = identifier.rsplit("/", 1)[1].removesuffix(".schema.json")
        validator = Draft202012Validator(schema, registry=registry)
        for expectation in ("valid", "invalid"):
            files = sorted((ROOT / "examples" / family).glob(f"*.{expectation}.json"))
            if not files:
                raise ValueError(f"Missing {expectation} examples for {family}")
            for path in files:
                sample = read(path)
                errors = list(validator.iter_errors(sample))
                if bool(errors) != (expectation == "invalid"):
                    reason = errors[0].message if errors else "unexpectedly valid"
                    raise ValueError(f"{path.name}: {reason}")
                if family == "protocol" and expectation == "valid" and "result" in sample:
                    if not fits_first_report(sample):
                        raise ValueError(f"Oversize short report: {path.name}")
                passed += 1
    protocol = schemas["https://noema.local/schemas/protocol.schema.json"]
    validator = Draft202012Validator(protocol, registry=registry)
    # The byte limit is independent of structural validation and card count.
    oversized = read(ROOT / "examples/protocol/witness.valid.json")
    oversized["result"]["confirmed_steps"] = [f"step_{index}_" + "x" * 150 for index in range(30)]
    if not validator.is_valid(oversized) or fits_first_report(oversized):
        raise ValueError("The valid but oversized report must fail the wire-size check")
    actions = read(ROOT / "examples/action_cases.json")
    for case in actions:
        if validator.is_valid(case["message"]) != case["valid"]:
            raise ValueError(f"Unexpected protocol outcome: {case['name']}")
    print(f"Validated {len(schemas)} schemas, their local references, "
          f"{passed} individual examples and {len(actions)} protocol cases.")


if __name__ == "__main__":
    main()
