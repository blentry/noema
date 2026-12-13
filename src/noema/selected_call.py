"""Resolve an explicitly selected component revision and bind it for workflow execution."""

from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from pyoxigraph import Literal, NamedNode

from .knowledge import Facts, Types, bound_output, component_membership, match_port, n, read_port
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
    internal_bindings: tuple


def _version(facts, root, *, required):
    versions = facts.values(root, n("version"))
    if not versions and not required:
        return None
    if len(versions) == 1:
        value = next(iter(versions))
        if isinstance(value, Literal) and value.datatype == Literal("").datatype and value.value:
            return value.value
    raise SelectionError("invalid_version", revision=facts.graph.value, declared_on=root.value)


def _coverage_target(facts, mapping):
    targets = facts.values(mapping, n("component"))
    revisions = facts.values(mapping, n("componentGraph"))
    claims = facts.values(mapping, n("claim"))
    if (len(targets) != 1 or len(revisions) != 1 or not claims
            or not all(isinstance(term, NamedNode) for term in targets | revisions | claims)):
        raise SelectionError("invalid_coverage_mapping", graph=facts.graph.value)
    return next(iter(targets)), next(iter(revisions)), tuple(sorted(claims, key=str))


def _ports(facts, component, direction, prop):
    ports = {}
    names, concepts = set(), set()
    for node in sorted(facts.values(component, n(direction)), key=str):
        try:
            concept, port = read_port(facts, node)
        except ValueError as exc:
            raise SelectionError("unmapped_interface", component=component.value,
                                 graph=facts.graph.value, detail=str(exc)) from exc
        if concept not in facts.values(component, n(prop)) or port.name in names:
            raise SelectionError("unmapped_interface", component=component.value,
                                 graph=facts.graph.value, port=port.name)
        names.add(port.name)
        concepts.add(concept)
        ports[node] = (concept, port)
    return ports


def _physical(port):
    return any("resourceState" in fields or "resource" in fields and fields["resource"] != Literal("information")
               for fields in port.facets.values())


def _internal_order(owner, root, members, ports):
    predecessors = {member: set() for member in sorted(members.values(), key=str)}
    incoming, outgoing = {}, set()
    for edge in sorted(owner.values(root, n("internalBinding")), key=str):
        fields = [owner.values(edge, n(k)) for k in
                  ("fromCoverage", "sourcePort", "toCoverage", "targetPort")]
        if any(len(values) != 1 for values in fields):
            raise SelectionError("invalid_internal_binding", graph=owner.graph.value)
        left, source, right, target = (next(iter(values)) for values in fields)
        producer, consumer = members.get(left), members.get(right)
        if (producer is None or consumer is None
                or not isinstance(source, NamedNode) or not isinstance(target, NamedNode)
                or source not in ports[producer, "outputPort"]
                or target not in ports[consumer, "inputPort"]):
            raise SelectionError("invalid_internal_binding", graph=owner.graph.value)
        if (consumer, target) in incoming:
            raise SelectionError("ambiguous_internal_input", component=consumer[0].value,
                                 graph=consumer[1].value, port=target.value)
        incoming[consumer, target] = (producer, source)
        outgoing.add((producer, source))
        predecessors[consumer].add(producer)
    try:
        order = list(TopologicalSorter(predecessors).static_order())
    except CycleError as exc:
        raise SelectionError("internal_binding_cycle", graph=owner.graph.value) from exc
    return order, incoming, outgoing


