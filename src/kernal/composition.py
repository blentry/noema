"""Validate component ports, contract entailment, wiring and selected call trees."""

from collections import Counter
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter

from .contracts import validate
from .store import digest


class PlanError(ValueError):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


class MaterialMismatch(PlanError):
    def __init__(self, port: str, detail: str):
        super().__init__("interface_mismatch", f"Material {port}: {detail}")
        self.port = port


def pin(component: dict, call_id: str, realization_id: str | None = None) -> dict:
    ref = {
        "call_id": call_id,
        "id": component["id"],
        "version": component["version"],
        "digest": digest(component),
        "interface_digest": digest(component["interface"]),
        "contract_digest": digest(component["contract"]),
    }
    if realization_id is not None:
        ref["realization_id"] = realization_id
    return ref


def interval(port):
    bounds = port.get("possible_output", port.get("tolerated_input"))
    if bounds is None:
        return None
    return Fraction(bounds["min"]), Fraction(bounds["max"])


def port_mismatch(source: dict, target: dict, *, facts=()) -> str | None:
    """Return the first requested facet the scoped semantic rules cannot prove."""
    from .semantics import facet_mismatch

    return facet_mismatch(source, target, facts=facts)


def compatible(source: dict, target: dict, *, facts=()) -> bool:
    """A producer must satisfy every requested facet. Edges determine direction."""
    return port_mismatch(source, target, facts=facts) is None


def check_resource_bindings(ports, refs):
    """Check linear resource use when concrete material identities are known."""
    by_ref = {}
    for port in ports:
        name = port["name"]
        ref = refs.get(name)
        if ref is None:
            continue
        prior = by_ref.setdefault(ref, [])
        if prior and (
            port.get("resource", "information") != "information"
            or any(old.get("resource", "information") != "information" for _, old in prior)
        ):
            uses = [n for n, _ in prior] + [name]
            raise PlanError(
                "interface_mismatch",
                "Duplicated exclusive or consumable material at " + ", ".join(uses),
            )
        prior.append((name, port))


def by_name(items, key):
    indexed = {item[key]: item for item in items}
    if len(indexed) != len(items):
        raise PlanError("interface_mismatch", f"Duplicate {key} in {[i[key] for i in items]}")
    return indexed


def _interface(component):
    ports = component["interface"]
    for direction in ("inputs", "outputs"):
        for name, port in by_name(ports[direction], "name").items():
            bounds = interval(port)
            if bounds and bounds[1] < bounds[0]:
                raise PlanError("interface_mismatch", f"Empty range on {name}")
            if "sampling_period_s" in port and Fraction(port["sampling_period_s"]) <= 0:
                raise PlanError("interface_mismatch", f"Nonpositive sampling period on {name}")


def claim_key(predicate):
    return digest(
        {"check_ref": predicate["check_ref"], "parameters": predicate.get("parameters", {})}
    )


def claim_facts(facts):
    return {claim_key(fact) for fact in facts if isinstance(fact, dict) and "check_ref" in fact}


def transport_claims(predicates, mapping, complete=True):
    """Rebind named port arguments when transporting an atomic claim over an edge."""
    for pred in predicates:
        args = dict(pred.get("parameters", {}))
        port_keys = [k for k in args if k == "port" or k.endswith("_port")]
        if not port_keys and not complete:
            continue
        if any(args[k] not in mapping for k in port_keys if isinstance(args[k], str)):
            continue
        if any(not isinstance(args[k], str) for k in port_keys):
            continue
        for k in port_keys:
            args[k] = mapping[args[k]]
        yield claim_key({"check_ref": pred["check_ref"], "parameters": args})


def _require(predicates, facts, where):
    for pred in predicates:
        if claim_key(pred) not in facts:
            raise PlanError(
                "guarantee_shortfall", f"{where}: no supporting guarantee for {pred['check_ref']}"
            )


def subject_bindings(pairs):
    from .semantics import bind_subjects
    from .store import Problem

    bindings = {}
    try:
        bind_subjects(pairs, bindings)
    except Problem as error:
        raise PlanError(error.code, str(error)) from error
    return bindings


