"""Prepare a goal without inferring facts about a supply from a consumer's needs."""

from pyoxigraph import Literal, NamedNode

from . import context
from .graph_workspace import is_available, jsonld
from .knowledge import Facts, n, read_port
from .rdf import NOEMA


def _ref(value):
    return {"@id": NamedNode(value).value}


def check_objectives(selection, minimize, maximize):
    if selection and (selection != "pareto" or not (minimize or maximize)):
        raise ValueError("Automatic selection requires pareto and explicit metrics")
    if set(minimize) & set(maximize):
        raise ValueError("A metric cannot be both minimized and maximized")


_REFERENCES = set(
    """hasUnit quantityKind subjectInstance subjectResource subjectType subjectVariable
    frame resourceState requiredComponent requiredGraph differentFromPort sameSourceAs derivedFromActivity""".split()
)


def _traits(item):
    result = {}
    for key, value in item.items():
        if key in {"concept", "name", "value", "execution", "key", "parameter", "source"}:
            continue
        if key == "fields":
            result["field"] = [_traits(field) for field in value]
        else:
            result[key] = _ref(value) if key in _REFERENCES else value
    return result


def _description(facts, node):
    result = _ref(node.value) if isinstance(node, NamedNode) else {}
    for prop, terms in facts.rows.get(node, {}).items():
        if not prop.value.startswith(NOEMA):
            continue
        key = prop.value[len(NOEMA) :]
        if key == "field":
            result[key] = sorted(
                (_description(facts, v) for v in terms), key=lambda v: v["pointer"]
            )
            continue
        (term,) = terms
        if isinstance(term, NamedNode):
            result[key] = _ref(term.value)
        elif term == Literal(term.value):
            result[key] = term.value
        else:
            result[key] = {"@type": term.datatype.value, "@value": term.value}
    return result


def _source(dataset, item, field, sources):
    graph, key = item["graph"], NamedNode(item["port"])
    if not any(is_available(dataset, graph, k) for k in ("model", "knowledge")):
        raise ValueError(f"Unavailable source graph: {graph}")
    facts = Facts(dataset, graph)
    sources.add(graph)
    concept, port = read_port(facts, key)
    name = item.get("name", concept.value)
    if field == "available":
        if any(dataset.quads_for_pattern(None, n("inputPort"), key, facts.graph)):
            raise ValueError("A consumer input contract does not establish a supply")
        if not is_available(dataset, graph, "model") and not any(
            dataset.quads_for_pattern(None, n("outputPort"), key, facts.graph)
        ):
            raise ValueError("Supply a model port or a declared output port")
    if name == port.rules.get("dataKey", concept).value:
        return name, concept.value, _ref(key.value)
    copied = _description(facts, key)
    for prop in ("fromExecution", "fromKey", "projectFrom", "pointer"):
        copied.pop(prop, None)
    copied.update({"@id": name, "@type": "Port", "portName": name, "dataKey": _ref(name)})
    return name, concept.value, copied


def _inherited(dataset, parent, field):
    ports = {}
    for key, (concept, port) in context.positions(dataset, parent, field).items():
        description = None
        if port is not None:
            if port.graph == parent.graph:
                description = {"@type": "Port", **_description(parent, port.node)}
            else:
                description = _ref(port.node.value)
        ports[key] = concept.value, description
    return ports


def _port(item, old):
    concept = item["concept"]
    name = item.get("name", concept)
    port = {"@type": "Port", "concept": _ref(concept), "portName": name}
    if old and old[0] == concept and old[1]:
        if "concept" not in old[1]:
            raise ValueError(f"Remove the pinned port {name} before replacing its contract")
        port.update(old[1])
    if "name" in item:
        port.update({"@id": name, "dataKey": _ref(name)})
    traits = _traits(item)
    if "field" in traits and "field" in port:
        by_path = {f["pointer"]: f for f in port["field"]}
        for field in traits.pop("field"):
            by_path.setdefault(field["pointer"], {}).update(field)
        port["field"] = list(by_path.values())
    port.update(traits)
    if "execution" in item:
        if {"value", "parameter", "source"}.intersection(item) or "key" not in item:
            raise ValueError("History requires execution and key, not an override")
        port.update(fromExecution=_ref(item["execution"]), fromKey=_ref(item["key"]))
    elif "value" in item:
        port.pop("fromExecution", None)
        port.pop("fromKey", None)
        kinds = {
            dict: "object",
            list: "array",
            int: "integer",
            float: "number",
            str: "string",
            bool: "boolean",
        }
        if type(item["value"]) not in kinds:
            raise ValueError("Supply a concrete JSON value, not null")
        port.setdefault("encoding", "json")
        port.setdefault("valueType", kinds[type(item["value"])])
    return port


