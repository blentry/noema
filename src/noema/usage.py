"""One offline structure contract for authoring, discovery and concrete bindings."""

from copy import deepcopy
from fractions import Fraction
from functools import lru_cache
import json
import math
import re

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pyoxigraph import Literal, NamedNode
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from .knowledge import n, read_port
from .rdf import RDF, RDF_TYPE


DIALECT = "https://json-schema.org/draft/2020-12/schema"
_MISSING = object()


def _pointer(path):
    return "".join("/" + str(k).replace("~", "~0").replace("/", "~1") for k in path)


@lru_cache(maxsize=512)
def _validator(text):
    schema = json.loads(text)
    if not isinstance(schema, dict) or schema.get("$schema", DIALECT) != DIALECT:
        raise ValueError("Expected a JSON Schema object")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise ValueError(f"Invalid schema at {_pointer(error.path)}: {error.message}") from error

    # Traverse schemas, not instance data inside const, examples or defaults.
    root = Resource.from_contents(schema, default_specification=DRAFT202012)
    registry = Registry().with_resource("", root)
    resolver = registry.resolver()
    pending = [root]
    while pending:
        resource = pending.pop()
        obj = resource.contents
        if not isinstance(obj, dict):
            continue
        if obj.get("$schema", DIALECT) != DIALECT or (resource is not root and "$id" in obj):
            raise ValueError("Expected a self-contained 2020-12 schema")
        for keyword in ("$ref", "$dynamicRef"):
            if keyword in obj:
                uri = obj[keyword]
                if not uri.startswith("#"):
                    raise ValueError(f"Expected a local schema reference: {uri}")
                try:
                    target = resolver.lookup(uri).contents
                except Unresolvable as error:
                    raise ValueError(f"Unresolved schema reference: {uri}") from error
                if not isinstance(target, (dict, bool)):
                    raise ValueError(f"Expected a schema at {uri}")
        pending.extend(resource.subresources())
    return Draft202012Validator(schema, registry=registry)


def _encoded(schema):
    return json.dumps(schema, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def structural(schema, pointer):
    """Project the simple constraints of an explicitly addressed semantic field."""
    current = _validator(_encoded(schema)).schema
    for key in pointer.split("/")[1:]:
        if not isinstance(current, dict):
            return {}
        if "$ref" in current:
            current = Registry().resolver_with_root(
                Resource.from_contents(schema, default_specification=DRAFT202012)
            ).lookup(current["$ref"]).contents
        token = key.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict):
            return {}
        if current.get("type") == "array" and token.isdigit():
            prefix = current.get("prefixItems", [])
            current = prefix[int(token)] if int(token) < len(prefix) else current.get("items")
        else:
            current = current.get("properties", {}).get(token, current.get("additionalProperties"))
    if current is False:
        raise ValueError(f"Schema forbids declared field {pointer}")
    if not isinstance(current, dict):
        return {}
    return {
        facet: current[key]
        for key, facet in (("type", "valueType"), ("minimum", "min"), ("maximum", "max"))
        if key in current and not isinstance(current[key], list)
    }


def read(declarations, node, facets):
    if not declarations:
        return None
    if len(declarations) != 1:
        raise ValueError(f"Ambiguous schema on {node}")
    (term,) = declarations
    if not isinstance(term, Literal) or term.datatype.value != RDF + "JSON":
        raise ValueError(f"Expected rdf:JSON schema on {node}")
    schema = _validator(term.value).schema
    for path, fields in facets.items():
        for key, constraint in structural(schema, path).items():
            if key in fields:
                value = fields[key]
                if key == "valueType":
                    value = value.value
                else:
                    constraint = Fraction(str(constraint))
                if value != constraint:
                    raise ValueError(f"Schema conflicts with {key} at {node}{path}")
    return deepcopy(schema)