def _resolve(ref, catalog, allow_drafts=False):
    key = (ref["id"], ref["version"])
    child = catalog.get(key)
    if (
        child is None
        or child["status"] == "withdrawn"
        or (child["status"] == "draft" and not allow_drafts)
    ):
        raise PlanError("environment", f"Unavailable child {key[0]}@{key[1]}")
    child = published_definition(child)
    expected = pin(child, ref["call_id"])
    for field in ("digest", "interface_digest", "contract_digest"):
        if field in ref and ref[field] != expected[field]:
            raise PlanError("interface_mismatch", f"{key[0]}@{key[1]}: stale {field}")
    return child


def _wiring(component, realization, catalog, allow_drafts=False, *, facts=()):
    refs = by_name(realization["children"], "call_id")
    children = {name: _resolve(ref, catalog, allow_drafts) for name, ref in refs.items()}
    sources = {"$in." + p["name"]: p for p in component["interface"]["inputs"]}
    targets = {"$out." + p["name"]: p for p in component["interface"]["outputs"]}
    predecessors = {}
    for name, child in children.items():
        predecessors[name] = set()
        for port in child["interface"]["inputs"]:
            targets[f"{name}.{port['name']}"] = port
        for port in child["interface"]["outputs"]:
            sources[f"{name}.{port['name']}"] = port
        if set(child["effects"]) - {"pure"} - set(component["effects"]):
            raise PlanError(
                "guarantee_shortfall", f"{name}: child effects exceed parent declaration"
            )

    from . import semantics

    semantic_scope = semantics.current()
    bindings = {}

    def owner(endpoint):
        return endpoint.split(".", 1)[0]

    def resolved(port, call):
        subject = port.get("subject", {})
        if "bind" not in subject:
            return port
        concrete = bindings.get((call, subject["bind"]))
        if concrete is None:
            return port
        value = dict(subject)
        value.pop("bind", None)
        value.update(concrete)
        replacement = dict(port, subject=value)
        if semantic_scope:
            semantic_scope.attach(replacement, semantic_scope.owner(port))
        return replacement

    def remember(call, name, concrete):
        key = call, name
        previous = bindings.get(key)
        if previous is not None and previous != concrete:
            raise PlanError(
                "interface_mismatch", f"subject binding {name} identifies different objects"
            )
        if previous is None:
            bindings[key] = dict(concrete)
            return True
        return False

    # Propagate concrete instances into call-local bindings before checking
    # output edges. A conversion Component may preserve its input subject in
    # an output declaration that uses a binding variable.
    for _ in range(len(realization["edges"]) + 1):
        changed = False
        for edge in realization["edges"]:
            src, dst = edge["from"], edge["to"]
            if src not in sources or dst not in targets:
                continue
            source_port = resolved(sources[src], owner(src))
            target_port = targets[dst]
            target_subject = target_port.get("subject", {})
            source_subject = source_port.get("subject", {})
            if "bind" not in target_subject:
                continue
            concrete = {
                key: source_subject[key]
                for key in ("instance", "resource", "type")
                if key in source_subject and key != "type"
            }
            if not concrete and "bind" in source_subject:
                source_binding = bindings.get((owner(src), source_subject["bind"]))
                if source_binding is not None:
                    concrete = source_binding
            if concrete and remember(owner(dst), target_subject["bind"], concrete):
                changed = True
        if not changed:
            break

    sources = {endpoint: resolved(port, owner(endpoint)) for endpoint, port in sources.items()}
    targets = {endpoint: resolved(port, owner(endpoint)) for endpoint, port in targets.items()}
    bound = set()
    fanout = Counter()
    port_maps = {}
    subject_pairs = []
    for edge in realization["edges"]:
        src, dst = edge["from"], edge["to"]
        if src not in sources or dst not in targets:
            raise PlanError("interface_mismatch", f"Unknown or backwards edge {src} -> {dst}")
        source_call = src.split(".", 1)[0]
        edge_facts = tuple(facts)
        if source_call in children:
            edge_facts = (*edge_facts, *children[source_call]["contract"]["post"])
        mismatch = port_mismatch(sources[src], targets[dst], facts=edge_facts)
        if mismatch:
            raise PlanError("interface_mismatch", f"{src} -> {dst}: {mismatch}")
        subject_pairs.append((sources[src], targets[dst]))
        if dst in bound:
            raise PlanError("ambiguity", f"Multiple producers for {dst}")
        bound.add(dst)
        fanout[src] += 1
        if fanout[src] > 1 and sources[src].get("resource") in {"consumable", "exclusive"}:
            raise PlanError("interface_mismatch", f"Multiple consumers of {src}")
        owner, consumer = src.split(".")[0], dst.split(".")[0]
        if owner in children and consumer in children:
            predecessors[consumer].add(owner)
        mapping = port_maps.setdefault((owner, consumer), {})
        mapping[src.split(".")[1]] = dst.split(".")[1]
    subject_bindings(subject_pairs)
    if missing := targets.keys() - bound:
        raise PlanError("missing_material", "Unbound ports: " + ", ".join(sorted(missing)))
    try:
        order = tuple(TopologicalSorter(predecessors).static_order())
    except CycleError as e:
        raise PlanError(
            "interface_mismatch", f"Data cycle in {component['id']}: {e.args[-1]}"
        ) from None

    parent_facts = {claim_key(p) for p in component["contract"]["pre"]}
    child_facts = {
        name: {claim_key(p) for p in c["contract"]["post"]} for name, c in children.items()
    }
    for call in order:
        available = set(
            transport_claims(component["contract"]["pre"], port_maps.get(("$in", call), {}))
        )
        for upstream in predecessors[call]:
            ports = port_maps[upstream, call]
            complete = all(p["name"] in ports for p in children[upstream]["interface"]["outputs"])
            available.update(
                transport_claims(children[upstream]["contract"]["post"], ports, complete)
            )
        _require(children[call]["contract"]["pre"], available, call)
    exported = set()
    for name, child in children.items():
        if (name, "$out") in port_maps:
            ports = port_maps[name, "$out"]
            complete = all(p["name"] in ports for p in child["interface"]["outputs"])
            exported.update(transport_claims(child["contract"]["post"], ports, complete))
    _require(component["contract"]["post"], exported, component["id"])
    established = parent_facts.union(*child_facts.values())
    _require(realization.get("constraints", []), established, "system constraints")
    return order, refs, children


