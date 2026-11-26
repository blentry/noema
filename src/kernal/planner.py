"""Typed, bounded search and checking for a local Component library."""

from __future__ import annotations

import time
from collections import Counter
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
from itertools import chain, product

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


def _interval(port):
    bounds = port.get("possible_output", port.get("tolerated_input"))
    if bounds is None:
        return None
    return Fraction(bounds["min"]), Fraction(bounds["max"])


def _mismatch(source: dict, target: dict, *, facts=()) -> str | None:
    """Return the first requested facet the scoped semantic rules cannot prove."""
    from .semantics import facet_mismatch

    return facet_mismatch(source, target, facts=facts)


def compatible(source: dict, target: dict, *, facts=()) -> bool:
    """A producer must satisfy every requested facet. Edges determine direction."""
    return _mismatch(source, target, facts=facts) is None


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


def _by_name(items, key):
    indexed = {item[key]: item for item in items}
    if len(indexed) != len(items):
        raise PlanError("interface_mismatch", f"Duplicate {key} in {[i[key] for i in items]}")
    return indexed


def _interface(component):
    ports = component["interface"]
    for direction in ("inputs", "outputs"):
        for name, port in _by_name(ports[direction], "name").items():
            bounds = _interval(port)
            if bounds and bounds[1] < bounds[0]:
                raise PlanError("interface_mismatch", f"Empty range on {name}")
            if "sampling_period_s" in port and Fraction(port["sampling_period_s"]) <= 0:
                raise PlanError("interface_mismatch", f"Nonpositive sampling period on {name}")


def _claim_key(predicate):
    return digest(
        {"check_ref": predicate["check_ref"], "parameters": predicate.get("parameters", {})}
    )


def _claim_facts(facts):
    return {_claim_key(fact) for fact in facts if isinstance(fact, dict) and "check_ref" in fact}


def _transport(predicates, mapping, complete=True):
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
        yield _claim_key({"check_ref": pred["check_ref"], "parameters": args})


def _require(predicates, facts, where):
    for pred in predicates:
        if _claim_key(pred) not in facts:
            raise PlanError(
                "guarantee_shortfall", f"{where}: no supporting guarantee for {pred['check_ref']}"
            )


def _resolve(ref, catalog, allow_drafts=False):
    key = (ref["id"], ref["version"])
    child = catalog.get(key)
    if (
        child is None
        or child["status"] == "withdrawn"
        or (child["status"] == "draft" and not allow_drafts)
    ):
        raise PlanError("environment", f"Unavailable child {key[0]}@{key[1]}")
    child = _usable_definition(child)
    expected = pin(child, ref["call_id"])
    for field in ("digest", "interface_digest", "contract_digest"):
        if field in ref and ref[field] != expected[field]:
            raise PlanError("interface_mismatch", f"{key[0]}@{key[1]}: stale {field}")
    return child


def _wiring(component, realization, catalog, allow_drafts=False, *, facts=()):
    refs = _by_name(realization["children"], "call_id")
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

    bound = set()
    fanout = Counter()
    port_maps = {}
    subject_pairs = []
    for edge in realization["edges"]:
        src, dst = edge["from"], edge["to"]
        if src not in sources or dst not in targets:
            raise PlanError("interface_mismatch", f"Unknown or backwards edge {src} -> {dst}")
        mismatch = _mismatch(sources[src], targets[dst], facts=facts)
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
    from .semantics import bind_subjects

    bind_subjects(subject_pairs, {})
    if missing := targets.keys() - bound:
        raise PlanError("missing_material", "Unbound ports: " + ", ".join(sorted(missing)))
    try:
        order = tuple(TopologicalSorter(predecessors).static_order())
    except CycleError as e:
        raise PlanError(
            "interface_mismatch", f"Data cycle in {component['id']}: {e.args[-1]}"
        ) from None

    parent_facts = {_claim_key(p) for p in component["contract"]["pre"]}
    child_facts = {
        name: {_claim_key(p) for p in c["contract"]["post"]} for name, c in children.items()
    }
    for call in order:
        available = set(_transport(component["contract"]["pre"], port_maps.get(("$in", call), {})))
        for upstream in predecessors[call]:
            ports = port_maps[upstream, call]
            complete = all(p["name"] in ports for p in children[upstream]["interface"]["outputs"])
            available.update(_transport(children[upstream]["contract"]["post"], ports, complete))
        _require(children[call]["contract"]["pre"], available, call)
    exported = set()
    for name, child in children.items():
        if (name, "$out") in port_maps:
            ports = port_maps[name, "$out"]
            complete = all(p["name"] in ports for p in child["interface"]["outputs"])
            exported.update(_transport(child["contract"]["post"], ports, complete))
    _require(component["contract"]["post"], exported, component["id"])
    established = parent_facts.union(*child_facts.values())
    _require(realization.get("constraints", []), established, "system constraints")
    return order, refs, children


