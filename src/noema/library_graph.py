"""Explain candidate reuse in the published knowledge and ontology graphs."""

from collections import defaultdict
from dataclasses import replace
from itertools import chain
from pyoxigraph import Literal, NamedNode

from . import catalog, inquiry, usage
from .delivery import offerings
from .graph_workspace import (
    COMPONENT, TYPE, NAMESPACE, available_graphs, is_available, semantic_graphs, sources,
)
from .knowledge import Facts, Types, component_match, match_port, n, read_port
from .validation import component_classes

LABEL = NamedNode("http://www.w3.org/2000/01/rdf-schema#label")
SKOS = "http://www.w3.org/2004/02/skos/core#"
LABELS = (LABEL, NamedNode(SKOS + "prefLabel"), NamedNode(SKOS + "altLabel"))
PROVIDES = NamedNode(NAMESPACE + "provides")
REQUIRES = NamedNode(NAMESPACE + "requires")
INPUT_PORT = n("inputPort")
CONCEPT = n("concept")
PORT_NAME = n("portName")
CLAIM = n("claim")
STATEMENT = n("statement")
RELATION_RANK = {"coverage": 0, "difference": 1, "unknown": 2}


def _component_ports(facts, root, direction):
    ports = []
    for node in facts.values(root, n(direction + "Port")):
        concept, port = read_port(facts, node)
        # The first failed field in a comparison must not depend on RDF iteration order.
        ports.append((concept, replace(port, facets=dict(sorted(port.facets.items())))))

    def sort_key(item):
        concept, port = item
        # Anonymous node IDs are allocated at parse time. Compare their declarations.
        facets = tuple(
            (path, tuple(sorted((key, str(value)) for key, value in fields.items())))
            for path, fields in sorted(port.facets.items())
        )
        identity = port.node.value if isinstance(port.node, NamedNode) else ""
        return port.name, concept.value, identity, facets

    return sorted(ports, key=sort_key)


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
    concept = _concept_relation(types, candidate[0], proposal[0], direction=direction)
    if direction == "input":
        facets = match_port(proposal[1], candidate[1], {})
    else:
        facets = match_port(candidate[1], proposal[1], {})
    facet_result = {"status": "coverage" if facets is None else "difference"}
    if facets is not None:
        facet_result["reason"] = facets
    status = "difference" if facet_result["status"] == "difference" else concept["status"]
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
        comparisons = [
            (_port_relation(types, item, proposal, direction), item) for item in available
        ]
        if not comparisons:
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
        comparison, candidate = min(
            comparisons,
            key=lambda pair: (
                pair[1][1].name != proposal[1].name,
                RELATION_RANK[pair[0]["status"]],
            ),
        )
        available.remove(candidate)
        matches.append(comparison)
    for candidate in available:
        matches.append(
            {
                "direction": direction,
                "candidate": candidate[1].witness(),
                "proposal": None,
                "concept": {
                    "candidate": candidate[0].value,
                    "proposal": None,
                    "status": "difference",
                },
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
            relation = _concept_relation(types, offered, requested, direction=direction)
            ranked.append((RELATION_RANK[relation["status"]], offered.value, offered, relation))
        if not ranked:
            results.append(
                {
                    "direction": direction,
                    "candidate": None,
                    "proposal": requested.value,
                    "status": "unknown",
                }
            )
            continue
        _, _, offered, relation = min(ranked)
        available.remove(offered)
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
                    RELATION_RANK[relation["status"]],
                    offered.value,
                    offered,
                    relation,
                )
            )
        if not ranked:
            results.append({"candidate": None, "proposal": requested.value, "status": "unknown"})
        else:
            _, _, offered, relation = min(ranked)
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


def _compare_interfaces(types, candidate_facts, candidate_root, proposal_facts, proposal_root):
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


