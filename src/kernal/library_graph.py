"""Explain candidate reuse in the published knowledge and ontology graphs."""

from collections import defaultdict, deque
from itertools import chain
from pyoxigraph import NamedNode

from .graph_workspace import COMPONENT, TYPE, NAMESPACE, available_graphs, semantic_graphs
from .validation import component_classes

LABEL = NamedNode("http://www.w3.org/2000/01/rdf-schema#label")
SKOS = "http://www.w3.org/2004/02/skos/core#"
SUBCLASS = NamedNode("http://www.w3.org/2000/01/rdf-schema#subClassOf")
EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")
PROVIDES = NamedNode(NAMESPACE + "provides")
REQUIRES = NamedNode(NAMESPACE + "requires")


def discover(dataset, *, output=None, query=None, proposal=(), include_broader=False):
    target = NamedNode(output) if output else None
    text = (query or "").strip().casefold()
    graphs = semantic_graphs(dataset)
    classes = component_classes(dataset, graphs, COMPONENT)
    labels = defaultdict(set)
    parents = defaultdict(list)
    for p in (LABEL, NamedNode(SKOS + "prefLabel"), NamedNode(SKOS + "altLabel")):
        for q in chain(dataset.quads_for_pattern(None, p, None, None), proposal):
            if q.predicate == p and (q.graph_name in graphs or q in proposal):
                labels[q.subject].add(q.object.value)
    for p in (SUBCLASS, EQUIVALENT):
        for q in chain(dataset.quads_for_pattern(None, p, None, None), proposal):
            if (
                q.predicate == p
                and (q.graph_name in graphs or q in proposal)
                and isinstance(q.object, NamedNode)
            ):
                parents[q.subject].append((q.object, q.graph_name, p))
                if p == EQUIVALENT:
                    parents[q.object].append((q.subject, q.graph_name, p))

    def match(start, required):
        queue = deque([(start, [])])
        seen = {start}
        while queue:
            node, path = queue.popleft()
            if node == required:
                return path
            for parent, graph, p in sorted(parents[node], key=str):
                if parent not in seen:
                    seen.add(parent)
                    queue.append(
                        (parent, [*path, [node.value, p.value, parent.value, graph.value]])
                    )
        return None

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
                    proof = match(concept, target)
                    if proof is not None:
                        witnesses.append(
                            {"provided": concept.value, "requested": target.value, "path": proof}
                        )
                    elif include_broader:
                        broader = match(target, concept)
                        if broader is not None:
                            witnesses.append(
                                {
                                    "provided": concept.value,
                                    "requested": target.value,
                                    "relation": "broader_output",
                                    "path": broader,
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


def related(dataset, quads):
    """Compare the proposal before it is visible. Labels only suggest candidates."""
    results = {}
    label_predicates = {LABEL, NamedNode(SKOS + "altLabel"), NamedNode(SKOS + "prefLabel")}
    classes = component_classes(dataset, semantic_graphs(dataset), COMPONENT, quads)
    members = {q.subject for q in quads if q.predicate == TYPE and q.object in classes}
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
            for card in discover(dataset, proposal=quads, **params)["candidates"]:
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
    return [results[key] for key in sorted(results)]