def _expand(
    component, catalog, call_id, chosen=None, stack=(), *, tick=None, allow_drafts=False, facts=()
):
    if tick is not None:
        tick()
    key = component["id"], component["version"]
    if key in stack:
        raise PlanError("interface_mismatch", f"Recursive child reference: {component['id']}")
    if component["status"] == "withdrawn":
        raise PlanError("environment", f"Withdrawn Component {component['id']}")
    _interface(component)
    realizations = _by_name(component["realizations"], "id")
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
                bound["children"] = [
                    _expand(
                        children[n],
                        catalog,
                        n,
                        refs[n].get("realization_id"),
                        (*stack, key),
                        tick=tick,
                        allow_drafts=allow_drafts,
                        facts=local_facts,
                    )
                    for n in order
                ]
                bound["edges"] = item["edges"]
            return bound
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
        _expand(component, catalog, "root", item["id"])


def _supports(component, goal, *, facts=()):
    outputs = component["interface"]["outputs"]
    needed = goal["outputs"]
    # A name can disambiguate two outputs of the same type, but cannot
    # override a change of role, object, or range.
    used = set()
    for need in needed:
        choices = [
            p for p in outputs if p["name"] not in used and compatible(p, need, facts=facts)
        ]
        if not choices:
            raise PlanError("interface_mismatch", f"No compatible output for {need['name']}")
        named = [p for p in choices if p["name"] == need["name"]]
        if len(named or choices) != 1:
            raise PlanError("ambiguity", f"Indistinguishable outputs for {need['name']}")
        used.add((named or choices)[0]["name"])
    facts = {_claim_key(p) for p in component["contract"]["post"]}
    _require(goal["acceptance"], facts, "goal")
    available = {_claim_key(p) for p in goal.get("constraints", [])}
    _require(component["contract"]["pre"], available, "root precondition")
    _require(
        goal.get("constraints", []),
        facts | {_claim_key(p) for p in component["contract"]["pre"]},
        "goal constraints",
    )


class _BudgetReached(Exception):
    pass


class _Budget:
    def __init__(self, budget):
        self.limit = budget.get("expansions", 10_000)
        self.deadline = time.monotonic() + budget.get("wall_ms", 5000) / 1000
        self.used = 0

    def tick(self):
        if self.used >= self.limit or time.monotonic() >= self.deadline:
            raise _BudgetReached
        self.used += 1


def _port_state(port):
    return digest({k: v for k, v in port.items() if k not in {"name", "direction"}})


def _conversion_paths(source, target, catalog, search, *, facts=()):
    """Find shortest, published directed conversion paths between two port contracts."""
    queue = [(source, ())]
    visited = {( _port_state(source), frozenset())}
    solutions = []
    shortest = None
    while queue:
        current, path = queue.pop(0)
        if shortest is not None and len(path) >= shortest:
            continue
        for component in catalog.values():
            if component["status"] != "published" or not component.get("conversion", False):
                continue
            if any(step[0]["id"] == component["id"] for step in path):
                continue
            inputs = component["interface"]["inputs"]
            outputs = component["interface"]["outputs"]
            for input_port in inputs:
                search.tick()
                if not compatible(current, input_port, facts=facts):
                    continue
                for output_port in outputs:
                    search.tick()
                    next_path = path + ((component, input_port["name"], output_port["name"]),)
                    if compatible(output_port, target, facts=facts):
                        shortest = len(next_path)
                        solutions.append(next_path)
                    elif shortest is None:
                        key = (
                            _port_state(output_port),
                            frozenset(step[0]["id"] for step in next_path),
                        )
                        if key not in visited:
                            visited.add(key)
                            queue.append((output_port, next_path))
        # Layered traversal keeps path length monotonic despite the list queue.
    unique = {}
    for path in solutions:
        signature = tuple((step[0]["id"], step[0]["version"], step[1], step[2]) for step in path)
        unique[signature] = path
    if len(unique) > 1:
        routes = [" -> ".join(step[0]["id"] for step in path) for path in unique.values()]
        raise PlanError("ambiguity", "Multiple conversion routes: " + "; ".join(sorted(routes)))
    return next(iter(unique.values()), ())


