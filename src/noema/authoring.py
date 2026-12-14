"""Compile a compact declaration into a single, unpublished native component graph."""

import json
import re
from urllib.parse import quote

from pyoxigraph import NamedNode

from .graph_workspace import jsonld
from .knowledge import Facts, read_port
from .rdf import NOEMA, RDF, RDFS


CONTEXT = {
    "@vocab": NOEMA,
    "rdfs": RDFS,
    "owl": "http://www.w3.org/2002/07/owl#",
    "dct": "http://purl.org/dc/terms/",
}
_IRIS = {
    "hasUnit", "quantityKind", "subjectType", "subjectVariable", "subjectInstance",
    "subjectResource", "frame", "resourceState", "requiredComponent", "requiredGraph",
}
_FACETS = {
    "unitCode", "role", "positiveDirection", "valueType", "encoding", "environment",
    "geometry", "protocol", "tolerance", "samplingPeriod", "resource", "min", "max", "property",
    "sourcePointer",
} | (_IRIS - {"requiredComponent", "requiredGraph"})
_RELATIONS = {"differentFromPort", "sameSourceAs", "projectFrom"}
_PORT = _FACETS | _RELATIONS | {
    "schema",
    "fields", "pointer", "requireActivity", "preferGiven", "requiredComponent", "requiredGraph",
}


def ref(iri):
    return {"@id": NamedNode(iri).value}


def literal(value):
    return {
        "@type": RDF + "JSON",
        "@value": json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")),
    }


def _fields(obj, required, optional=()):
    if not isinstance(obj, dict):
        raise ValueError(f"Expected an object with {sorted(required)}")
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"Missing fields {sorted(missing)}, unexpected fields {sorted(extra)}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected nonempty {label}")
    return value


def _facets(spec):
    result = {}
    for key, value in spec.items():
        if key in _IRIS:
            result[key] = ref(value)
        elif key in ("requireActivity", "preferGiven"):
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be boolean")
            result[key] = value
        elif key in {"pointer", "sourcePointer"}:
            if not _text(value, key).startswith("/") or re.search(r"~(?![01])", value):
                raise ValueError(f"Invalid JSON pointer {value}")
            result[key] = value
        elif key in _FACETS:
            if isinstance(value, dict) and value.keys() == {"@id"}:
                result[key] = ref(value["@id"])
            elif isinstance(value, (str, int, float)):
                result[key] = value
            else:
                raise ValueError(f"Invalid port facet {key}")
    return result


def ports(specs, root, direction):
    """Name ports by position in the interface, never by their (possibly shared) concept."""
    if not isinstance(specs, list):
        raise ValueError(f"Expected a list of {direction} ports")
    by_name = {}
    for port in specs:
        _fields(port, {"name", "concept"}, _PORT)
        name = _text(port["name"], "port name")
        if name in by_name:
            raise ValueError(f"Repeated {direction} port name: {name}")
        by_name[name] = port
    ids = {name: f"{root}/{direction}/{quote(name, safe='')}" for name in by_name}
    nodes = []
    for name, port in by_name.items():
        node = {
            "@id": ids[name], "@type": "Port", "portName": name, "concept": ref(port["concept"]),
            "resource": "information", "valueType": "object", "encoding": "json", **_facets(port),
        }
        if "schema" in port:
            from . import usage

            derived = usage.structural(port["schema"], "")
            node.update({key: val for key, val in derived.items() if key not in port})
            node["schema"] = literal(port["schema"])
        if ("projectFrom" in port) != ("pointer" in port):
            raise ValueError("A projection requires both projectFrom and pointer")
        for key in _RELATIONS & port.keys():
            target = port[key]
            if not isinstance(target, str) or target not in ids or target == name:
                raise ValueError(f"Invalid {key} target {target} for {name}")
            if key == "projectFrom" and (direction != "out" or "projectFrom" in by_name[target]):
                raise ValueError("projectFrom must reference a primary output")
            node[key] = ref(ids[target])
        if not isinstance(port.get("fields", []), list):
            raise ValueError(f"Expected a list of fields on {name}")
        for i, field in enumerate(port.get("fields", [])):
            _fields(field, {"pointer"}, _FACETS)
            facets = _facets(field)
            if "schema" in port:
                facets = {**usage.structural(port["schema"], field["pointer"]), **facets}
            node.setdefault("field", []).append({"@id": f"{ids[name]}/field/{i}", **facets})
        nodes.append(node)
    return nodes


def _effect(spec):
    if "effect" not in spec:
        return {}
    if spec["effect"] not in ("pure", "read", "external", "delegated"):
        raise ValueError("Unknown execution effect")
    return {"effect": spec["effect"]}


def binding(spec):
    _fields(spec, {"source", "function"}, {"parameters", "effect"})
    if not re.fullmatch(r"urn:noema:blob:sha256:[0-9a-f]{64}", _text(spec["source"], "source")):
        raise ValueError("Expected a SHA-256 blob IRI for source")
    if not _text(spec["function"], "function").isidentifier():
        raise ValueError("Invalid function name")
    result = {"source": ref(spec["source"]), "function": spec["function"], **_effect(spec)}
    if "parameters" in spec:
        if not isinstance(spec["parameters"], dict):
            raise ValueError("Expected a parameters object")
        result["parameters"] = literal(spec["parameters"])
    return result


