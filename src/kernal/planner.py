"""Typed, bounded search and checking for a local Component library."""

from __future__ import annotations

import time
from itertools import chain, product

from .contracts import validate
from .evidence import predicate_key
from .store import digest
from .composition import (
    MaterialMismatch,
    PlanError,
    by_name,
    check_resource_bindings,
    claim_facts,

    compatible,
    expand,
    interval,
    port_mismatch,
    pin,
    published_definition,
    subject_bindings,
    supports,
    transport_claims,
)


def _route_output(route, output_name):
    from .semantics import bound_port

    component, _, _, bindings, _ = route
    port = next(p for p in component["interface"]["outputs"] if p["name"] == output_name)
    return bound_port(port, bindings)


class _BudgetReached(Exception):
    pass


class _Budget:
    def __init__(self, budget, assess=None, allow_unqualified=False):
        self.assess = assess
        self.allow_unqualified = allow_unqualified
        self.material_sources = {}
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
    queue = [(source, (), tuple(facts))]
    visited = {
        (
            _port_state(source),
            frozenset(step[0]["id"] for step in ()),
            frozenset(claim_facts(facts)),
        )
    }
    solutions = []
    shortest = None
    while queue:
        current, path, established = queue.pop(0)
        if shortest is not None and len(path) >= shortest:
            continue
        for component in catalog.values():
            if component["status"] != "published" or not component.get("conversion", False):
                continue
            if any(step[0]["id"] == component["id"] for step in path):
                continue
            inputs = component["interface"]["inputs"]
            outputs = component["interface"]["outputs"]
            if not claim_facts(component["contract"]["pre"]) <= claim_facts(established):
                continue
            for input_port in inputs:
                search.tick()
                if not compatible(current, input_port, facts=established):
                    continue
                try:
                    bindings = subject_bindings([(current, input_port)])
                except PlanError:
                    continue
                for output_port in outputs:
                    search.tick()
                    next_path = path + ((component, input_port["name"], output_port["name"]),)
                    from .semantics import bound_port

                    effective_output = bound_port(output_port, bindings)
                    next_facts = (*established, *component["contract"]["post"])
                    if compatible(effective_output, target, facts=next_facts):
                        shortest = len(next_path)
                        solutions.append(next_path)
                    elif shortest is None:
                        key = (
                            _port_state(effective_output),
                            frozenset(step[0]["id"] for step in next_path),
                            frozenset(claim_facts(next_facts)),
                        )
                        if key not in visited:
                            visited.add(key)
                            queue.append((effective_output, next_path, next_facts))
        # Layered traversal keeps path length monotonic despite the list queue.
    unique = {}
    for path in solutions:
        signature = tuple((step[0]["id"], step[0]["version"], step[1], step[2]) for step in path)
        unique[signature] = path
    return tuple(unique.values())


def _candidates(port, catalog, search=None, *, facts=()):
    """Yield producers and their shortest approved conversion path to a required port."""
    for c in catalog.values():
        if c["status"] == "published" or (
            c["status"] == "draft" and c["id"].startswith("ncap://local.plan/material/")
        ):
            for p in c["interface"]["outputs"]:
                if search is not None:
                    search.tick()
                output_facts = (*facts, *c["contract"]["post"])
                if compatible(p, port, facts=output_facts):
                    yield c, p, ()
                elif search is not None:
                    paths = _conversion_paths(p, port, catalog, search, facts=output_facts)
                    for path in paths:
                        yield c, p, path


def _material_for(port, materials, *, facts=()):
    matches = {}
    for key, material in materials.items():
        if isinstance(material, str):
            if key == port["name"]:
                matches[key] = material
        else:
            mismatch = port_mismatch(material["port"], port, facts=facts)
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
        "schema": "noema.component/3",
        "id": identifier,
        "version": "1.0.0",
        "title": "Uploaded material " + material["port"]["name"],
        "summary": "Typed project material supplied for this plan.",
        "status": "draft",
        "license": "LicenseRef-ProjectLocal",
        "provenance": {"ref": material["blob_ref"]},
        "vocabulary_refs": material.get("vocabulary_refs", []),
        "interface": {"inputs": [], "outputs": [material["port"]]},
        "contract": {"pre": [], "post": [{"check_ref": "urn:noema:check:material.present"}]},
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