def _candidates(port, catalog, search=None, *, facts=()):
    """Yield producers and their shortest approved conversion path to a required port."""
    for c in catalog.values():
        if c["status"] == "published" or (
            c["status"] == "draft" and c["id"].startswith("ncap://local.plan/material/")
        ):
            for p in c["interface"]["outputs"]:
                if search is not None:
                    search.tick()
                if compatible(p, port, facts=facts):
                    yield c, p, ()
                elif search is not None:
                    path = _conversion_paths(p, port, catalog, search, facts=facts)
                    if path:
                        yield c, p, path


def _material_for(port, materials, *, facts=()):
    matches = {}
    for key, material in materials.items():
        if isinstance(material, str):
            if key == port["name"]:
                matches[key] = material
        else:
            mismatch = _mismatch(material["port"], port, facts=facts)
            if mismatch is None:
                matches[key] = material["artifact_ref"]
    if port["name"] in matches:
        return matches[port["name"]]
    if len(set(matches.values())) > 1:
        raise PlanError("ambiguity", f"Multiple materials match {port['name']}")
    return next(iter(matches.values()), None)


def _material_source(material):
    """Represent an explicitly typed uploaded artifact as a project-local producer."""
    if not {"blob_ref", "media_type"} <= material.keys():
        return None
    reference = material["artifact_ref"]
    topology = {"artifact_ref": reference, "port": material["port"]}
    identifier = "ncap://local.plan/material/m_" + digest(topology)[7:]
    return {
        "schema": "noema.component/2",
        "id": identifier,
        "version": "1.0.0",
        "title": "Uploaded material " + material["port"]["name"],
        "summary": "Typed project material supplied for this plan.",
        "status": "draft",
        "license": "LicenseRef-ProjectLocal",
        "provenance": {"ref": material["blob_ref"]},
        "vocabulary_refs": material.get("vocabulary_refs", []),
        "interface": {"inputs": [], "outputs": [material["port"]]},
        "contract": {"pre": [], "post": [{"check_ref": "material.present"}]},
        "effects": ["read"],
        "realizations": [
            {
                "kind": "data",
                "id": "data",
                "blob_ref": material["blob_ref"],
                "media_type": material["media_type"],
                "source_revision": reference,
            }
        ],
    }


def _usable_definition(component):
    # Lifecycle events are stored separately. Pinned bytes are the immutable
    # publication, including its original published state.
    if component["status"] in {"deprecated", "withdrawn"}:
        return dict(component, status="published")
    return component


def _adapt_route(
    route, output_name, path, catalog, materials, search, stack, *, facts=(), claims=()
):
    for adapter, input_name, adapter_output in path:
        source = route[0]
        route = _supply(
            adapter,
            catalog,
            materials,
            search,
            (*stack, (source["id"], source["version"])),
            forced_inputs={input_name: (route, output_name)},
            facts=facts,
            claims=claims,
        )
        output_name = adapter_output
    return route, output_name


