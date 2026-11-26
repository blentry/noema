"""The installed schema set is shared by both transports and by authors."""

from functools import cache
from importlib.resources import files
import json

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .store import Problem


@cache
def schemas():
    result = {}
    for path in files("kernal").joinpath("schemas").iterdir():
        if path.name.endswith(".schema.json"):
            doc = json.loads(path.read_text(encoding="utf-8"))
            result[path.name.split(".")[0]] = doc
    return result


@cache
def registry():
    return Registry().with_resources(
        (s["$id"], Resource.from_contents(s)) for s in schemas().values()
    )


@cache
def validator(family, definition=None):
    schema = schemas()[family]
    if definition:
        schema = {"$ref": f"{schema['$id']}#/$defs/{definition}"}
    return Draft202012Validator(schema, registry=registry(), format_checker=FormatChecker())


def validate(family, value, definition=None):
    if family == "protocol" and definition in {"request", "response"} and isinstance(value, dict):
        for index, branch in enumerate(schemas()[family]["$defs"][definition]["oneOf"]):
            props = branch["properties"]
            selectors = (k for k in ("action", "mode", "projection") if k in props)
            if all(value.get(k) == props[k]["const"] for k in selectors):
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
    """Bundle the published JSON pointers so an offline MCP client can inspect every argument."""
    from copy import deepcopy
    from urllib.parse import urldefrag, urljoin

    documents = schemas()
    ids = {doc["$id"]: name for name, doc in documents.items()}
    definitions = {}

    def localized(value, base):
        if isinstance(value, list):
            return [localized(item, base) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            target, fragment = urldefrag(urljoin(base, value["$ref"]))
            family = ids[target]
            label = family + fragment.replace("/$defs/", "_")
            if label not in definitions:
                obj = documents[family]
                for key in fragment.split("/")[1:]:
                    obj = obj[key.replace("~1", "/").replace("~0", "~")]
                definitions[label] = {}
                definitions[label] = localized(obj, target)
            return {"$ref": "#/$defs/" + label}
        return {
            k: localized(v, base) for k, v in value.items() if k not in ("$id", "$defs", "$schema")
        }

    protocol = documents["protocol"]
    variants = []
    for branch in protocol["$defs"]["request"]["oneOf"]:
        if branch["properties"]["action"]["const"] == action:
            body = deepcopy(branch)
            del body["properties"]["action"]
            body["required"].remove("action")
            variants.append(localized(body, protocol["$id"]))
    return {
        "type": "object",
        "$schema": protocol["$schema"],
        "oneOf": variants,
        "$defs": definitions,
    }
