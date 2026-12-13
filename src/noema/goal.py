"""Prepare a goal without inferring facts about a supply from a consumer's needs."""

from hashlib import sha256
import json

from pyoxigraph import Literal, NamedNode

from .graph_workspace import available_graphs
from .knowledge import Facts, n, read_port
from .rdf import NOEMA, RDF_TYPE


def _ref(value):
    return {"@id": NamedNode(value).value}


def check_objectives(selection, minimize, maximize):
    if selection and (selection != "pareto" or not (minimize or maximize)):
        raise ValueError("Automatic selection requires pareto and explicit metrics")
    if set(minimize) & set(maximize):
        raise ValueError("A metric cannot be both minimized and maximized")


_REFERENCES = set("""hasUnit quantityKind subjectInstance subjectResource subjectType subjectVariable
    frame resourceState requiredComponent requiredGraph differentFromPort sameSourceAs""".split())


def _traits(item):
    result = {}
    for key, value in item.items():
        if key in {"concept", "name", "value", "execution", "key"}:
            continue
        if key == "fields":
            result["field"] = [_traits(field) for field in value]
        else:
            result[key] = _ref(value) if key in _REFERENCES else value
    return result


def _copy_contract(facts, source, name):
    def values(node):
        for prop, terms in facts.rows[node].items():
            if not prop.value.startswith(NOEMA):
                continue
            key = prop.value[len(NOEMA):]
            if key == "field":
                yield key, [dict(values(v)) for v in sorted(terms, key=str)]
            elif key not in {"dataKey", "fromExecution", "fromKey", "projectFrom", "portName"}:
                if node == source and key == "pointer":
                    continue
                (term,) = terms
                yield key, (_ref(term.value) if isinstance(term, NamedNode) else
                            {"@type": term.datatype.value, "@value": term.value})
    return {"@id": name, "@type": "Port", "portName": name, "dataKey": _ref(name), **dict(values(source))}


def _change_report(dataset, revises, node, fingerprints):
    prior = Facts(dataset, revises)
    (root,) = [s for s in prior.rows if n("Goal") in prior.values(s, RDF_TYPE)]
    changes = {}
    for field in ("requires", "available", "acceptance", "minimize", "maximize"):
        before = {t.value for t in prior.iris(root, n(field))}
        now = {item["@id"] for item in node.get(field, ())}
        if now != before:
            changes[field] = {"added": sorted(now-before), "removed": sorted(before-now)}
    previous = prior.values(root, n("inputDigests"))
    hashes = json.loads(next(iter(previous)).value) if previous else {}
    candidates = []
    for q in dataset.quads_for_pattern(None, n("goalGraph"), prior.graph, None):
        plan = q.graph_name
        if q.subject != plan or not any(dataset.quads_for_pattern(plan, n("selectedRoute"), None, plan)):
            continue
        for execution in dataset.quads_for_pattern(None, n("executesPlan"), plan, None):
            run = execution.graph_name
            if run != execution.subject or not any(dataset.quads_for_pattern(run, n("status"), Literal("completed"), run)):
                continue
            for item in dataset.quads_for_pattern(plan, n("resultBinding"), None, plan):
                def get(prop):
                    return next(dataset.quads_for_pattern(item.object, n(prop), None, plan)).object.value
                candidates.append({"execution": run.value, "key": get("dataKey"), "concept": get("actualConcept")})
    return {"previous_goal": revises, "changes": changes,
            "changed_inputs": sorted(k for k in hashes.keys() | fingerprints.keys() if hashes.get(k) != fingerprints.get(k)),
            "previous_deliveries_to_check": sorted(candidates, key=lambda d: (d["execution"], d["key"])),
            "selection_requires_recheck": True}


def draft(dataset, *, goal, requires, available=(), selection=None, minimize=(), maximize=(),
          revises=None, simulation=False, acceptance=()):
    check_objectives(selection, minimize, maximize)
    node = {**_ref(goal), "@type": "Goal"}
    if simulation:
        node["simulation"] = True
    if acceptance:
        node["acceptance"] = [_ref(c) for c in acceptance]
    if revises:
        if revises == goal or revises not in available_graphs(dataset, "goal"):
            raise ValueError("Expected an earlier available goal graph")
        node["revises"] = _ref(revises)
    for direction, metrics in (("minimize", minimize), ("maximize", maximize)):
        if metrics:
            node[direction] = [_ref(metric) for metric in metrics]
    sources = {}
    values = {}
    missing = []
    kinds = {dict: "object", list: "array", int: "integer", float: "number", str: "string", bool: "boolean"}
    for field, port_key, items in (
        ("requires", "requiredPort", requires), ("available", "availablePort", available)
    ):
        seen = set()
        for item in items:
            port = None
            if isinstance(item, str):
                concept = name = item
            elif "port" in item:
                graph = item["graph"]
                if graph not in sources:
                    if not any(graph in available_graphs(dataset, k) for k in ("model", "knowledge")):
                        raise ValueError(f"Unavailable source graph: {graph}")
                    sources[graph] = Facts(dataset, graph)
                facts = sources[graph]
                key = NamedNode(item["port"])
                concept_node, _ = read_port(facts, key)
                concept = concept_node.value
                name = item.get("name", concept)
                if field == "available":
                    if any(dataset.quads_for_pattern(None, n("inputPort"), key, facts.graph)):
                        raise ValueError("A consumer input contract does not establish a supply")
                    if graph not in available_graphs(dataset, "model") and not any(
                        dataset.quads_for_pattern(None, n("outputPort"), key, facts.graph)
                    ):
                        raise ValueError("Supply a model port or a declared output port")
                    missing.append(name)
                port = _ref(key.value)
                if name != concept:
                    port = _copy_contract(facts, key, name)
            else:
                concept = item["concept"]
                name = item.get("name", concept)
                port = {"@type": "Port", "concept": _ref(concept), "portName": name, **_traits(item)}
                if "name" in item:
                    port.update({"@id": name, "dataKey": _ref(name)})
                if "execution" in item:
                    if "value" in item or "key" not in item:
                        raise ValueError("History requires execution and key, not an override")
                    port.update(fromExecution=_ref(item["execution"]), fromKey=_ref(item["key"]))
                elif field == "available":
                    value = item["value"]
                    if type(value) not in kinds:
                        raise ValueError("Supply a concrete JSON value, not null")
                    json.dumps(value, allow_nan=False)
                    values[name] = value
                    port.setdefault("encoding", "json")
                    port.setdefault("valueType", kinds[type(value)])
            if name in seen:
                raise ValueError(f"Ambiguous {field} position: {name}")
            seen.add(name)
            if _ref(concept) not in node.setdefault(field, []):
                node[field].append(_ref(concept))
            if port:
                node.setdefault(port_key, []).append(port)
    if sources:
        node["usesGraph"] = [_ref(g) for g in sorted(sources)]
    if selection:
        node["selection"] = selection
    fingerprints = {key: sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
                    for key, v in values.items()}
    if fingerprints:
        node["inputDigests"] = json.dumps(fingerprints, sort_keys=True)
    return {
        **({"revision": _change_report(dataset, revises, node, fingerprints)} if revises else {}),
        "document": {"@context": {"@vocab": NOEMA}, "@id": goal, "@graph": [node]},
        "inputs": values,
        "missing_values": sorted(missing),
    }