def _supply(
    component,
    catalog,
    materials,
    search,
    stack,
    *,
    forced_inputs=None,
    facts=(),
    claims=(),
):
    """Choose the shallowest fully supplied route; retain open input ports for handoff."""
    key = component["id"], component["version"]
    if key in stack:
        raise PlanError("interface_mismatch", f"Cyclic producer chain at {key[0]}")
    node = _expand(
        component,
        catalog,
        "root",
        tick=search.tick,
        allow_drafts=component["status"] == "draft",
        facts=facts,
    )
    component_facts = _claim_facts((*claims, *component["contract"]["pre"]))
    forced_inputs = forced_inputs or {}
    needs = []
    for p in component["interface"]["inputs"]:
        forced = forced_inputs.get(p["name"])
        if forced:
            previous_route, previous_output = forced
            source_port = next(
                item
                for item in previous_route[0]["interface"]["outputs"]
                if item["name"] == previous_output
            )
            if not compatible(source_port, p, facts=facts):
                raise MaterialMismatch(p["name"], _mismatch(source_port, p, facts=facts))
        material = None if forced else _material_for(p, materials, facts=facts)
        upstream = forced
        if material is None:
            suppliers = []
            for producer, output, conversions in _candidates(p, catalog, search, facts=facts):
                if (producer["id"], producer["version"]) in (*stack, key):
                    continue
                if any(
                    _claim_key(c) not in component_facts for c in producer["contract"]["pre"]
                ):
                    continue
                try:
                    sub = _supply(
                        producer,
                        catalog,
                        materials,
                        search,
                        (*stack, key),
                        facts=facts,
                        claims=component_facts,
                    )
                    output_name = output["name"]
                    if conversions:
                        sub, output_name = _adapt_route(
                            sub,
                            output_name,
                            conversions,
                            catalog,
                            materials,
                            search,
                            (*stack, key),
                            facts=facts,
                            claims=component_facts,
                        )
                except PlanError:
                    continue
                suppliers.append((sub, output_name, len(conversions)))
            if not suppliers:
                named = materials.get(p["name"])
                if isinstance(named, dict):
                    mismatch = _mismatch(named["port"], p, facts=facts)
                    if mismatch:
                        raise MaterialMismatch(p["name"], mismatch)
            if suppliers:
                best_cost = min(
                    (len(_open_inputs(route)), conversion_cost)
                    for route, _, conversion_cost in suppliers
                )
                suppliers = [
                    item
                    for item in suppliers
                    if (len(_open_inputs(item[0])), item[2]) == best_cost
                ]
                # Different revisions of one concept are substitutable only
                # after their contracts pass. Retain the newest usable revision.
                providers = {}
                for route, output_name, _ in suppliers:
                    c = route[0]
                    identifier = (c["id"], output_name)
                    previous = providers.get(identifier)
                    version = tuple(map(int, c["version"].split(".")))
                    if previous is None or version > previous[0]:
                        providers[identifier] = (version, route, output_name)
                if len(providers) > 1:
                    names = ", ".join(sorted(f"{i}.{n}" for i, n in providers))
                    raise PlanError("ambiguity", f"Choose a producer for {p['name']}: {names}")
                _, sub, output_name = next(iter(providers.values()))
                upstream = sub, output_name
        needs.append((p, material, upstream))
    from .semantics import bind_subjects

    subject_pairs = []
    for port, material, upstream in needs:
        source_port = None
        if material is not None:
            source_port = _material_port(material, materials)
        elif upstream:
            source_port = next(
                output
                for output in upstream[0][0]["interface"]["outputs"]
                if output["name"] == upstream[1]
            )
        if source_port is not None:
            subject_pairs.append((source_port, port))
    bind_subjects(subject_pairs, {})
    return component, node, needs


def _open_inputs(route):
    missing = []
    for port, material, upstream in route[2]:
        if material is not None:
            continue
        if upstream is None:
            missing.append(port)
        else:
            missing.extend(_open_inputs(upstream[0]))
    return missing


def _connection(source, target, source_ref, target_ref, *, facts=()):
    from .semantics import connection_witness

    return {
        "source": source,
        "target": target,
        "status": "direct",
        "witness": connection_witness(source_ref, target_ref, facts=facts),
    }


def _material_port(ref, materials):
    for item in materials.values():
        if isinstance(item, dict) and item.get("artifact_ref") == ref:
            return item.get("port")
    return None


