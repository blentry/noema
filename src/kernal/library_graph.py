"""Explain candidate reuse in the published knowledge and ontology graphs."""

from collections import defaultdict
from itertools import chain
from pyoxigraph import NamedNode

from .graph_workspace import COMPONENT, TYPE, NAMESPACE, available_graphs, semantic_graphs
from .knowledge import Facts, Types, component_match, match_port, n, read_port
from .validation import component_classes

LABEL = NamedNode("http://www.w3.org/2000/01/rdf-schema#label")
SKOS = "http://www.w3.org/2004/02/skos/core#"
PROVIDES = NamedNode(NAMESPACE + "provides")
REQUIRES = NamedNode(NAMESPACE + "requires")


def _component_ports(facts, root, direction):
    ports = []
    for node in sorted(facts.values(root, n(direction + "Port")), key=str):
        concept, port = read_port(facts, node)
        ports.append((concept, port))
    return ports


def _concept_relation(types, candidate, proposal, *, direction="output"):
    if direction == "input":
        relation = component_match(types, proposal, candidate)
    else:
        relation = component_match(types, candidate, proposal)
    return {
        "candidate": candidate.value,
        "proposal": proposal.value,
        "status": relation["status"],
        **({"witness": relation["witness"]} if relation["witness"] else {}),
    }


def _port_relation(types, candidate, proposal, direction):
    concept = _concept_relation(
        types, candidate[0], proposal[0], direction=direction
    )
    if direction == "input":
        facets = match_port(proposal[1], candidate[1], {})
    else:
        facets = match_port(candidate[1], proposal[1], {})
    facet_result = {"status": "coverage" if facets is None else "difference"}
    if facets is not None:
        facet_result["reason"] = facets
    status = (
        "difference"
        if facet_result["status"] == "difference"
        else concept["status"]
    )
    return {
        "direction": direction,
        "candidate": candidate[1].witness(),
        "proposal": proposal[1].witness(),
        "concept": concept,
        "facets": facet_result,
        "status": status,
    }


def _match_ports(types, candidate_ports, proposal_ports, direction):
    available = list(candidate_ports)
    matches = []
    for proposal in proposal_ports:
        same_name = [item for item in available if item[1].name == proposal[1].name]
        if same_name:
            candidate = same_name[0]
        else:
            ranked = []
            for item in available:
                if direction == "input":
                    relation = component_match(types, proposal[0], item[0])
                else:
                    relation = component_match(types, item[0], proposal[0])
                ranked.append(
                    (
                        {"coverage": 0, "difference": 1, "unknown": 2}[relation["status"]],
                        item[1].name,
                        item,
                    )
                )
            candidate = min(ranked, default=(2, "", None))[2]
        if candidate is None:
            matches.append(
                {
                    "direction": direction,
                    "candidate": None,
                    "proposal": proposal[1].witness(),
                    "concept": {
                        "candidate": None,
                        "proposal": proposal[0].value,
                        "status": "unknown",
                    },
                    "facets": {"status": "unknown"},
                    "status": "unknown",
                }
            )
            continue
        available.remove(candidate)
        matches.append(_port_relation(types, candidate, proposal, direction))
    for candidate in available:
        matches.append(
            {
                "direction": direction,
                "candidate": candidate[1].witness(),
                "proposal": None,
                "concept": {"candidate": candidate[0].value, "proposal": None, "status": "difference"},
                "facets": {"status": "difference", "reason": "extra candidate port"},
                "status": "difference",
            }
        )
    return matches


def _concept_relations(types, candidate, proposal, direction):
    available = set(candidate)
    results = []
    for requested in sorted(proposal, key=str):
        ranked = []
        for offered in available:
            relation = component_match(types, offered, requested)
            ranked.append(
                (
                    {"coverage": 0, "difference": 1, "unknown": 2}[relation["status"]],
                    offered.value,
                    offered,
                )
            )
        offered = min(ranked, default=(2, "", None))[2]
        if offered is None:
            results.append(
                {
                    "direction": direction,
                    "candidate": None,
                    "proposal": requested.value,
                    "status": "unknown",
                }
            )
            continue
        available.remove(offered)
        relation = _concept_relation(types, offered, requested, direction=direction)
        results.append({"direction": direction, **relation})
    results.extend(
        {
            "direction": direction,
            "candidate": extra.value,
            "proposal": None,
            "status": "difference",
            "reason": "extra candidate concept",
        }
        for extra in sorted(available, key=str)
    )
    return results