def _review_cards(
    dataset,
    *,
    output=None,
    query=None,
    proposal=(),
    include_broader=False,
    ontology_graphs=None,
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
    graph_facts = [
        Facts(dataset, graph)
        for graph in sorted(graphs, key=str)
        if dataset.contains_named_graph(graph)
    ]
    graph_facts.extend(
        Facts.from_quads(graph, [q for q in proposal if q.graph_name == graph])
        for graph in sorted({q.graph_name for q in proposal}, key=str)
    )
    types = Types(graph_facts)
    labels = defaultdict(set)
    for p in LABELS:
        for q in chain(dataset.quads_for_pattern(None, p, None, None), proposal):
            if q.predicate == p and (q.graph_name in graphs or q in proposal):
                labels[q.subject].add(q.object.value)
    revisions = knowledge_graphs - {q.graph_name for q in proposal}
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
                for concept in sorted(offered, key=str):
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
            for field in ("claim", "member", "scope", "inputPort", "outputPort"):
                for item in props[n(field)]:
                    terms.update(labels[item])
                    if isinstance(item, NamedNode):
                        terms.add(item.value)
                    for q in dataset.quads_for_pattern(item, None, None, graph):
                        if q.predicate in {CONCEPT, STATEMENT, PORT_NAME, LABEL}:
                            terms.add(q.object.value)
                            terms.update(labels[q.object])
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
                            "claim",
                            "member",
                            "evidence",
                            "version",
                        )
                    },
                }
            )
    result = {"candidates": sorted(candidates, key=lambda row: (row["component"], row["graph"]))}
    return result


def _history(dataset, types, target, text, load_blob):
    from .governance import unavailable_graphs
    from .history import records

    for item in records(dataset, read=load_blob, inactive=unavailable_graphs(dataset), concepts={target}):
        concept = item["actual_concept"]
        if text and not any(text in t.casefold() for t in (item["execution"], item["key"], concept)):
            continue
        match = component_match(types, NamedNode(concept), target)
        if match["status"] != "coverage":
            continue
        port = item["source_port"]
        yield {
            "concept": concept,
            "port": port.witness() if port else None,
            "witness": match["witness"],
            **{k: item[k] for k in (
                "execution", "key", "plan", "judgment", "component", "graph", "source_event",
                "artifact", "evidence", "conditions", "resource", "material", "simulation",
                "projection", "dependencies", "default_for", "implementation", "implementation_graph",
            ) if k in item},
        }


def _ports(facts, component, direction):
    descriptions = []
    for concept, port in _component_ports(facts, component, direction):
        descriptions.append(
            {
                **port.witness(),
                "concept": concept.value,
                "facets": {
                    path: {key: getattr(value, "value", str(value)) for key, value in terms.items()}
                    for path, terms in sorted(port.facets.items())
                },
            }
        )
    return descriptions


def _descriptions(index, subject, predicates, sources):
    for predicate in predicates:
        for row in index.dataset.quads_for_pattern(subject, predicate, None, None):
            if index.accepts(row.graph_name, semantic=True):
                sources.add(row.graph_name.value)
                yield row.object.value


def _discovery_card(index, component, graph, types, target, text, relation):
    dataset = index.dataset
    facts = Facts(dataset, graph)
    root = NamedNode(component)
    items = inquiry.assertions(facts, root)
    if relation and not any(a["relation"] == relation for a in items):
        return None
    used = {graph}
    terms = {component, graph, *(a["relation"] for a in items)}
    declared = {
        field: set(facts.values(root, n(field)))
        for field in ("requires", "provides", "scope", "claim", "member", "evidence", "version")
    }
    for direction, field in (("input", "requires"), ("output", "provides")):
        for port in facts.values(root, n(direction + "Port")):
            declared[field].update(facts.iris(port, CONCEPT))
    witnesses = []
    if target:
        for concept in sorted(declared["provides"], key=str):
            proof = types.witness([concept], target)
            if proof is not None:
                witnesses.append({"provided": concept.value, "requested": target.value, **proof})
                used.update(edge[-1] for edge in proof["path"])
        if not witnesses:
            return None

    def labels(term):
        return sorted(set(_descriptions(index, term, catalog.LABELS, used)))

    names = labels(root)
    descriptions = sorted({v.value for p in catalog.DESCRIPTIONS for v in facts.values(root, p)})
    terms.update(names)
    terms.update(descriptions)
    implementations = []
    for owner in sorted(index.implementations(component, graph)):
        impl = Facts(dataset, owner)
        for key in impl.rows:
            if root not in impl.values(key, n("implements")) or facts.graph not in impl.values(key, n("componentGraph")):
                continue
            used.add(owner)
            bindings = {
                "implementation": key.value, "graph": owner, "labels": labels(key),
                **{p: sorted(v.value for v in impl.values(key, n(p))) for p in ("version", "scope", "entry")},
            }
            implementations.append(bindings)
            terms.update((key.value, owner, *bindings["labels"], *bindings["scope"], *bindings["entry"]))
            if text:
                terms.update(_descriptions(index, key, catalog.DESCRIPTIONS, used))
                for scope in impl.iris(key, n("scope")):
                    terms.update(labels(scope))
    if text:
        for prop in catalog.LINKS:
            for term in facts.values(root, prop):
                if isinstance(term, (Literal, NamedNode)):
                    terms.add(term.value)
                if isinstance(term, Literal):
                    continue
                terms.update(labels(term))
                terms.update(v.value for p in catalog.TEXT for v in facts.values(term, p))
                for concept in facts.iris(term, CONCEPT):
                    terms.add(concept.value)
                    terms.update(_descriptions(index, concept, catalog.TEXT, used))
    hits = sorted(t for t in terms if text and text in t.casefold())
    if text and not hits:
        return None
    return {
        "component": component, "graph": graph, "labels": names, "description": descriptions,
        "implementations": sorted(implementations, key=lambda row: (row["implementation"], row["graph"])),
        "matched_labels": hits, "witnesses": witnesses,
        **({"assertions": items} if items else {}),
        **{field: sorted(t.value for t in values) for field, values in declared.items()},
    }, used