def _freeze_route(route, catalog, goal, materials, *, facts=()):
    """A discovered chain uses the same composite representation as an authored one."""
    component, root, needs = route
    connections = []
    if not any(upstream for _, _, upstream in needs):
        root["inputs"] = {p["name"]: ref for p, ref, _ in needs if ref is not None}
        check_resource_bindings(component["interface"]["inputs"], root["inputs"])
        for port, ref, _ in needs:
            if ref is not None:
                source = _material_port(ref, materials)
                if source:
                    connections.append(
                        _connection(
                            "material:" + ref,
                            "root." + port["name"],
                            source,
                            port,
                            facts=facts,
                        )
                    )
        return root, [component] if component["status"] == "draft" else [], connections

    children, edges, boundary, material_refs = [], [], {}, {}
    effects = set()

    def visit(item):
        c, node, requirements = item
        call = f"call_{len(children)}"
        children.append(pin(c, call, node["realization_id"]))
        effects.update(c["effects"])
        for port, ref, upstream in requirements:
            target = f"{call}.{port['name']}"
            if upstream:
                sub, output = upstream
                source = visit(sub) + "." + output
                source_port = next(
                    p for p in sub[0]["interface"]["outputs"] if p["name"] == output
                )
                connections.append(
                    _connection(source, target, source_port, port, facts=facts)
                )
            else:
                name = port["name"]
                if name in boundary and (
                    ref != material_refs.get(name)
                    or boundary[name] != port
                    or port.get("resource") in {"consumable", "exclusive"}
                ):
                    name = f"{call}_{name}"
                boundary[name] = dict(port, name=name)
                if ref is not None:
                    material_refs[name] = ref
                source = f"$in.{name}"
                source_port = _material_port(ref, materials) if ref is not None else None
                if source_port:
                    connections.append(
                        _connection(
                            "material:" + ref,
                            target,
                            source_port,
                            port,
                            facts=facts,
                        )
                    )
            edges.append({"from": source, "to": target, "reason": "unify"})
        return call

    call = visit(route)
    for p in component["interface"]["outputs"]:
        name = p["name"]
        edges.append({"from": f"{call}.{name}", "to": "$out." + name, "reason": "unify"})
    topology = {"id": "planned", "kind": "composite", "children": children, "edges": edges}
    wrapper = {
        "schema": "noema.component/1",
        "id": "ncap://local.plan/goal/p_" + digest(topology)[7:],
        "version": "1.0.0",
        "title": "Goal composition",
        "summary": goal["target"][:200],
        "interface": {
            "inputs": list(boundary.values()),
            "outputs": component["interface"]["outputs"],
        },
        "contract": component["contract"],
        "effects": sorted(effects),
        "status": "draft",
        "license": "LicenseRef-ProjectLocal",
        "provenance": {"ref": digest(goal)},
        "realizations": [topology],
    }
    # A submitted draft is kept project-local even when its inputs require
    # additional producers. Pass it to the checker only in this project.
    roots = dict(catalog)
    draft_definitions = {}

    def collect_drafts(item):
        current, _, requirements = item
        if current["status"] == "draft":
            draft_definitions[current["id"], current["version"]] = current
            roots[current["id"], current["version"]] = current
        for _, _, upstream in requirements:
            if upstream:
                collect_drafts(upstream[0])

    collect_drafts(route)
    if component["status"] == "draft":
        roots[component["id"], component["version"]] = component
        draft_definitions[component["id"], component["version"]] = component
    root = _expand(wrapper, roots, "root", allow_drafts=True)
    check_resource_bindings(boundary.values(), material_refs)
    root["inputs"] = material_refs
    return root, [wrapper, *draft_definitions.values()], connections


