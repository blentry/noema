"""Ship ordinary assertion components and bind explicitly adopted qualification methods."""

from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from importlib.resources import files
import json
from types import SimpleNamespace

from pyoxigraph import Literal, NamedNode, Quad

from .. import authoring, graph_workspace as ws, inquiry, knowledge, selected_call
from ..knowledge import n
from ..rdf import RDF_TYPE


_CATALOG = json.loads(files("noema").joinpath("datasets/semantic/verifiers.json").read_bytes())
_BLOB = "urn:noema:blob:"


def _foundation(record):
    source = files(__package__).joinpath(record["module"] + ".py").read_bytes()
    check = files(__package__).joinpath("checks.py").read_bytes()
    execution = {
        "mode": "bound",
        "effect": "pure",
        "function": "run",
        "source": _BLOB + "sha256:" + sha256(source).hexdigest(),
        "checker": {
            "effect": "pure",
            "source": _BLOB + "sha256:" + sha256(check).hexdigest(),
            "function": record["module"],
        },
    }
    return {
        "spec": {**deepcopy(record["spec"]), "effect": "pure", "execution": execution},
        "source": source,
        "checker": check,
    }


def builtins():
    """The same compact declarations and bytes accepted by draft-component and blob."""
    return [_foundation(record) for record in _CATALOG]


def _draft(dataset, spec):
    return ws.jsonld(authoring.draft(dataset, spec=spec)["document"])


def install(dataset, save_blob):
    """Register foundations only in the requesting project, never in the library."""
    receipts = []
    for item in builtins():
        spec = item["spec"]
        if _BLOB + save_blob(item["source"]) != spec["execution"]["source"]:
            raise ValueError("Foundation source digest mismatch")
        if _BLOB + save_blob(item["checker"]) != spec["execution"]["checker"]["source"]:
            raise ValueError("Foundation checker digest mismatch")
        receipts.append(ws.publish(dataset, _draft(dataset, spec), "knowledge"))
    return receipts


def descriptor(verifier):
    """Pin the exact shipped component version and its ordinary Bound source."""
    identifier = verifier.value if isinstance(verifier, NamedNode) else verifier
    for record in _CATALOG:
        if record["spec"]["component"] == identifier:
            spec = _foundation(record)["spec"]
            return {
                "verifier": identifier,
                "version": spec["version"],
                "digest": spec["execution"]["source"].removeprefix(_BLOB),
                "graph": f"{identifier}:{spec['version']}",
            }
    raise ValueError(f"Unknown foundation {identifier}")


def domains():
    return {
        NamedNode(item["qualification"]["domain"]): item["module"]
        for item in _CATALOG
        if "domain" in item["qualification"]
    }


def domain(kind):
    """Only a shipped scope proof may generalize from a witness to a larger domain."""
    module = domains().get(kind)
    return import_module("." + module, __package__) if module else None


class MethodError(ValueError):
    def __init__(self, detail, *, stage="verifier", code="unverified_verifier"):
        super().__init__(detail)
        self.stage = stage
        self.code = code


@dataclass(frozen=True)
class Method:
    call: selected_call.SelectedCall
    source: NamedNode
    assertion: dict
    arguments: dict
    policy: dict
    adapter: object | None

    def pins(self):
        return {
            "verifier": self.call.component,
            "verifierVersion": Literal(self.call.version),
            "verifierDigest": Literal(self.source.value.removeprefix(_BLOB)),
            "adopt": self.call.graph,
        }

    def bindings(self, case):
        """Resolve assertion arguments to the exact positions of the assessed invocation."""
        owner = case.graphs[case.component_graph]
        method = case.graphs[self.call.graph]
        keys = {
            port: direction + "/" + name
            for direction in ("input", "output")
            for name, port in case.declaration.indexed(
                case.component, direction + "Port", "portName"
            ).items()
        }
        result, subjects = {}, {}
        for target in method.iris(self.call.component, n("inputPort")):
            expected, port = knowledge.read_port(method, target)
            source = self.arguments[port.name]
            offered, actual = knowledge.read_port(owner, source)
            if (
                case.types.path(offered, expected) is None
                or port.rules
                or knowledge.match_port(actual, port, subjects)
            ):
                raise MethodError(f"Incompatible verification input {port.name}")
            result[port.name] = keys[source]
        if result.keys() != self.arguments.keys() or not any(
            k.startswith("output/") for k in result.values()
        ):
            raise MethodError("The verification must bind all inputs and test an actual output")
        return result

    def plan(self, inputs):
        """Ask the ordinary decision engine about the values bound by the case."""
        item = self.assertion
        question = {
            "scope": item["scope"],
            "relation": item["relation"],
            "arguments": {name: inputs[inquiry.argument_port(key)] for name, key in item["arguments"].items()},
        }
        step = {
            "component": self.call.component.value,
            "graph": self.call.graph.value,
            "position": 1,
            "input_keys": inputs,
            "output_keys": {item["output"]: "method/report"},
        }
        return inquiry.compile_plan(
            SimpleNamespace(questions=[question], activities=[]), [step], [[item]], [[]], []
        )