def discover(dataset, *, output=None, query=None, relation=None, limit=None, ontology_graphs=None, load_blob=None):
    """Add current observations to discovery, never to a frozen publication comparison."""
    if limit is not None and (type(limit) is not int or limit <= 0):
        raise ValueError("Expected a positive discovery limit")
    index = catalog.Index(dataset, ontology_graphs=ontology_graphs)
    target = NamedNode(output) if output else None
    text = (query or "").strip().casefold()
    matches = []
    if target:
        matches.append(index.producers(target))
    if relation:
        matches.append(index.relations(relation))
    if text:
        matches.append(index.text(text))
    graphs = set.intersection(*matches) if matches else None
    types = index.witnesses(target) if target else None
    result = {"candidates": []}
    if limit is not None:
        result["truncated"] = False
    selected = set()
    for component, graph in index.members(index.subclasses(COMPONENT), graphs):
        catalog.count("candidate_graphs")
        found = _discovery_card(index, component, graph, types, target, text, relation)
        if found is None:
            continue
        if limit is not None and len(result["candidates"]) == limit:
            result["truncated"] = True
            break
        card, used = found
        selected.update(used)
        result["candidates"].append(card)
    if target:
        result["history"] = list(_history(dataset, types, target, text, load_blob))
    catalog.verify(dataset, selected)
    assessments = defaultdict(list)
    revisions = {NamedNode(c["graph"]) for c in result["candidates"]}
    observed = {q.graph_name.value for graph in revisions
                for q in dataset.quads_for_pattern(None, n("componentGraph"), graph, None)
                if is_available(dataset, q.graph_name, "assessment", index.inactive)}
    for graph in observed:
        facts = Facts(dataset, graph)
        for subject in facts.values(facts.graph, n("claimJudgment")):
            def terms(name):
                return sorted(t.value for t in facts.values(subject, n(name)))

            record = {
                "graph": graph, "judgment": subject.value,
                "positive": facts.values(subject, n("positive")) == {Literal(True)},
                **{name: terms(name) for name in (
                    "case", "claim", "scope", "implementation", "implementationGraph",
                    "verdict", "expectedOutcome", "axis", "evidenceKind", "condition", "stage", "code",
                )},
            }
            for revision in terms("componentGraph"):
                for component in terms("component"):
                    assessments[revision, component].append(record)
    for card in result["candidates"]:
        facts = Facts(dataset, card["graph"])
        root = NamedNode(card["component"])
        card["sources"] = sources(dataset, facts.graph)
        card["delivery"] = offerings(facts, root)
        for impl in card["implementations"]:
            impl_facts = Facts(dataset, impl["graph"])
            impl["sources"] = sources(dataset, impl_facts.graph)
            impl["delivery"] = offerings(impl_facts, NamedNode(impl["implementation"]))
        card["ports"] = {d: _ports(facts, root, d) for d in ("input", "output")}
        effects = facts.values(root, n("effect"))
        card["effect"] = next(iter(effects)).value if len(effects) == 1 else "unknown"
        card["usage"] = {
            direction + "s": [
                {"concept": concept.value, **usage.describe(port)}
                for concept, port in _component_ports(facts, root, direction)
            ]
            for direction in ("input", "output")
        }
        card["usage"]["examples"] = list(usage.examples(facts, root))
        card["claims"] = [
            {"id": claim.value, **{
                key: sorted(t.value for t in facts.values(claim, n(key)))
                for key in ("statement", "scope", "verificationMethod")
            }}
            for claim in facts.iris(root, CLAIM)
        ]
        card["relations"] = {
            key: sorted(t.value for t in facts.values(root, n(key)))
            for key in ("refines", "complements", "replaces", "relatedComponent", "member", "usesGraph")
            if facts.values(root, n(key))
        }
        card["checks"] = sorted(t.value for t in facts.values(root, n("requiresCheck")))
        card["entries"] = sorted(t.value for t in facts.values(root, n("entry")))
        card["assessments"] = sorted(assessments[card["graph"], card["component"]],
                                     key=lambda a: (a["graph"], a["judgment"]))
        card["gaps"] = []
        if any("schema" not in port for port in card["usage"]["inputs"]):
            card["gaps"].append("no_input_schema")
        if not card["entries"] and not card["implementations"]:
            card["gaps"].append("no_implementation")
        if not card["assessments"]:
            card["gaps"].append("no_claim_assessment")
        elif not any(item["positive"] for item in card["assessments"]):
            card["gaps"].append("no_positive_assessment")
    return result