def _join_choices(goal, catalog, search):
    """Compose distinct output producers under one checked export boundary."""
    if len(goal["outputs"]) <= 1:
        return
    alternatives = []
    for output in goal["outputs"]:
        producers = list(_candidates(output, catalog))
        if not producers:
            return
        alternatives.append(producers)
    for selected in product(*alternatives):
        search.tick()
        children = {}
        edges = []
        inputs = {}
        effects = set()
        pre = {}
        post = {}
        for need, (child, output, conversions) in zip(goal["outputs"], selected, strict=True):
            if conversions:
                # A joined root receives converted values through ordinary bound calls.
                return
            key = child["id"], child["version"]
            if key not in children:
                call_id = "produce_" + str(len(children))
                children[key] = pin(child, call_id)
                effects.update(child["effects"])
                pre.update((_claim_key(p), p) for p in child["contract"]["pre"])
                for p in child["interface"]["inputs"]:
                    name = p["name"]
                    if name in inputs and (
                        inputs[name] != p or p.get("resource") in {"consumable", "exclusive"}
                    ):
                        name = call_id + "_" + name
                    inputs[name] = dict(p, name=name)
                    edges.append(
                        {"from": "$in." + name, "to": call_id + "." + p["name"], "reason": "unify"}
                    )
            call_id = children[key]["call_id"]
            source = call_id + "." + output["name"]
            edges.append({"from": source, "to": "$out." + need["name"], "reason": "unify"})
            for claim in child["contract"]["post"]:
                for signature in _transport([claim], {output["name"]: need["name"]}):
                    post[signature] = claim
        if len(children) <= 1:
            continue
        topology = {
            "id": "join",
            "kind": "composite",
            "children": list(children.values()),
            "edges": edges,
        }
        # Keep only requested claims on the exported ports. Child-only claims
        # do not become target obligations simply because the child is used.
        claims = [
            {
                "check_ref": a["check_ref"],
                **({"parameters": a["parameters"]} if "parameters" in a else {}),
            }
            for a in goal["acceptance"]
        ]
        if any(_claim_key(c) not in post for c in claims):
            continue
        yield {
            "schema": "noema.component/1",
            "id": "ncap://local.plan/goal/j_" + digest(topology)[7:],
            "version": "1.0.0",
            "title": "Goal outputs",
            "summary": goal["target"][:200],
            "status": "draft",
            "interface": {"inputs": list(inputs.values()), "outputs": goal["outputs"]},
            "contract": {"pre": list(pre.values()), "post": claims},
            "effects": sorted(effects),
            "provenance": {"ref": digest(goal)},
            "license": "LicenseRef-ProjectLocal",
            "realizations": [topology],
        }


