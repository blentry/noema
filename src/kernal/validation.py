"""Structural validation of candidate RDF graphs against the installed SHACL shapes."""

from pyoxigraph import NamedNode, Quad, Store
from pyshacl import validate
from pyshacl.graph_abstraction import OxigraphDataGraph

from .rdf import NOEMA, RDFS, RDF_TYPE

SHAPES_GRAPH = NamedNode("urn:noema:shapes:1.0.0")
SUBCLASS = NamedNode(RDFS + "subClassOf")
EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")


def component_classes(dataset, graphs, component, proposal=()):
    """Named subclasses and equivalences visible in this publication scope."""
    from collections import defaultdict

    children = defaultdict(set)

    def register(q):
        if not isinstance(q.subject, NamedNode) or not isinstance(q.object, NamedNode):
            return
        if q.predicate in {SUBCLASS, EQUIVALENT}:
            children[q.object].add(q.subject)
            if q.predicate == EQUIVALENT:
                children[q.subject].add(q.object)

    for predicate in (SUBCLASS, EQUIVALENT):
        for q in dataset.quads_for_pattern(None, predicate, None, None):
            if q.graph_name in graphs:
                register(q)
    for q in proposal:
        register(q)
    pending = [component]
    classes = {component}
    while pending:
        for cls in children[pending.pop()] - classes:
            classes.add(cls)
            pending.append(cls)
    return classes


def validate_graph(dataset, graph, quads, component, component_roots):
    data_store = Store()
    data_store.extend(quads)
    # These are validation targets only. Authored graphs retain the declared types.
    data_store.extend(Quad(root, RDF_TYPE, component, graph) for root in component_roots)
    shape_store = Store()
    sources = {SHAPES_GRAPH}
    for statement in quads.quads_for_subject(graph):
        if statement.predicate != NamedNode(NOEMA + "shapesGraph"):
            continue
        source = statement.object
        from .graph_workspace import DIGEST, REGISTRY

        if not isinstance(source, NamedNode) or (
            source != SHAPES_GRAPH
            and not any(dataset.quads_for_pattern(source, DIGEST, None, REGISTRY))
        ):
            raise ValueError(f"Missing pinned SHACL graph {source}")
        if not any(
            dataset.quads_for_pattern(
                None, RDF_TYPE, NamedNode("http://www.w3.org/ns/shacl#NodeShape"), source
            )
        ):
            raise ValueError(f"SHACL graph has no node shapes: {source}")
        sources.add(source)
    for source in sources:
        shape_store.extend(
            Quad(q.subject, q.predicate, q.object, SHAPES_GRAPH)
            for q in dataset.quads_for_pattern(None, None, None, source)
        )
    data = OxigraphDataGraph(data_store, locked_context=graph.value)
    shapes = OxigraphDataGraph(shape_store, locked_context=SHAPES_GRAPH.value)
    conforms, _, report = validate(data_graph=data, shacl_graph=shapes, inference="none")
    if not conforms:
        raise ValueError(f"RDF graph violates its SHACL shape: {report}")