def describe(port):
    result = port.witness()
    if port.schema is not None:
        schema = deepcopy(port.schema)
        pending = [Resource.from_contents(schema, default_specification=DRAFT202012)]
        while pending:
            resource = pending.pop()
            if isinstance(resource.contents, dict):
                resource.contents.pop("examples", None)
                pending.extend(resource.subresources())
        result["schema"] = schema
    if port.rules:
        result["rules"] = {
            key: (value == Literal(True) if key in {"requireActivity", "preferGiven"} else value.value)
            for key, value in port.rules.items()
        }
    return result


def _nonfinite(value, path=()):
    if isinstance(value, float) and not math.isfinite(value):
        yield {"pointer": _pointer(path), "keyword": "finite", "message": "Expected a finite number"}
    elif isinstance(value, (list, dict)):
        for k, v in (value.items() if isinstance(value, dict) else enumerate(value)):
            yield from _nonfinite(v, (*path, k))


def issues(port, value=_MISSING):
    """Return JSON Pointer diagnostics without filling a default or consulting examples."""
    schema = port.schema if port else None
    if value is _MISSING:
        required = schema.get("required", []) if schema else []
        return [{"pointer": _pointer([k]) if k is not None else "", "keyword": "required",
                 "message": f"Missing {k}" if k is not None else "Missing value"}
                for k in required or [None]]
    if schema is None:
        return []
    failures = list(_nonfinite(value))
    if failures:
        return failures
    seen = set()
    for error in _validator(_encoded(schema)).iter_errors(value):
        path = list(error.absolute_path)
        rule = _pointer(error.absolute_schema_path)
        if error.validator == "required":
            # jsonschema emits one error per absent key at the parent path.
            if (rule, tuple(path)) in seen:
                continue
            seen.add((rule, tuple(path)))
            for key in error.validator_value:
                if key not in error.instance:
                    failures.append({"pointer": _pointer([*path, key]), "keyword": "required",
                                     "schema_pointer": rule, "message": f"Missing {key}"})
            continue
        if error.validator == "additionalProperties" and error.validator_value is False:
            for key in error.instance.keys() - error.schema.get("properties", {}).keys():
                if not any(re.search(p, key) for p in error.schema.get("patternProperties", ())):
                    failures.append({"pointer": _pointer([*path, key]), "keyword": error.validator,
                                     "schema_pointer": rule, "message": f"Unexpected {key}"})
            continue
        failures.append({"pointer": _pointer(path), "keyword": error.validator,
                         "schema_pointer": rule, "message": error.message[:320]})
    return sorted(failures, key=lambda issue: (issue["pointer"], issue["keyword"], issue["message"]))


def check_inputs(facts, component, values):
    root = component if isinstance(component, NamedNode) else NamedNode(component)
    failures = []
    for node in sorted(facts.values(root, n("inputPort")), key=str):
        concept, port = read_port(facts, node)
        failures.extend({**port.witness(), "concept": concept.value, **issue}
                        for issue in issues(port, values.get(port.name, _MISSING)))
    return failures


def examples(facts, component):
    """Link qualification values, leaving their potentially large bytes in the object store."""
    ports = {p: read_port(facts, p)[1].name for p in facts.values(component, n("inputPort"))}
    for case in sorted(facts.rows, key=str):
        if n("QualificationCase") not in facts.values(case, RDF_TYPE) or (
            component not in facts.values(case, n("component"))
            or facts.graph not in facts.values(case, n("componentGraph"))
        ):
            continue
        inputs = {}
        for scope in facts.values(case, n("scope")):
            for material in facts.values(scope, n("material")):
                for port in facts.values(material, n("port")):
                    for source in facts.iris(material, n("source")):
                        if port in ports and re.fullmatch(r"urn:noema:blob:sha256:[0-9a-f]{64}", source.value):
                            inputs[ports[port]] = source.value
        if inputs and len(inputs) == len(ports):
            basis = sorted(v.value for oracle in facts.values(case, n("oracle"))
                           for v in facts.values(oracle, NamedNode("http://purl.org/dc/terms/description")))
            yield {"case": case.value, "inputs": inputs, "basis": basis}