class Workflow:
    """Append native states to a component, then bind its claim to an optional check."""

    def __init__(self, document):
        self.graph = document["@id"]
        self.nodes = document["@graph"]
        self.component = self.nodes[0]
        self.steps = []

    def step(self, name, state, inputs=None, outputs=None, **fields):
        iri = self.graph + "/workflow/" + name
        node = {"@id": iri, "@type": state, **fields}
        for direction, names in (("input", inputs), ("output", outputs)):
            if names:
                node[direction] = [
                    {
                        "@id": f"{iri}/{direction}/{quote(local, safe='')}",
                        "portName": local, "dataKey": key,
                    }
                    for local, key in names.items()
                ]
        if self.steps:
            self.steps[-1]["next"] = ref(iri)
        else:
            self.component["entry"] = ref(iri)
        self.steps.append(node)
        return node

    def finish(self, checker, inputs, outputs):
        if checker is not None:
            if inputs.keys() & outputs.keys():
                raise ValueError("Check requires distinct input and output names")
            claim = self.component["claim"]
            claim.update(evidenceKind="test", minGrade=2, checker={
                "@id": claim["@id"] + "/criterion", "evidenceKind": "test", **checker,
            })
            check = self.step("verify", "Check", {**inputs, **outputs}, claim=ref(claim["@id"]), **_effect(checker))
            self.component["requiresCheck"] = ref(check["@id"])
        self.step("complete", "Final")
        self.nodes.extend(self.steps)


def _bound(document, execution):
    _fields(execution, {"mode", "source", "function"}, {"parameters", "checker", "effect"})
    if execution["mode"] != "bound":
        raise ValueError("Expected bound execution")
    workflow = Workflow(document)
    inputs = {p["portName"]: p["portName"] for p in workflow.component["inputPort"]}
    outputs = {p["portName"]: p["portName"] for p in workflow.component["outputPort"] if "projectFrom" not in p}
    implementation = {k: v for k, v in execution.items() if k not in {"mode", "checker"}}
    workflow.step("execute", "Bound", inputs, outputs, **binding({**_effect(workflow.component), **implementation}))
    checker = binding(execution["checker"]) if "checker" in execution else None
    workflow.finish(checker, inputs, outputs)


def draft(dataset, *, spec):
    _fields(
        spec, {"component", "version", "scope", "promise", "verification", "inputs", "outputs"},
        {"title", "sources", "dependencies", "execution", "assertions", "effect"},
    )
    component = NamedNode(spec["component"]).value
    version = _text(spec["version"], "version")
    graph = NamedNode(f"{component}:{version}").value
    scope = component + "/scope"
    claim = {
        "@id": graph + "/claim", "@type": "Claim", "scope": ref(scope),
        "statement": _text(spec["promise"], "promise"),
        "verificationMethod": _text(spec["verification"], "verification"),
    }
    node = {
        "@id": component, "@type": "Component", "version": version, **_effect(spec),
        "scope": ref(scope), "claim": claim, "description": _text(spec["scope"], "scope"),
    }
    if "title" in spec:
        node["rdfs:label"] = _text(spec["title"], "title")
    if "sources" in spec:
        if not isinstance(spec["sources"], list):
            raise ValueError("Expected a list of sources")
        node["dct:references"] = [_text(s, "source") for s in spec["sources"]]
    if not spec["outputs"] and 'execution' not in spec:
        raise ValueError("Expected an output port or an executable contribution")
    for direction, key, relation in (("in", "input", "requires"), ("out", "output", "provides")):
        interface = ports(spec[key + "s"], graph, direction)
        node[key + "Port"] = interface
        node[relation] = [ref(c) for c in dict.fromkeys(p["concept"]["@id"] for p in interface)]
    if "assertions" in spec:
        from .inquiry import validate_assertions

        validate_assertions(spec["assertions"], {p["name"] for p in spec["inputs"]},
                            {p["name"] for p in spec["outputs"]})
        node["assertions"] = literal(spec["assertions"])
    nodes = [node]
    deps = spec.get("dependencies", {})
    if not isinstance(deps, dict) or any(not isinstance(v, str) for v in deps.values()):
        raise ValueError("Expected dependencies keyed by name with graph IRIs")
    if deps:
        node["usesGraph"] = [ref(iri) for iri in sorted(set(deps.values()))]
        nodes.append({"@id": graph, "usesGraph": node["usesGraph"]})
    document = {"@context": CONTEXT, "@id": graph, "@graph": nodes}
    facts = Facts.from_quads(NamedNode(graph), jsonld(document))
    for port in node["inputPort"] + node["outputPort"]:
        read_port(facts, NamedNode(port["@id"]))
    if "execution" in spec:
        _bound(document, spec["execution"])
    return {"component": component, "graph": graph, "document": document}