def _scope_relations(types, candidate, proposal):
    available = set(candidate)
    results = []
    for requested in sorted(proposal, key=str):
        ranked = []
        for offered in available:
            relation = component_match(types, requested, offered)
            ranked.append(
                (
                    {"coverage": 0, "difference": 1, "unknown": 2}[relation["status"]],
                    offered.value,
                    offered,
                    relation,
                )
            )
        offered = min(ranked, default=(2, "", None, None))[2]
        relation = min(ranked, default=(2, "", None, {"status": "unknown"}))[3]
        if offered is None:
            results.append(
                {"candidate": None, "proposal": requested.value, "status": "unknown"}
            )
        else:
            available.remove(offered)
            results.append(
                {
                    "candidate": offered.value,
                    "proposal": requested.value,
                    "status": relation["status"],
                    **({"witness": relation["witness"]} if relation["witness"] else {}),
                }
            )
    results.extend(
        {
            "candidate": extra.value,
            "proposal": None,
            "status": "difference",
            "reason": "extra candidate scope",
        }
        for extra in sorted(available, key=str)
    )
    return results


def _contract_relation(types, candidate_facts, candidate_root, proposal_facts, proposal_root):
    inputs = _concept_relations(
        types,
        candidate_facts.iris(candidate_root, REQUIRES),
        proposal_facts.iris(proposal_root, REQUIRES),
        "input",
    )
    outputs = _concept_relations(
        types,
        candidate_facts.iris(candidate_root, PROVIDES),
        proposal_facts.iris(proposal_root, PROVIDES),
        "output",
    )
    input_ports = _match_ports(
        types,
        _component_ports(candidate_facts, candidate_root, "input"),
        _component_ports(proposal_facts, proposal_root, "input"),
        "input",
    )
    output_ports = _match_ports(
        types,
        _component_ports(candidate_facts, candidate_root, "output"),
        _component_ports(proposal_facts, proposal_root, "output"),
        "output",
    )
    scopes = _scope_relations(
        types,
        candidate_facts.iris(candidate_root, n("scope")),
        proposal_facts.iris(proposal_root, n("scope")),
    )
    details = {
        "inputs": [*inputs, *input_ports],
        "outputs": [*outputs, *output_ports],
        "scope": scopes,
    }
    statuses = [item["status"] for values in details.values() for item in values]
    if not statuses or all(status == "coverage" for status in statuses):
        status = "coverage"
    elif "unknown" in statuses:
        status = "unknown"
    else:
        status = "difference"
    return {"status": status, **details}


def discover(
    dataset, *, output=None, query=None, proposal=(), include_broader=False, ontology_graphs=None
):
    target = NamedNode(output) if output else None
    text = (query or "").strip().casefold()
    knowledge_graphs = set(map(NamedNode, available_graphs(dataset, "knowledge")))
    if ontology_graphs is None:
        graphs = semantic_graphs(dataset)
    else:
        from .ontology import scope

        graphs = set(map(NamedNode, scope(dataset, knowledge_graphs, ontology_graphs)))
    classes = component_classes(dataset, graphs, COMPONENT)
    graph_facts = [Facts(dataset, graph) for graph in sorted(graphs, key=str)]
    graph_facts.extend(
        Facts.from_quads(graph, [q for q in proposal if q.graph_name == graph])
        for graph in sorted({q.graph_name for q in proposal}, key=str)
    )
    types = Types(graph_facts)
    labels = defaultdict(set)
    for p in (LABEL, NamedNode(SKOS + "prefLabel"), NamedNode(SKOS + "altLabel")):
        for q in chain(dataset.quads_for_pattern(None, p, None, None), proposal):
            if q.predicate == p and (q.graph_name in graphs or q in proposal):
                labels[q.subject].add(q.object.value)
    revisions = set(map(NamedNode, available_graphs(dataset, "knowledge")))
    bindings = defaultdict(list)
    for link in dataset.quads_for_pattern(None, NamedNode(NAMESPACE + "implements"), None, None):
        if link.graph_name not in revisions:
            continue
        props = defaultdict(list)
        for q in dataset.quads_for_pattern(link.subject, None, None, link.graph_name):
            props[q.predicate].append(q.object)
        for contract_graph in props[NamedNode(NAMESPACE + "componentGraph")]:
            bindings[link.object, contract_graph].append(
                {
                    "implementation": link.subject.value,
                    "graph": link.graph_name.value,
                    "labels": sorted(labels[link.subject]),
                    **{
                        key: sorted(term.value for term in props[NamedNode(NAMESPACE + key)])
                        for key in ("version", "scope", "entry")
                    },
                }
            )
    candidates = []
    for graph in revisions:
        members = {
            q.subject
            for q in dataset.quads_for_pattern(None, TYPE, None, graph)
            if q.object in classes
        }
        for component in members:
            props = defaultdict(list)
            for q in dataset.quads_for_pattern(component, None, None, graph):
                props[q.predicate].append(q.object)
            offered = props[PROVIDES]
            witnesses = []
            if target:
                for concept in offered:
                    relation = component_match(types, concept, target)
                    proof = relation["witness"]
                    if relation["status"] == "coverage":
                        witnesses.append(
                            {"provided": concept.value, "requested": target.value, **proof}
                        )
                    elif include_broader and relation["status"] == "difference":
                        if proof is not None:
                            witnesses.append(
                                {
                                    "provided": concept.value,
                                    "requested": target.value,
                                    "relation": "broader_output",
                                    **proof,
                                }
                            )
                if not witnesses:
                    continue
            implementations = sorted(
                bindings[component, graph], key=lambda row: (row["implementation"], row["graph"])
            )
            terms = {component.value, *labels[component]}
            for binding in implementations:
                terms.update(binding["labels"])
                for scope in binding["scope"]:
                    terms.update(labels[NamedNode(scope)])
                    terms.add(scope)
            for concept in [*offered, *props[REQUIRES]]:
                terms.update(labels[concept])
                terms.add(concept.value)
            hits = sorted(t for t in terms if text and text in t.casefold())
            if text and not hits:
                continue
            candidates.append(
                {
                    "component": component.value,
                    "implementations": implementations,
                    "graph": graph.value,
                    "labels": sorted(labels[component]),
                    "matched_labels": hits,
                    "witnesses": witnesses,
                    **{
                        field: sorted(t.value for t in props[NamedNode(NAMESPACE + field)])
                        for field in (
                            "requires",
                            "provides",
                            "scope",
                            "contract",
                            "evidence",
                            "version",
                        )
                    },
                }
            )
    return {"candidates": sorted(candidates, key=lambda row: (row["component"], row["graph"]))}