def expand(
    component,
    catalog,
    call_id,
    chosen=None,
    stack=(),
    *,
    tick=None,
    allow_drafts=False,
    facts=(),
    assess=None,
    generated=False,
    inputs=None,
    pending=(),
    allow_unqualified=False,
    root_goal=False,
):
    inputs = inputs or {}
    if tick is not None:
        tick()
    key = component["id"], component["version"]
    if key in stack:
        raise PlanError("interface_mismatch", f"Recursive child reference: {component['id']}")
    if component["status"] == "withdrawn":
        raise PlanError("environment", f"Withdrawn Component {component['id']}")
    _interface(component)
    realizations = by_name(component["realizations"], "id")
    if chosen is not None and chosen not in realizations:
        raise PlanError("environment", f"Unavailable realization {chosen} for {component['id']}")
    errors = []
    for item in [realizations[chosen]] if chosen is not None else realizations.values():
        kind = item["kind"]
        bound = {
            "id": component["id"],
            "version": component["version"],
            "call_id": call_id,
            "component_ref": digest(component),
            "kind": kind,
            "realization_id": item["id"],
            "edges": [],
            "children": [],
            "inputs": {},
        }
        try:
            known_inputs = inputs
            outputs = {}
            if generated:
                bound["generated"] = True
            elif assess is not None:
                support, known_inputs, outputs = assess(
                    component, item["id"], inputs, pending, root_goal
                )
                if support["status"] != "qualified":
                    if not allow_unqualified:
                        raise PlanError(
                            "guarantee_shortfall",
                            f"No matching qualification for {component['id']}#{item['id']}",
                        )
                    bound["qualification_gap"] = support
            if kind == "data" and component["interface"]["inputs"]:
                raise PlanError("interface_mismatch", "Static data cannot consume inputs")
            if kind == "composite":
                local_facts = (
                    *facts,
                    *component["contract"]["pre"],
                    *item.get("constraints", []),
                )
                order, refs, children = _wiring(
                    component, item, catalog, allow_drafts, facts=local_facts
                )
                values = {"$in." + name: ref for name, ref in known_inputs.items()}
                pending_sources = {"$in." + name for name in pending}
                for name in order:
                    prefix = name + "."
                    incoming = {
                        edge["to"][len(prefix) :]: edge["from"]
                        for edge in item["edges"]
                        if edge["to"].startswith(prefix)
                    }
                    child_inputs = {
                        port: values[source]
                        for port, source in incoming.items()
                        if source in values
                    }
                    waiting = {
                        port
                        for port, source in incoming.items()
                        if source in pending_sources and port not in child_inputs
                    }
                    child, produced = expand(
                        children[name],
                        catalog,
                        name,
                        refs[name].get("realization_id"),
                        (*stack, key),
                        tick=tick,
                        allow_drafts=allow_drafts,
                        facts=local_facts,
                        assess=assess,
                        inputs=child_inputs,
                        pending=waiting,
                        allow_unqualified=allow_unqualified,
                    )
                    bound["children"].append(child)
                    values.update({prefix + port: ref for port, ref in produced.items()})
                bound["edges"] = item["edges"]
                outputs = {
                    **outputs,
                    **{
                        edge["to"][5:]: values[edge["from"]]
                        for edge in item["edges"]
                        if edge["to"].startswith("$out.") and edge["from"] in values
                    },
                }
            return bound, outputs
        except PlanError as e:
            errors.append(e)
    raise errors[0]


