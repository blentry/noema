"""Read facts from the exact goal pinned by a plan, independently of its journal."""

from hashlib import sha256
import json

from pyoxigraph import Literal, NamedNode

from .knowledge import Facts, n, position, read_port
from .material_values import point_port
from .rdf import RDF, RDF_TYPE


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(_json(value).encode()).hexdigest()


def literal(value):
    return {"@type": RDF + "JSON", "@value": _json(value)}


def root(graph):
    (goal,) = [s for s in graph.rows if n("Goal") in graph.values(s, RDF_TYPE)]
    return goal


def read_json(graph, field, default):
    terms = graph.values(root(graph), n(field))
    if not terms:
        return default
    (term,) = terms
    if not isinstance(term, Literal) or term.datatype.value != RDF + "JSON":
        raise ValueError(f"Expected RDF JSON for {field}")
    return json.loads(term.value)


def positions(store, graph, direction):
    """Resolve local and pinned contracts by data key, not by concept or blank node ID."""
    goal = root(graph)
    field = "availablePort" if direction == "available" else "requiredPort"
    concepts = set(graph.iris(goal, n(direction)))
    sources = [graph, *(Facts(store, g) for g in graph.iris(goal, n("usesGraph")))]
    result = {}
    for node in graph.values(goal, n(field)):
        (owner,) = [s for s in sources if s.values(node, n("concept"))]
        concept, port = read_port(owner, node)
        key = position(port, concept).value
        if key in result or concept not in concepts:
            raise ValueError(f"Ambiguous or unbound {direction} position: {key}")
        result[key] = (concept, port)
    for concept in concepts - {c for c, _ in result.values()}:
        if concept.value in result:
            raise ValueError(f"Ambiguous {direction} position: {concept}")
        result[concept.value] = (concept, None)
    return dict(sorted(result.items()))


def semantic_contract(concept, port):
    contract = {"concept": concept}
    if port:
        contract["facets"] = {
            path: {k: str(v) for k, v in traits.items()} for path, traits in port.facets.items()
        }
    return digest(contract)


def _contract(graph, concept, port):
    contract = {"semantics": semantic_contract(concept.value, port)}
    if port:
        contract["rules"] = {k: str(v) for k, v in port.rules.items() if k != "dataKey"}
        if port.graph != graph.graph:
            contract.update(graph=port.graph.value, port=port.node.value)
    return digest(contract)


def _check(key, port, value):
    try:
        _json(value)
        point_port(port, port, value)
    except ValueError as error:
        raise ValueError(f"Invalid input {key}: {error}") from error


def bindings(store, graph, direction="available"):
    declared = positions(store, graph, direction)
    supplied = read_json(graph, "inputValues", {}) if direction == "available" else {}
    if not isinstance(supplied, dict) or not supplied.keys() <= declared.keys():
        raise ValueError("Goal inputValues must refer to declared available positions")
    for key, item in supplied.items():
        _, port = declared[key]
        if (
            not port
            or "fromExecution" in port.rules
            or not isinstance(item, dict)
            or item.keys() != {"value", "source", "parameter"}
            or item.get("value") is None
            or type(item.get("parameter")) is not bool
            or not isinstance(item.get("source"), str)
            or not item["source"].strip()
        ):
            raise ValueError(f"Invalid goal fact at {key}")
        _check(key, port, item["value"])
    return {
        key: {
            "concept": concept.value,
            "contract": _contract(graph, concept, port),
            **supplied.get(key, {}),
        }
        for key, (concept, port) in declared.items()
    }


def facts(store, goal_graph):
    return bindings(store, Facts(store, goal_graph))


def values(store, goal_graph):
    return {k: f["value"] for k, f in facts(store, goal_graph).items() if "value" in f}


def parameters(store, goal_graph):
    return {k for k, f in facts(store, goal_graph).items() if f.get("parameter")}


def fingerprints(store, goal_graph):
    return {k: digest(f) for k, f in facts(store, goal_graph).items()}


def conflicts(store, goal_graph):
    """Report incompatible assertions at one named position, without picking a winner."""
    graph = goal_graph if isinstance(goal_graph, Facts) else Facts(store, goal_graph)
    groups = {}
    for key, fact in read_json(graph, "inputValues", {}).items():
        if not fact["parameter"]:
            groups[key] = [{"name": key, "source": fact["source"], "value": fact["value"]}]
    assumptions = read_json(graph, "assumptions", [])
    if not isinstance(assumptions, list):
        raise ValueError("Expected a list of assumptions")
    for item in assumptions:
        if (
            not isinstance(item, dict)
            or item.keys() != {"name", "source", "value"}
            or not isinstance(item["source"], str)
        ):
            raise ValueError("Expected a named assumption with a value and a source")
        key = NamedNode(item["name"]).value
        if item["value"] is None or not item["source"].strip():
            raise ValueError(f"Expected an attributed assumption at {key}")
        groups.setdefault(key, []).append(item)
    return [
        {"name": key, "assertions": items}
        for key, items in sorted(groups.items())
        if len({digest(i["value"]) for i in items}) > 1
    ]


def _goal(store, plan, *, with_values=False):
    if isinstance(plan, str):
        plan = NamedNode(plan)
    targets = [q.object for q in store.quads_for_pattern(plan, n("goalGraph"), None, plan)]
    if targets:
        (graph,) = targets
        if with_values and not any(store.quads_for_pattern(None, n("inputValues"), None, graph)):
            return None
        return Facts(store, graph)


def for_plan(store, plan):
    graph = _goal(store, plan)
    return bindings(store, graph) if graph else {}


def inputs(store, plan, supplied):
    """Supply defaults first; only declared parameters may take another validated value."""
    result = dict(supplied or {})
    graph = _goal(store, plan, with_values=True)
    if not graph:
        return result
    declared = positions(store, graph, "available")
    for key, fact in bindings(store, graph).items():
        if "value" not in fact:
            continue
        value = result.setdefault(key, fact["value"])
        if fact["parameter"]:
            _check(key, declared[key][1], value)
        elif _json(value) != _json(fact["value"]):
            raise ValueError(f"Cannot override fixed fact {key}; revise the goal")
    return result