def related(dataset, quads, *, ontology_graphs=None):
    """Compare the proposal before it is visible. Labels only suggest candidates."""
    results = {}
    label_predicates = {LABEL, NamedNode(SKOS + "altLabel"), NamedNode(SKOS + "prefLabel")}
    graphs = semantic_graphs(dataset)
    if ontology_graphs is not None:
        from .ontology import scope

        knowledge_graphs = set(map(NamedNode, available_graphs(dataset, "knowledge")))
        graphs = set(map(NamedNode, scope(dataset, knowledge_graphs, ontology_graphs)))
    classes = component_classes(dataset, graphs, COMPONENT, quads)
    members = {q.subject for q in quads if q.predicate == TYPE and q.object in classes}
    proposal_facts = {}
    for graph in sorted({q.graph_name for q in quads}, key=str):
        facts = Facts.from_quads(graph, [q for q in quads if q.graph_name == graph])
        proposal_facts.update({root: facts for root in members if root in facts.rows})
    types = Types(
        [Facts(dataset, graph) for graph in sorted(graphs, key=str) if dataset.contains_named_graph(graph)]
        + list(dict.fromkeys(proposal_facts.values()))
    )
    outputs = [
        (q.subject, q.object)
        for q in quads
        if q.subject in members and q.predicate == PROVIDES and isinstance(q.object, NamedNode)
    ]
    for component, concept in outputs:
        names = {
            q.object.value
            for node in (component, concept)
            for q in quads.quads_for_subject(node)
            if q.predicate in label_predicates
        }
        queries = [{"output": concept.value, "include_broader": True}]
        queries.extend({"query": label} for label in sorted(names) if label.strip())
        for params in queries:
            for card in discover(
                dataset, proposal=quads, ontology_graphs=ontology_graphs, **params
            )["candidates"]:
                if card["component"] == component.value:
                    continue
                key = card["graph"], card["component"]
                previous = results.setdefault(key, card)
                if previous is not card:
                    previous["witnesses"].extend(
                        w for w in card["witnesses"] if w not in previous["witnesses"]
                    )
                    previous["matched_labels"] = sorted(
                        set(previous["matched_labels"] + card["matched_labels"])
                    )
    for (graph, component), card in results.items():
        candidate_facts = Facts(dataset, NamedNode(graph))
        relations = []
        for proposal in sorted(members, key=str):
            facts = proposal_facts[proposal]
            relations.append(
                {
                    "proposal": proposal.value,
                    "proposal_graph": facts.graph.value,
                    **_contract_relation(types, candidate_facts, NamedNode(component), facts, proposal),
                }
            )
        card["contract_relations"] = relations
    return [results[key] for key in sorted(results)]
