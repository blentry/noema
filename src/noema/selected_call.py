"""Resolve an explicitly selected component revision and bind it for workflow execution."""

from dataclasses import dataclass

from pyoxigraph import Literal, NamedNode

from .knowledge import Facts, Types, component_membership, match_port, n, read_port
from .rdf import RDF_TYPE as TYPE


def call_spec(value):
    """Validate a caller-supplied reference. All executable details come from pinned RDF."""
    required = {"component", "graph"}
    detached = {"implementation", "implementation_graph"}
    if not isinstance(value, dict) or (set(value) - {"inputs", "outputs"}) not in (required, required | detached):
        raise ValueError("Each call requires component, graph and optionally implementation plus implementation_graph")
    result = {}
    for name in sorted(value):
        if name in {"inputs", "outputs"}:
            if not isinstance(value[name], dict) or not all(isinstance(k, str) and k and isinstance(v, str) for k, v in value[name].items()):
                raise ValueError(f"Call {name} must map local port names to data-key IRIs")
            result[name] = {k: NamedNode(v).value for k, v in sorted(value[name].items())}
            continue
        if not isinstance(value[name], str):
            raise ValueError(f"Call {name} must be an absolute IRI string")
        result[name] = NamedNode(value[name]).value
    return result


class SelectionError(ValueError):
    def __init__(self, reason, **detail):
        self.reason, self.detail = reason, detail
        super().__init__(f"{reason}: {detail}")


@dataclass(frozen=True)
class SelectedCall:
    component: NamedNode
    graph: NamedNode
    implementation: NamedNode | None
    implementation_graph: NamedNode | None
    version: str | None
    implementation_version: str | None
    entry: NamedNode
    checks: frozenset
    effects: frozenset
    pins: frozenset
    coverage: tuple


def _version(facts, root, *, required):
    versions = facts.values(root, n("version"))
    if not versions and not required:
        return None
    if len(versions) == 1:
        value = next(iter(versions))
        if isinstance(value, Literal) and value.datatype == Literal("").datatype and value.value:
            return value.value
    raise SelectionError("invalid_version", revision=facts.graph.value, declared_on=root.value)


