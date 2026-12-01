"""Read the same installed, offline contracts for local requests and MCP tools."""

from copy import deepcopy
from functools import cache
from importlib.resources import files
import json
from urllib.parse import urldefrag, urljoin

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .store import Problem


@cache
def schemas():
    root = files("kernal").joinpath("schemas")
    documents = {}
    for directory, prefix in ((root, ""), (root.joinpath("protocol"), "protocol/")):
        for path in directory.iterdir():
            if path.name.endswith(".schema.json"):
                key = prefix + path.name.removesuffix(".schema.json")
                documents[key] = json.loads(path.read_text(encoding="utf-8"))
    return documents


@cache
def registry():
    return Registry().with_resources(
        (document["$id"], Resource.from_contents(document)) for document in schemas().values()
    )


@cache
def validator(family, definition=None):
    schema = schemas()[family]
    if definition:
        schema = {"$ref": f"{schema['$id']}#/$defs/{definition}"}
    return Draft202012Validator(schema, registry=registry(), format_checker=FormatChecker())


def validate(family, value, definition=None):
    if family == "protocol" and definition in {"request", "response"} and isinstance(value, dict):
        action = "protocol/" + str(value.get("action", ""))
        if action in schemas():
            family = action
            branches = schemas()[action]["$defs"][definition]["oneOf"]
            for index, branch in enumerate(branches):
                selectors = branch["properties"]
                if all(
                    (key in value) == (key in selectors)
                    and (key not in selectors or value[key] == selectors[key]["const"])
                    for key in ("mode", "projection")
                ):
                    definition = f"{definition}/oneOf/{index}"
                    break
    error = next(validator(family, definition).iter_errors(value), None)
    if error:
        path = "".join("/" + str(x).replace("~", "~0").replace("/", "~1") for x in error.path)
        message = error.message
        if len(message) > 320:
            message = f"Invalid {definition or family} ({error.validator})"
        raise Problem("invalid_request", message, path)


@cache
def tool_schema(action):
    """Bundle one action and all reachable JSON pointers for standalone MCP clients."""
    documents = schemas()
    ids = {document["$id"]: family for family, document in documents.items()}
    definitions = {}

    def localized(value, base):
        if isinstance(value, list):
            return [localized(item, base) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            uri, fragment = urldefrag(urljoin(base, value["$ref"]))
            family = ids[uri]
            label = family.replace("/", "_") + fragment.replace("/$defs/", "_")
            if label not in definitions:
                target = documents[family]
                for key in fragment.split("/")[1:]:
                    target = target[key.replace("~1", "/").replace("~0", "~")]
                definitions[label] = {}
                definitions[label] = localized(target, uri)
            return {"$ref": "#/$defs/" + label}
        return {
            k: localized(v, base) for k, v in value.items() if k not in ("$id", "$defs", "$schema")
        }

    document = documents["protocol/" + action]
    variants = []
    for branch in document["$defs"]["request"]["oneOf"]:
        body = deepcopy(branch)
        del body["properties"]["action"]
        body["required"].remove("action")
        variants.append(localized(body, document["$id"]))
    return {
        "type": "object",
        "$schema": document["$schema"],
        "oneOf": variants,
        "$defs": definitions,
    }