def validate_component(component, catalog) -> None:
    """Publication checks all realizations, including ones not used by the first plan."""
    validate("component", component)
    from . import semantics

    if semantics.current():
        semantics.pin_ports(
            [*component["interface"]["inputs"], *component["interface"]["outputs"]],
            component.get("vocabulary_refs"),
        )
    for key, body in (("interface_digest", "interface"), ("contract_digest", "contract")):
        if key in component and component[key] != digest(component[body]):
            raise PlanError("interface_mismatch", "Stale " + key)
    if "children_digest" in component:
        children = [r["children"] for r in component["realizations"] if r["kind"] == "composite"]
        if component["children_digest"] != digest(children):
            raise PlanError("interface_mismatch", "Stale children_digest")
    for item in component["realizations"]:
        expand(component, catalog, "root", item["id"])


def unique_assignment(candidates, tick=None):
    """Find the unique full one-to-one assignment of requirements to compatible sources."""
    def matching(forbidden=None):
        owners = {}

        def augment(target, seen):
            for source in candidates[target]:
                if tick:
                    tick()
                if source in seen or (target, source) == forbidden:
                    continue
                seen.add(source)
                if source not in owners or augment(owners[source], seen):
                    owners[source] = target
                    return True
            return False

        for target in sorted(candidates, key=lambda name: (len(candidates[name]), name)):
            if not augment(target, set()):
                return None
        return {target: source for source, target in owners.items()}

    assignment = matching()
    if assignment is None:
        raise PlanError("interface_mismatch", "No complete compatible output assignment")
    for target, source in assignment.items():
        if len(candidates[target]) > 1 and matching((target, source)) is not None:
            raise PlanError("ambiguity", f"Indistinguishable outputs for {target}")
    return assignment


def supports(component, goal, *, facts=(), tick=None):
    """Resolve a unique one-to-one assignment for the complete goal interface."""
    outputs = by_name(component["interface"]["outputs"], "name")
    candidates = {}
    for need in goal["outputs"]:
        options = [
            name
            for name, port in outputs.items()
            if compatible(port, need, facts=(*facts, *component["contract"]["post"]))
        ]
        candidates[need["name"]] = [need["name"]] if need["name"] in options else options

    assignment = unique_assignment(candidates, tick)
    facts = set(
        transport_claims(
            component["contract"]["post"], {source: target for target, source in assignment.items()}
        )
    )
    _require(goal["acceptance"], facts, "goal")
    available = {claim_key(p) for p in goal.get("constraints", [])}
    _require(component["contract"]["pre"], available, "root precondition")
    _require(
        goal.get("constraints", []),
        facts | {claim_key(p) for p in component["contract"]["pre"]},
        "goal constraints",
    )
    return assignment


def published_definition(component):
    # Lifecycle events are stored separately. Pinned bytes are the immutable
    # publication, including its original published state.
    if component["status"] in {"deprecated", "withdrawn"}:
        return dict(component, status="published")
    return component