def _adapt_route(
    route, output_name, path, catalog, materials, search, stack, *, facts=(), claims=()
):
    established = (*facts, *claims)
    for adapter, input_name, adapter_output in path:
        source = route[0]
        route = _supply(
            adapter,
            catalog,
            materials,
            search,
            (*stack, (source["id"], source["version"])),
            forced_inputs={input_name: (route, output_name)},
            facts=established,
            claims=established,
        )
        output_name = adapter_output
        established = (*established, *adapter["contract"]["post"])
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
    boundary_only=False,
    chosen=None,
    generated_root=False,
):
    """Choose the shallowest fully supplied route; retain open input ports for handoff."""
    key = component["id"], component["version"]
    if key in stack:
        raise PlanError("interface_mismatch", f"Cyclic producer chain at {key[0]}")
    component_facts = claim_facts((*claims, *component["contract"]["pre"]))
    forced_inputs = forced_inputs or {}
    needs = []
    for p in component["interface"]["inputs"]:
        forced = forced_inputs.get(p["name"])
        if forced:
            previous_route, previous_output = forced
            source_port = _route_output(previous_route, previous_output)
            if not compatible(source_port, p, facts=facts):
                raise MaterialMismatch(p["name"], port_mismatch(source_port, p, facts=facts))
        material = None if forced else _material_for(p, materials, facts=facts)
        upstream = forced
        if material is None and boundary_only:
            named = materials.get(p["name"])
            if isinstance(named, dict):
                mismatch = port_mismatch(named["port"], p, facts=facts)
                if mismatch:
                    raise MaterialMismatch(p["name"], mismatch)
        if material is None and not boundary_only:
            suppliers = []
            for producer, output, conversion_path in _candidates(p, catalog, search, facts=facts):
                if (producer["id"], producer["version"]) in (*stack, key):
                    continue
                if any(predicate_key(c) not in component_facts for c in producer["contract"]["pre"]):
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
                    if conversion_path:
                        sub, output_name = _adapt_route(
                            sub,
                            output_name,
                            conversion_path,
                            catalog,
                            materials,
                            search,
                            (*stack, key),
                            facts=facts,
                            claims=(*claims, *producer["contract"]["post"]),
                        )
                except PlanError:
                    continue
                suppliers.append(
                    (
                        sub,
                        output_name,
                        len(conversion_path),
                        producer["id"],
                        tuple(step[0]["id"] for step in conversion_path),
                    )
                )
            if not suppliers:
                named = materials.get(p["name"])
                if isinstance(named, dict):
                    mismatch = port_mismatch(named["port"], p, facts=facts)
                    if mismatch:
                        raise MaterialMismatch(p["name"], mismatch)
            named = materials.get(p["name"])
            if isinstance(named, dict):
                mismatch = port_mismatch(named["port"], p, facts=facts)
                if mismatch:
                    named_source = _material_source(named)
                    named_routes = [
                        item for item in suppliers if named_source and item[3] == named_source["id"]
                    ]
                    if not named_routes:
                        raise MaterialMismatch(p["name"], mismatch)
                    suppliers = named_routes
            if suppliers:
                best_cost = min(
                    (
                        len(_open_inputs(route)),
                        conversion_cost,
                        not any(
                            realization["kind"] == "composite"
                            for realization in route[0]["realizations"]
                        ),
                    )
                    for route, _, conversion_cost, _, _ in suppliers
                )
                suppliers = [
                    item
                    for item in suppliers
                    if (
                        len(_open_inputs(item[0])),
                        item[2],
                        not any(
                            realization["kind"] == "composite"
                            for realization in item[0][0]["realizations"]
                        ),
                    )
                    == best_cost
                ]
                # Different revisions of one concept are substitutable only
                # after their contracts pass. Retain the newest usable revision.
                providers = {}
                for route, output_name, _, producer_id, conversion_ids in suppliers:
                    c = route[0]
                    identifier = (producer_id, output_name, conversion_ids)
                    previous = providers.get(identifier)
                    version = tuple(map(int, c["version"].split(".")))
                    if previous is None or version > previous[0]:
                        providers[identifier] = (version, route, output_name)
                if len(providers) > 1:
                    names = ", ".join(sorted(f"{i}.{n} via {path}" for i, n, path in providers))
                    raise PlanError("ambiguity", f"Choose a producer for {p['name']}: {names}")
                _, sub, output_name = next(iter(providers.values()))
                upstream = sub, output_name
        needs.append((p, material, upstream))
    subject_pairs = []
    for port, material, upstream in needs:
        source_port = None
        if material is not None:
            source_port = _material_port(material, materials)
        elif upstream:
            source_port = _route_output(upstream[0], upstream[1])
        if source_port is not None:
            subject_pairs.append((source_port, port))
    bindings = subject_bindings(subject_pairs)
    inputs, pending = {}, set()
    for port, ref, upstream in needs:
        name = port["name"]
        if ref is not None:
            inputs[name] = ref
        elif upstream:
            producer, output = upstream
            if output in producer[4]:
                inputs[name] = producer[4][output]
        else:
            pending.add(name)
    generated_material = id(component) in search.material_sources
    node, outputs = expand(
        component,
        catalog,
        "root",
        chosen=chosen,
        tick=search.tick,
        allow_drafts=component["status"] == "draft",
        facts=facts,
        assess=search.assess,
        generated=generated_root or generated_material,
        inputs=inputs,
        pending=pending,
        allow_unqualified=search.allow_unqualified,
        root_goal=not stack,
    )
    if generated_material:
        outputs = {
            component["interface"]["outputs"][0]["name"]: search.material_sources[id(component)]
        }
    return component, node, needs, bindings, outputs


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