def _joint_boundary(index, types, declaration, component, owner, root, members, pins):
    """Only explicit, acyclic information flow can discharge a member port internally."""
    directions = (("inputPort", "requires"), ("outputPort", "provides"))
    public = {}
    ports = {}
    for direction, prop in directions:
        boundary = _ports(declaration, component, direction, prop)
        public[direction] = {(c, p.name): p for c, p in boundary.values()}
        for member in members.values():
            part, revision, _ = member
            ports[member, direction] = _ports(index[revision], part, direction, prop)

    order, incoming, outgoing = _internal_order(owner, root, members, ports)
    bindings = {}
    edges = []
    physical = set()
    for member in order:
        part, revision, _ = member
        location = {"component": part.value, "graph": revision.value}
        bindings[member] = {}
        for direction, prop in directions:
            declared = ports[member, direction]
            internal = incoming if direction == "inputPort" else outgoing
            # A concept can have multiple inputs. Binding one discharges only that port.
            required = set(index[revision].iris(part, n(prop))) - {c for c, _ in declared.values()}
            required.update(c for node, (c, _) in declared.items() if (member, node) not in internal)
            external = declaration.values(component, n(prop))
            if not required <= external:
                raise SelectionError("incomplete_call_boundary", **location, field=prop)
            for node, (concept, port) in declared.items():
                if direction == "inputPort" and (member, node) in incoming:
                    producer, source = incoming[member, node]
                    actual, offered = ports[producer, "outputPort"][source]
                    if _physical(offered) or _physical(port):
                        raise SelectionError("internal_resource", **location, port=port.name)
                    path = types.path(actual, concept)
                    offered = bound_output(offered, bindings[producer])
                    if path is None or match_port(offered, port, bindings[member]) is not None:
                        raise SelectionError("internal_interface_mismatch", **location,
                                             port=port.name, provided=actual.value, required=concept.value)
                    pins.update(step[3] for step in path)
                    edges.append((producer, source, member, node))
                    continue
                if direction == "outputPort" and concept not in external:
                    continue
                exposed = public[direction].get((concept, port.name))
                if exposed is None or match_port(exposed, port, bindings[member]) is not None:
                    raise SelectionError("unmapped_interface", **location, port=port.name)
                if _physical(exposed):
                    key = direction, exposed.node
                    if key in physical:
                        raise SelectionError("shared_resource_port", **location, port=port.name)
                    physical.add(key)
    return tuple(sorted(edges, key=str))


def _shared_checks(index, pins, required_by):
    # An IRI alone does not turn a check for one revision into a check for another.
    for check, obligations in required_by.items():
        if len(obligations) < 2:
            continue
        covered = set()
        for graph in pins:
            facts = index[graph]
            if n("Check") in facts.values(check, TYPE):
                for mapping in facts.values(check, n("coverage")):
                    target = _coverage_target(facts, mapping)
                    if facts.values(check, n("claim")).intersection(target[2]):
                        covered.add(target)
        if not obligations <= covered:
            raise SelectionError("ambiguous_coverage_check", check=check.value)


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
    members = {}
    required_by = {}
    member_pins = set()
    checks = set(declaration.iris(component, n("requiresCheck"))) | set(owner.iris(root, n("requiresCheck")))
    effects = declaration.values(component, n("effect")) | owner.values(root, n("effect"))
    for mapping in sorted(owner.values(root, n("coverage")), key=str):
        member = _coverage_target(owner, mapping)
        part, revision, claims = member
        facts = facts_by_graph.get(revision)
        membership = component_membership(facts, part, types) if facts is not None else None
        if membership is None or not set(claims) <= facts.values(part, n("claim")):
            raise SelectionError("unmapped_claim", component=part.value, graph=revision.value)
        if member in members.values():
            raise SelectionError("duplicate_coverage_mapping", component=part.value, graph=revision.value)
        members[mapping] = member
        for check in facts.iris(part, n("requiresCheck")):
            required_by.setdefault(check, set()).add(member)
        effects.update(facts.values(part, n("effect")))
        member_pins.update(step[3] for step in membership)
        member_pins.update(facts.iris(part, n("usesGraph")))
    coverage = tuple(sorted(members.values(), key=str))
    checks.update(required_by)
    internal = ()
    if members or owner.values(root, n("internalBinding")):
        internal = _joint_boundary(facts_by_graph, types, declaration, component,
                                   owner, root, members, member_pins)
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
    _shared_checks(facts_by_graph, pins, required_by)
    owners = [p for p in pins if facts_by_graph[p].values(entry, TYPE)]
    if len(owners) != 1:
        raise SelectionError("invalid_implementation_entry" if impl else "invalid_entry",
                             **call, entry=entry.value, owners=sorted(p.value for p in owners))
    return SelectedCall(component, graph, impl, impl_graph, version, impl_version, entry,
                        frozenset(checks), frozenset(effects), frozenset(pins), coverage, internal)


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
    mappings = {}
    for i, member in enumerate(selected.coverage):
        component, revision, claims = member
        mapping = NamedNode(f"{invoke.value}/coverage/{i}")
        mappings[member] = mapping
        add(invoke, n("coverage"), mapping)
        add(mapping, n("component"), component)
        add(mapping, n("componentGraph"), revision)
        for claim in claims:
            add(mapping, n("claim"), claim)
    for i, (producer, source, consumer, target) in enumerate(selected.internal_bindings):
        edge = NamedNode(f"{invoke.value}/internal/{i}")
        add(invoke, n("internalBinding"), edge)
        add(edge, n("fromCoverage"), mappings[producer])
        add(edge, n("sourcePort"), source)
        add(edge, n("toCoverage"), mappings[consumer])
        add(edge, n("targetPort"), target)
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