def _controls(graph):
    root = context.root(graph)
    for key in (
        "acceptance",
        "adopt",
        "minimize",
        "maximize",
        "selection",
        "simulation",
        "scope",
        "componentType",
        "requiresCheck",
        "requiresEvidence",
        "usesGraph",
    ):
        yield key, [t.value for t in graph.values(root, n(key))]
    for key in ("assumptions", "decide", "activities"):
        yield key, context.read_json(graph, key, [])
    yield (
        "hardConstraint",
        [_description(graph, c) for c in graph.values(root, n("hardConstraint"))],
    )


def _change_report(dataset, prior, current):
    changes = {}
    positions = {}
    for field in ("available", "requires"):
        before = context.bindings(dataset, prior, field)
        now = context.bindings(dataset, current, field)
        added = now.keys() - before.keys()
        removed = before.keys() - now.keys()
        modified = {
            k
            for k in now.keys() & before.keys()
            if context.digest(before[k]) != context.digest(now[k])
        }
        positions[field] = sorted(added | removed | modified)
        if positions[field]:
            changes[field] = {
                "added": sorted(added),
                "removed": sorted(removed),
                "modified": sorted(modified),
            }
    previous = dict(_controls(prior))
    for field, items in _controls(current):
        before = {context.digest(v): v for v in previous[field]}
        now = {context.digest(v): v for v in items}
        if now.keys() != before.keys():
            changes[field] = {
                "added": sorted((now[k] for k in now.keys() - before.keys()), key=str),
                "removed": sorted((before[k] for k in before.keys() - now.keys()), key=str),
            }
    candidates = []
    for q in dataset.quads_for_pattern(None, n("goalGraph"), prior.graph, None):
        plan = q.graph_name
        if q.subject != plan or not any(
            dataset.quads_for_pattern(plan, n("selectedRoute"), None, plan)
        ):
            continue
        for execution in dataset.quads_for_pattern(None, n("executesPlan"), plan, None):
            run = execution.graph_name
            if run != execution.subject or not any(
                dataset.quads_for_pattern(run, n("status"), Literal("completed"), run)
            ):
                continue
            for item in dataset.quads_for_pattern(plan, n("resultBinding"), None, plan):

                def get(prop):
                    return next(
                        dataset.quads_for_pattern(item.object, n(prop), None, plan)
                    ).object.value

                candidates.append(
                    {"execution": run.value, "key": get("dataKey"), "concept": get("actualConcept")}
                )
    return {
        "previous_goal": prior.graph.value,
        "changes": changes,
        "changed_inputs": positions["available"],
        "changed_requirements": positions["requires"],
        "previous_deliveries_to_check": sorted(
            candidates, key=lambda d: (d["execution"], d["key"])
        ),
        "selection_requires_recheck": True,
    }