def _freeze_route(route, catalog, goal, materials, *, facts=(), vocabulary_refs=()):
    """A discovered chain uses the same composite representation as an authored one."""
    component, root, needs, bindings, _ = route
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
    selected_nodes = {}
    effects = set()

    def visit(item):
        c, node, requirements, _, _ = item
        call = f"call_{len(children)}"
        children.append(pin(c, call, node["realization_id"]))
        selected_nodes[call] = dict(node, call_id=call)
        effects.update(c["effects"])
        for port, ref, upstream in requirements:
            target = f"{call}.{port['name']}"
            if upstream:
                sub, output = upstream
                source = visit(sub) + "." + output
                source_port = _route_output(sub, output)
                connections.append(
                    _connection(
                        source,
                        target,
                        source_port,
                        port,
                        facts=(*facts, *sub[0]["contract"]["post"]),
                    )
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
        "schema": "noema.component/3",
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
        "vocabulary_refs": sorted(set(vocabulary_refs)),
        "realizations": [topology],
    }
    # A submitted draft is kept project-local even when its inputs require
    # additional producers. Pass it to the checker only in this project.
    roots = dict(catalog)
    draft_definitions = {}

    def collect_drafts(item):
        current, _, requirements, _, _ = item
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
    root, _ = expand(wrapper, roots, "root", allow_drafts=True)
    root["generated"] = True
    # Keep each actual selected realization, including nested alternatives.
    root["children"] = [selected_nodes[child["call_id"]] for child in root["children"]]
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
                pre.update((predicate_key(p), p) for p in child["contract"]["pre"])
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
                for signature in transport_claims([claim], {output["name"]: need["name"]}):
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
        if any(predicate_key(c) not in post for c in claims):
            continue
        yield {
            "schema": "noema.component/3",
            "id": "ncap://local.plan/goal/j_" + digest(topology)[7:],
            "version": "1.0.0",
            "title": "Goal outputs",
            "summary": goal["target"][:200],
            "status": "draft",
            "interface": {"inputs": list(inputs.values()), "outputs": goal["outputs"]},
            "contract": {"pre": list(pre.values()), "post": claims},
            "effects": sorted(effects),
            "provenance": {"ref": digest(goal)},
            "vocabulary_refs": sorted(
                {
                    ref
                    for child in {item["id"]: item for item, _, _ in selected}.values()
                    for ref in child.get("vocabulary_refs", [])
                }
            ),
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
    chosen=None,
    assess=None,
    allow_unqualified=False,
    excluded_component_refs=(),
):
    """Return the best checked root and actionable gaps in a single snapshot."""
    validate("goal", goal)
    for port in goal["outputs"]:
        extent = interval(port)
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
    by_name(goal["outputs"], "name")
    materials = materials or {}
    semantic_facts = tuple(semantic_facts)
    search = _Budget(budget or {}, assess, allow_unqualified)
    excluded_component_refs = set(excluded_component_refs)
    catalog = {
        key: entry
        for key, entry in catalog.items()
        if not excluded_component_refs
        or digest(published_definition(entry)) not in excluded_component_refs
    }
    material_sources = search.material_sources
    for material in materials.values():
        if isinstance(material, dict):
            source = _material_source(material)
            if source:
                catalog[source["id"], source["version"]] = source
                material_sources[id(source)] = material["artifact_ref"]
    if (
        component is not None
        and excluded_component_refs
        and digest(published_definition(component)) in excluded_component_refs
    ):
        raise PlanError("environment", "The supplied root is excluded from this search")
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
        published = published_definition(registered)
        if digest(published_definition(component)) != digest(published):
            raise PlanError("interface_mismatch", "Root descriptor differs from the pinned version")
        component = published
    subgoals = []
    wanted = {predicate_key(a) for a in goal["acceptance"]}
    for method in methods:
        pattern = method["goal_pattern"]
        if all(
            any(compatible(port, need, facts=semantic_facts) for port in pattern["outputs"])
            for need in goal["outputs"]
        ):
            if wanted <= {predicate_key(a) for a in pattern["acceptance"]}:
                subgoals.extend(item["goal"] for item in method["subgoals"])

    def preference(c):
        relevant = {predicate_key(p) for p in c["contract"]["post"]}
        for i, subgoal in enumerate(subgoals):
            if all(
                any(compatible(p, need, facts=semantic_facts) for p in c["interface"]["outputs"])
                for need in subgoal["outputs"]
            ):
                if {predicate_key(p) for p in subgoal["acceptance"]} <= relevant:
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
    def category_preference(component):
        if not category_hints:
            return False
        from .vocabulary import category_matches
        from .semantics import current

        categories = component.get("categories", [])
        context = current()
        if context:
            return not category_matches(context.context, categories, category_hints)
        return not set(categories).intersection(category_hints)

    choices.sort(
        key=lambda c: (
            not any(r["kind"] == "composite" for r in c["realizations"]),
            category_preference(c),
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
                any(
                    compatible(p, need, facts=(*semantic_facts, *c["contract"]["post"]))
                    for p in c["interface"]["outputs"]
                )
                for need in goal["outputs"]
            ):
                continue
            try:
                assignment = supports(c, goal, facts=semantic_facts, tick=search.tick)
                route = _supply(
                    c,
                    catalog,
                    materials,
                    search,
                    (),
                    facts=semantic_facts,
                    claims=goal.get("constraints", []),
                    boundary_only=component is not None,
                    chosen=chosen,
                    generated_root=(component is None and c["status"] == "draft"),
                )
                missing = _open_inputs(route)
                root, definitions, connections = _freeze_route(
                    route,
                    catalog,
                    goal,
                    materials,
                    facts=semantic_facts,
                    vocabulary_refs=(
                        *goal.get("vocabulary_refs", []),
                        *c.get("vocabulary_refs", []),
                        *(
                            ref
                            for item in materials.values()
                            if isinstance(item, dict)
                            for ref in item.get("vocabulary_refs", [])
                        ),
                    ),
                )
                root["goal_outputs"] = assignment
                outputs = by_name(c["interface"]["outputs"], "name")
                for required in goal["outputs"]:
                    output = outputs[assignment[required["name"]]]
                    connections.append(
                        _connection(
                            "root." + output["name"],
                            "goal." + required["name"],
                            output,
                            required,
                            facts=(*semantic_facts, *c["contract"]["post"]),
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