def _claim_statements(facts, component):
    return {
        statement.value
        for claim in facts.values(component, CLAIM)
        for statement in facts.values(claim, STATEMENT)
        if isinstance(statement, Literal) and statement.value.strip()
    }


def _input_concepts(facts, component):
    return {
        concept
        for port in facts.values(component, INPUT_PORT)
        for concept in facts.iris(port, CONCEPT)
    }


def related(dataset, quads, *, ontology_graphs=None):
    """Compare the proposal before it is visible. Labels only suggest candidates."""
    results = {}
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
        [
            Facts(dataset, graph)
            for graph in sorted(graphs, key=str)
            if dataset.contains_named_graph(graph)
        ]
        + list(dict.fromkeys(proposal_facts.values()))
    )
    cards = _review_cards(dataset, proposal=quads, ontology_graphs=ontology_graphs)["candidates"]
    candidate_facts = {
        graph: Facts(dataset, NamedNode(graph)) for graph in {card["graph"] for card in cards}
    }
    for component, facts in sorted(proposal_facts.items(), key=lambda item: str(item[0])):
        facets_to_match = {
            field: {item.value for item in facts.iris(component, n(field))}
            for field in ("claim", "member", "scope")
        }
        names = {
            value.value.casefold() for prop in LABELS for value in facts.values(component, prop)
        }
        statements = {text.strip().casefold() for text in _claim_statements(facts, component)}
        input_concepts = _input_concepts(facts, component)
        for card in cards:
            published = candidate_facts[card["graph"]]
            candidate = NamedNode(card["component"])
            facets = [
                field
                for field, values in facets_to_match.items()
                if values.intersection(card[field])
            ]
            labels = [label for label in card["labels"] if label.casefold() in names]
            matching_statements = {
                text
                for text in _claim_statements(published, candidate)
                if text.strip().casefold() in statements
            }
            if matching_statements:
                facets.append("claim_statement")
            if any(
                component_match(types, proposed_input, existing_input)["status"] != "unknown"
                for proposed_input in input_concepts
                for existing_input in _input_concepts(published, candidate)
            ):
                facets.append("inputPort")
            if candidate == component:
                facets.append("same_identity")
            if set(facets) - {"scope"} or labels:
                key = (card["graph"], card["component"])
                row = results.setdefault(key, dict(card))
                row["matched_labels"] = sorted(
                    set(row["matched_labels"]) | set(labels) | matching_statements
                )
                row["matched_facets"] = sorted(set(row.get("matched_facets", ())) | set(facets))
        for concept in facts.iris(component, PROVIDES):
            names = {
                q.object.value
                for node in (component, concept)
                for q in quads.quads_for_subject(node)
                if q.predicate in LABELS
            }
            queries = [{"output": concept.value, "include_broader": True}]
            queries.extend({"query": label} for label in sorted(names) if label.strip())
            for params in queries:
                for card in _review_cards(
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
        relations = []
        for proposal in sorted(members, key=str):
            facts = proposal_facts[proposal]
            relations.append(
                {
                    "proposal": proposal.value,
                    "proposal_graph": facts.graph.value,
                    **_compare_interfaces(
                        types, candidate_facts[graph], NamedNode(component), facts, proposal
                    ),
                }
            )
        card["interface_comparisons"] = relations
    return [results[key] for key in sorted(results)]
