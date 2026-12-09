"""Resolve an explicitly selected component revision and bind it for workflow execution."""

from dataclasses import dataclass
from hashlib import sha256
import json

from pyoxigraph import Literal, NamedNode

from .knowledge import Facts, Types, component_membership, n, read_port
from .rdf import RDF_TYPE as TYPE


def call_spec(value):
    """Validate a caller-supplied reference. All executable details come from pinned RDF."""
    required = {"component", "graph"}
    detached = {"implementation", "implementation_graph"}
    if not isinstance(value, dict) or set(value) not in (required, required | detached):
        raise ValueError("Each call requires component, graph and optionally implementation plus implementation_graph")
    result = {}
    for name in sorted(value):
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
    contract: Facts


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
    contract = facts_by_graph.get(graph)
    if contract is None or component_membership(contract, component, types) is None:
        raise SelectionError("missing_component_revision", **call)
    version = _version(contract, component, required=False)
    owner, root = contract, component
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
    pins = set()
    pending = {graph, owner.graph, *contract.iris(component, n("usesGraph")), *owner.iris(root, n("usesGraph"))}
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
                        frozenset(contract.iris(component, n("requiresCheck")) + owner.iris(root, n("requiresCheck"))),
                        frozenset(contract.values(component, n("effect")) | owner.values(root, n("effect"))),
                        frozenset(pins), contract)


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
    if selected.implementation is None:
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

    contract = selected.contract

    def copy_facets(source, target):
        for predicate, values in contract.rows[source].items():
            if predicate != n("field"):
                for value in values:
                    add(target, predicate, value)

    def child(parent, kind, key):
        digest = sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()
        return NamedNode(f"{parent.value}/{kind}/{digest}")

    for direction in ("inputPort", "outputPort"):
        for port in contract.values(selected.component, n(direction)):
            concept, descriptor = read_port(contract, port)
            local = child(binding, direction, [concept.value, descriptor.name])
            add(binding, n(direction), local)
            copy_facets(port, local)
            for field in contract.values(port, n("field")):
                (pointer,) = contract.values(field, n("pointer"))
                local_field = child(local, "field", pointer.value)
                add(local, n("field"), local_field)
                copy_facets(field, local_field)
    return binding
