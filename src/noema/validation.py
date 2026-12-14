"""Structural validation of candidate RDF graphs against the installed SHACL shapes."""

from pyoxigraph import NamedNode, Quad, Store
from pyshacl import validate
from pyshacl.graph_abstraction import OxigraphDataGraph

from . import ontology
from .rdf import NOEMA, RDFS, RDF_TYPE
from .knowledge import Facts, Types

SHAPES_GRAPH = NamedNode(next(m["graph"] for m in ontology.modules() if m["id"] == "noema-shapes"))
SUBCLASS = NamedNode(RDFS + "subClassOf")
EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")


def component_classes(dataset, graphs, component, proposal=()):
    """Named classes that reach the requested class in the selected graphs."""
    facts = [
        Facts(dataset, graph)
        for graph in sorted(graphs, key=str)
        if dataset.contains_named_graph(graph)
    ]
    by_graph = {}
    for quad in proposal:
        by_graph.setdefault(quad.graph_name, []).append(quad)
    facts.extend(Facts.from_quads(graph, quads) for graph, quads in by_graph.items())
    types = Types(facts)
    candidates = {component}
    for graph_facts in facts:
        candidates.update(
            obj
            for props in graph_facts.rows.values()
            for obj in props.get(RDF_TYPE, ())
            if isinstance(obj, NamedNode)
        )
        candidates.update(
            subject
            for subject, props in graph_facts.rows.items()
            if any(relation in props for relation in (SUBCLASS, EQUIVALENT))
        )
    return {
        candidate
        for candidate in candidates
        if isinstance(candidate, NamedNode)
        and types.path(candidate, component, class_only=True) is not None
    }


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
    from . import context, inquiry
    from .knowledge import n, read_port

    facts = Facts(data_store, graph)
    for quad in data_store.quads_for_pattern(None, n("schema"), None, graph):
        read_port(facts, quad.subject)
    for root in component_roots:
        inquiry.assertions(facts, root)
    for goal in data_store.quads_for_pattern(None, RDF_TYPE, n("Goal"), graph):
        questions = inquiry.answers(facts, goal.subject)
        activities = inquiry.activities(facts, goal.subject)
        if not (questions or activities or facts.values(goal.subject, n("requires"))):
            raise ValueError("Expected a delivery, question or activity")
        if facts.values(goal.subject, n("inputValues")):
            context.bindings(dataset, facts)
        context.conflicts(dataset, facts)