def select(declaration, case, facts, graphs, *, kind, predicates, axis, kinds):
    """Use the same case-local pin and application requirements for assessment and reuse."""
    method = declaration.one(case, "verifier", True)
    revision = declaration.one(case, "adopt", True)
    version = declaration.one(case, "verifierVersion", True)
    digest = declaration.one(case, "verifierDigest", True)
    certificate = facts.one(case, "certificate", True)
    spec_type = facts.one(certificate, RDF_TYPE) if certificate else None
    required = set()
    foundation = None
    for item in _CATALOG:
        spec, rule = item["spec"], item["qualification"]
        component = NamedNode(spec["component"])
        if component == method:
            foundation = item
        if (
            rule.get("domain") == kind.value
            or rule.get("requireForAxis")
            and axis == rule["axis"]
            or rule.get("requireForPredicate")
            and NamedNode(spec["assertions"][0]["relation"]) in predicates
        ):
            if "certificate" in rule and not certificate:
                raise MethodError(
                    "Missing certificate", stage="certificate", code="missing_certificate"
                )
            required.add(component)
    if not any(
        (method, revision, version, digest, spec_type, required, declaration.values(case, "decide"))
    ):
        return None
    if not isinstance(method, NamedNode) or revision not in declaration.values(case, "usesGraph"):
        raise MethodError("A verifier must be adopted and pinned by the case")
    if (
        not isinstance(revision, NamedNode)
        or revision not in graphs
        or Quad(revision, ws.KIND, Literal("knowledge"), ws.REGISTRY) not in facts.db
    ):
        raise MethodError("The adopted verifier is not a registered knowledge revision")
    if required - {method}:
        raise MethodError("The method cannot establish the requested scope or axis")
    graph = graphs[revision]
    call = selected_call.resolve(
        graphs,
        {"component": method.value, "graph": revision.value},
        knowledge.Types(graphs.values()),
    )
    (source,) = graph.iris(call.entry, n("source"))
    if not call.checks:
        raise MethodError("The chosen assertion component requires an output checker")
    if (
        not call.version
        or version != Literal(call.version)
        or not isinstance(digest, Literal)
        or digest != Literal(digest.value)
        or source.value != _BLOB + digest.value
        or call.effects - {Literal("pure")}
    ):
        raise MethodError("Wrong verifier version, source digest or effect")
    actual = ws.fingerprint(facts.db.quads_for_pattern(None, None, None, revision))
    if Quad(revision, ws.DIGEST, Literal(actual), ws.REGISTRY) not in facts.db:
        raise MethodError("The adopted revision has changed")
    assertions = inquiry.assertions(graph, method)
    questions = inquiry.answers(knowledge.Facts(facts.db, next(iter(declaration.graphs))), case)
    if foundation:
        rule = foundation["qualification"]
        if (
            questions
            or rule["axis"] != axis
            or ("evidenceKind" in rule and kinds != {rule["evidenceKind"]})
            or rule.get("certificate") != (spec_type.value if spec_type else None)
        ):
            raise MethodError("Inapplicable verifier", code="inapplicable_verifier")
        if actual != ws.fingerprint(_draft(facts.db, _foundation(foundation)["spec"])):
            raise MethodError("The selected foundation is not the distributed revision")
        (assertion,) = assertions
        adapter = import_module("." + foundation["module"], __package__)
        return Method(call, source, assertion, {}, rule, adapter)
    if certificate or len(questions) != 1:
        raise MethodError("An engineering verification requires one exact, fixed-scope question")
    (question,) = questions
    if predicates != {NamedNode(question["relation"])} or question.get("expect", "pass") != "pass":
        raise MethodError("Claim and engineering verification predicates differ")
    (assertion,) = [a for a in assertions if inquiry.matches(question, a)]
    arguments = {
        inquiry.argument_port(local): NamedNode(question["arguments"][arg])
        for arg, local in assertion["arguments"].items()
    }
    if len(arguments) != len(assertion["arguments"]):
        raise MethodError("Ambiguous verification argument binding")
    return Method(call, source, assertion, arguments, {}, None)