def resolve(facts_by_graph, call, types):
    """Resolve a validated call against an indexed graph scope."""
    component, graph = NamedNode(call["component"]), NamedNode(call["graph"])
    declaration = facts_by_graph.get(graph)
    if declaration is None or component_membership(declaration, component, types) is None:
        raise SelectionError("missing_component_revision", **call)
    version = _version(declaration, component, required=False)
    owner, root = declaration, component
    impl = impl_graph = impl_version = None
    if "implementation" in call:
        impl = NamedNode(call["implementation"])
        impl_graph = NamedNode(call["implementation_graph"])
        owner, root = facts_by_graph.get(impl_graph), impl
        if (owner is None or owner.values(impl, n("implements")) != {component}
                or owner.values(impl, n("componentGraph")) != {graph}
                or n("ImplementationBinding") in owner.values(impl, TYPE)):
            raise SelectionError("invalid_implementation_revision", **call)
        impl_version = _version(owner, impl, required=True)
    entries = owner.iris(root, n("entry"))
    if len(entries) != 1:
        raise SelectionError("invalid_entry", **call)
    (entry,) = entries
    coverage = set()
    member_pins = set()
    checks = set(declaration.iris(component, n("requiresCheck"))) | set(owner.iris(root, n("requiresCheck")))
    effects = declaration.values(component, n("effect")) | owner.values(root, n("effect"))
    for mapping in owner.values(root, n("coverage")):
        targets = owner.iris(mapping, n("component"))
        revisions = owner.iris(mapping, n("componentGraph"))
        claims = owner.iris(mapping, n("claim"))
        if len(targets) != 1 or len(revisions) != 1 or not claims:
            raise SelectionError("invalid_coverage_mapping", **call)
        part, revision = targets[0], revisions[0]
        facts = facts_by_graph.get(revision)
        if (facts is None or component_membership(facts, part, types) is None
                or not set(claims) <= facts.values(part, n("claim"))):
            raise SelectionError("unmapped_claim", component=part.value, graph=revision.value)
        # The public call boundary must account for every external obligation.
        for prop in ("requires", "provides"):
            if not facts.values(part, n(prop)) <= declaration.values(component, n(prop)):
                raise SelectionError("incomplete_call_boundary", component=part.value, field=prop)
        for direction in ("inputPort", "outputPort"):
            boundary = [read_port(declaration, node) for node in declaration.values(component, n(direction))]
            for node in facts.values(part, n(direction)):
                concept, port = read_port(facts, node)
                if not any(c == concept and knowledge_port.name == port.name
                           and match_port(knowledge_port, port, {}) is None for c, knowledge_port in boundary):
                    raise SelectionError("unmapped_interface", component=part.value, port=port.name)
        checks.update(facts.iris(part, n("requiresCheck")))
        effects.update(facts.values(part, n("effect")))
        coverage.add((part, revision, claims))
        member_pins.update(facts.iris(part, n("usesGraph")))
    coverage = tuple(sorted(coverage, key=str))
    pins = set()
    pending = {graph, owner.graph, *member_pins, *(rev for _, rev, _ in coverage), *declaration.iris(component, n("usesGraph")), *owner.iris(root, n("usesGraph"))}
    while pending:
        pin = pending.pop()
        if pin in pins:
            continue
        facts = facts_by_graph.get(pin)
        if facts is None:
            raise SelectionError("missing_graph", graph=pin.value, component=component.value)
        pins.add(pin)
        pending.update(facts.iris(pin, n("usesGraph")))
    owners = [p for p in pins if facts_by_graph[p].values(entry, TYPE)]
    if len(owners) != 1:
        raise SelectionError("invalid_implementation_entry" if impl else "invalid_entry",
                             **call, entry=entry.value, owners=sorted(p.value for p in owners))
    return SelectedCall(component, graph, impl, impl_graph, version, impl_version, entry,
                        frozenset(checks), frozenset(effects), frozenset(pins), coverage)


def resolve_call(store, call, graph_iris):
    """Select exactly the supplied inline or detached revision in the caller's scope."""
    call = call_spec(call)
    if isinstance(graph_iris, (str, bytes)):
        raise ValueError("graph_iris must be a collection of named graphs")
    graphs = {g if isinstance(g, NamedNode) else NamedNode(g) for g in graph_iris}
    index = {g: Facts(store, g) for g in graphs}
    return resolve(index, call, Types(index.values()))


def bind_invoke(selected, invoke, plan_graph, add):
    """Write the Invoke target and exact revision; detached calls get a local binding."""
    for i, (component, revision, claims) in enumerate(selected.coverage):
        mapping = NamedNode(f"{invoke.value}/coverage/{i}")
        add(invoke, n("coverage"), mapping)
        add(mapping, n("component"), component)
        add(mapping, n("componentGraph"), revision)
        for claim in claims:
            add(mapping, n("claim"), claim)
    if selected.implementation is None:
        if selected.coverage:
            for check in selected.checks:
                add(invoke, n("requiresCheck"), check)
            for effect in selected.effects:
                add(invoke, n("effect"), effect)
        add(invoke, n("invokes"), selected.component)
        add(invoke, n("usesGraph"), selected.graph)
        return selected.component
    binding = NamedNode(invoke.value + "/binding")
    add(invoke, n("invokes"), binding)
    add(invoke, n("usesGraph"), plan_graph)
    add(binding, TYPE, n("ImplementationBinding"))
    for prop, value in (
        ("implements", selected.component), ("componentGraph", selected.graph),
        ("usesImplementation", selected.implementation), ("implementationGraph", selected.implementation_graph),
        ("version", Literal(selected.implementation_version)), ("entry", selected.entry),
    ):
        add(binding, n(prop), value)
    for effect in selected.effects:
        add(binding, n("effect"), effect)
    for check in selected.checks:
        add(binding, n("requiresCheck"), check)

    return binding