def plan(
    goal,
    catalog,
    materials=None,
    *,
    component=None,
    budget=None,
    methods=(),
    category_hints=(),
    semantic_facts=(),
):
    """Return the best checked root and actionable gaps in a single snapshot."""
    validate("goal", goal)
    for port in goal["outputs"]:
        extent = _interval(port)
        if extent is not None and extent[0] > extent[1]:
            return {
                "root": None,
                "definitions": [],
                "status": "refuted",
                "level": "realizable",
                "stop_reason": "scope_exhausted",
                "gaps": [
                    {
                        "kind": "spec_conflict",
                        "detail": f"Goal output {port['name']} has an empty interval",
                    }
                ],
            }
    _by_name(goal["outputs"], "name")
    materials = materials or {}
    semantic_facts = (*semantic_facts, *goal.get("constraints", []))
    search = _Budget(budget or {})
    catalog = dict(catalog)
    for material in materials.values():
        if isinstance(material, dict):
            source = _material_source(material)
            if source:
                catalog[source["id"], source["version"]] = source
    if component is not None and component["status"] != "draft":
        registered = catalog.get((component["id"], component["version"]))
        if registered is None or registered["status"] == "withdrawn":
            return {
                "root": None,
                "definitions": [],
                "status": "blocked",
                "stop_reason": "scope_exhausted",
                "level": "realizable",
                "gaps": [{"kind": "environment", "detail": "Root version unavailable"}],
            }
        published = _usable_definition(registered)
        if digest(_usable_definition(component)) != digest(published):
            raise PlanError("interface_mismatch", "Root descriptor differs from the pinned version")
        component = published
    subgoals = []
    wanted = {_claim_key(a) for a in goal["acceptance"]}
    for method in methods:
        pattern = method["goal_pattern"]
        if all(
            any(
                compatible(port, need, facts=semantic_facts) for port in pattern["outputs"]
            )
            for need in goal["outputs"]
        ):
            if wanted <= {_claim_key(a) for a in pattern["acceptance"]}:
                subgoals.extend(item["goal"] for item in method["subgoals"])

    def preference(c):
        relevant = {_claim_key(p) for p in c["contract"]["post"]}
        for i, subgoal in enumerate(subgoals):
            if all(
                any(compatible(p, need, facts=semantic_facts) for p in c["interface"]["outputs"])
                for need in subgoal["outputs"]
            ):
                if {_claim_key(p) for p in subgoal["acceptance"]} <= relevant:
                    return i
        return len(subgoals)

    if subgoals:
        catalog = dict(sorted(catalog.items(), key=lambda entry: preference(entry[1])))
    choices = (
        [component]
        if component is not None
        else [c for c in catalog.values() if c["status"] == "published"]
    )
    # Prefer a reusable whole with a matching output over an intermediate
    # that happens to produce the same type.
    choices.sort(
        key=lambda c: (
            not any(r["kind"] == "composite" for r in c["realizations"]),
            bool(category_hints) and c["id"].split("/")[-2] not in category_hints,
            preference(c),
            c["id"],
            tuple(-int(n) for n in c["version"].split(".")),
        )
    )
    if component is None and len(goal["outputs"]) > 1:
        choices = chain(choices, _join_choices(goal, catalog, search))
    best = None
    failures = []
    rejections = []
    limited = False
    try:
        for c in choices:
            search.tick()
            if component is None and not all(
                any(compatible(p, need, facts=semantic_facts) for p in c["interface"]["outputs"])
                for need in goal["outputs"]
            ):
                continue
            try:
                _supports(c, goal, facts=semantic_facts)
                route = _supply(
                    c,
                    catalog,
                    materials,
                    search,
                    (),
                    facts=semantic_facts,
                    claims=goal.get("constraints", []),
                )
                missing = _open_inputs(route)
                root, definitions, connections = _freeze_route(
                    route, catalog, goal, materials, facts=semantic_facts
                )
                for required in goal["outputs"]:
                    output = next(
                        p
                        for p in c["interface"]["outputs"]
                        if compatible(p, required, facts=semantic_facts)
                    )
                    connections.append(
                        _connection(
                            "root." + output["name"],
                            "goal." + required["name"],
                            output,
                            required,
                            facts=semantic_facts,
                        )
                    )
            except PlanError as e:
                failures.append(e)
                if (
                    component is None
                    and isinstance(e, MaterialMismatch)
                    and c["status"] == "published"
                    and any(item["kind"] == "composite" for item in c["realizations"])
                ):
                    rejections.append(
                        {
                            "component_ref": digest(c),
                            "kind": e.kind,
                            "port": e.port,
                            "detail": e.detail,
                        }
                    )
                continue
            if best is None or len(missing) < len(best[2]):
                best = root, definitions, missing, connections
            if not missing:
                break
    except _BudgetReached:
        limited = True

    if limited and best is None:
        return {
            "root": None,
            "status": "unknown",
            "level": "realizable",
            "stop_reason": "budget_exhausted",
            "definitions": [],
            "gaps": [{"kind": "budget_shortfall", "detail": "Search budget exhausted"}],
        }
    if best is None:
        e = (
            failures[0]
            if failures
            else PlanError("missing_capability", "No producer covers the goal outputs")
        )
        gaps = [{"kind": e.kind, "detail": e.detail}]
        for subgoal in subgoals:
            if any(not any(_candidates(need, catalog)) for need in subgoal["outputs"]):
                gaps.append(
                    {
                        "kind": "missing_capability",
                        "detail": subgoal["target"],
                        "fulfillment": "subgoal",
                        "subgoal": subgoal,
                    }
                )
        return {
            "root": None,
            "status": "blocked",
            "level": "realizable",
            "definitions": [],
            "stop_reason": "scope_exhausted",
            "gaps": gaps,
        }
    root, definitions, missing, connections = best
    gaps = [
        {
            "kind": "missing_material",
            "port": p["name"],
            "detail": f"Supply {p['type']} for {p['name']}",
            "fulfillment": "handoff",
        }
        for p in missing
    ]
    result = {
        "root": root,
        "definitions": definitions,
        "status": "partial" if gaps else "planned",
        "stop_reason": "missing_information" if gaps else "witness_found",
        "level": "realizable" if gaps else "bindable",
        "gaps": gaps,
        "connections": connections,
    }
    if gaps and rejections:
        result["alternative_rejections"] = rejections
    return result