def draft(
    dataset,
    *,
    goal,
    requires=(),
    available=(),
    selection=None,
    minimize=None,
    maximize=None,
    revises=None,
    simulation=None,
    acceptance=None,
    inherit=False,
    remove=(),
    adopt=None,
    adoption_basis=None,
    assumptions=None,
    decide=None,
    activities=None,
    study_context=None,
):
    node = {**_ref(goal), "@type": "Goal"}
    if inherit and not revises or remove and not inherit:
        raise ValueError("A branch requires revises and inherit=true")
    if revises:
        if revises == goal or not is_available(dataset, revises, "goal"):
            raise ValueError("Expected an earlier available goal graph")
        node["revises"] = _ref(revises)
    prior = Facts(dataset, revises) if revises else None
    parent = prior if inherit else None
    if parent:
        root = context.root(parent)
        node["inherit"] = True
        for prop in ("scope", "componentType", "requiresCheck", "requiresEvidence"):
            if pins := parent.iris(root, n(prop)):
                node[prop] = [_ref(pin.value) for pin in pins]
        if constraints := parent.values(root, n("hardConstraint")):
            node["hardConstraint"] = [_description(parent, c) for c in constraints]
        if simulation is None:
            simulation = Literal(True) in parent.values(root, n("simulation"))
        if selection is None and (policy := parent.values(root, n("selection"))):
            selection = next(iter(policy)).value

    def inherited(field, values):
        if values is None and parent:
            return [t.value for t in parent.iris(root, n(field))]
        return values or ()

    if simulation:
        node["simulation"] = True
    minimize = inherited("minimize", minimize)
    maximize = inherited("maximize", maximize)
    check_objectives(selection, minimize, maximize)
    for field, items in (
        ("minimize", minimize),
        ("maximize", maximize),
        ("acceptance", inherited("acceptance", acceptance)),
        ("adopt", inherited("adopt", adopt)),
    ):
        if items:
            node[field] = [_ref(item) for item in items]
    basis = context.read_json(parent, "adoptionBasis", {}) if parent else {}
    adopted = {item["@id"] for item in node.get("adopt", [])}
    for method, reason in (adoption_basis or {}).items():
        detail = {"source": goal, "reason": reason} if isinstance(reason, str) else reason
        if method not in adopted or not all(v.strip() for v in detail.values()):
            raise ValueError("A justification needs an adopted revision and nonempty basis")
        basis[method] = detail
    basis = {key: value for key, value in basis.items() if key in adopted}
    if basis:
        node["adoptionBasis"] = context.literal(basis)
    sources = set(inherited("usesGraph", None))
    supplied = context.read_json(parent, "inputValues", {}) if parent else {}
    missing = set()
    unknown = set(remove)
    if parent:
        previous = context.read_json(parent, "assumptions", [])
        unknown.difference_update(item["name"] for item in previous)
        if assumptions is None or assumptions:
            replaced = set(remove) | {i["name"] for i in assumptions or ()}
            assumptions = [i for i in previous if i["name"] not in replaced] + list(
                assumptions or ()
            )
    for field, port_key, items in (
        ("requires", "requiredPort", requires),
        ("available", "availablePort", available),
    ):
        ports = _inherited(dataset, parent, field) if parent else {}
        for key in remove:
            if key in ports:
                unknown.discard(key)
                del ports[key]
                if field == "available":
                    supplied.pop(key, None)
        seen = set()
        for item in items:
            if isinstance(item, str):
                concept = name = item
                port = ports.get(name, (None, None))[1]
            elif "port" in item:
                name, concept, port = _source(dataset, item, field, sources)
                if field == "available":
                    supplied.pop(name, None)
            else:
                concept = item["concept"]
                name = item.get("name", concept)
                port = _port(item, ports.get(name))
                if "execution" in item:
                    supplied.pop(name, None)
                elif field == "available":
                    old = supplied.get(name, {})
                    same = context.digest(old.get("value")) == context.digest(item["value"])
                    supplied[name] = {
                        "value": item["value"],
                        "source": item.get("source", old["source"] if same else goal),
                        "parameter": item.get("parameter", old.get("parameter", False)),
                    }
            if name in seen:
                raise ValueError(f"Ambiguous {field} position: {name}")
            seen.add(name)
            ports[name] = (concept, port)
        for name, (concept, port) in ports.items():
            if _ref(concept) not in node.setdefault(field, []):
                node[field].append(_ref(concept))
            if port:
                node.setdefault(port_key, []).append(port)
            if (
                field == "available"
                and name not in supplied
                and "fromExecution" not in (port or {})
            ):
                missing.add(name)
    if unknown:
        raise ValueError(f"Unknown positions to remove: {sorted(unknown)}")
    if sources:
        node["usesGraph"] = [_ref(g) for g in sorted(sources)]
    if selection:
        node["selection"] = selection
    if supplied:
        node["inputValues"] = context.literal(supplied)
    if parent:
        if decide is None:
            decide = context.read_json(parent, "decide", [])
        if activities is None:
            activities = context.read_json(parent, "activities", [])
    if assumptions:
        node["assumptions"] = context.literal(assumptions)
    if decide or activities:
        from .inquiry import encode

        encode(node, decide or (), activities or ())
    if study_context:
        node["study"] = context.literal(study_context)
    from .extraction import expand

    expand(dataset, node)
    if not (node.get("requires") or decide or activities):
        raise ValueError("A goal requires an output, decision or activity")
    document = {"@context": {"@vocab": NOEMA}, "@id": goal, "@graph": [node]}
    graph = Facts.from_quads(NamedNode(goal), jsonld(document))
    result = {"conflicts": context.conflicts(dataset, graph)}
    if prior:
        result["revision"] = _change_report(dataset, prior, graph)
    else:
        context.bindings(dataset, graph)
        context.bindings(dataset, graph, "requires")
    return {
        **result,
        "document": document,
        "inputs": {key: item["value"] for key, item in supplied.items()},
        "missing_values": sorted(missing),
    }
