"""Construct and persist a checked plan and its scoped, budgeted report."""

from .discovery import card
from .store import Problem, digest, encode

DEFAULT_BUDGET = {"wall_ms": 30000, "expansions": 10000}


def planning_materials(store, refs):
    result = {}
    for ref in refs:
        material = store.get(ref)
        if not isinstance(material, dict) or material.get("kind") != "material":
            raise ValueError("Expected a typed material returned by submit")
        name = material["port"]["name"]
        if name in result:
            raise ValueError(f"Two materials use input name {name}")
        result[name] = {
            "artifact_ref": ref,
            "port": material["port"],
            "blob_ref": material["blob_ref"],
            "media_type": material["media_type"],
            "vocabulary_refs": material.get("vocabulary_refs", []),
        }
    return result


def _replace(store, root, node_id, replacement):
    """Copy only the ancestor path to a project-local component graph."""
    from copy import deepcopy
    from .composition import pin

    path = node_id.split("/")
    if path[0] == "root":
        path = path[1:]

    def rebuild(node, parts):
        if not parts:
            store.put(replacement)
            return replacement
        doc = deepcopy(store.get(node["component_ref"]))
        impl = next(r for r in doc["realizations"] if r["id"] == node["realization_id"])
        child = next((ch for ch in node["children"] if ch["call_id"] == parts[0]), None)
        if not child:
            raise ValueError(f"No such child call {node_id}")
        new_child = rebuild(child, parts[1:])
        impl["children"] = [
            pin(new_child, child["call_id"]) if p["call_id"] == child["call_id"] else p
            for p in impl["children"]
        ]
        doc["status"] = "draft"
        # Unique concept for a project-local replacement, even if the published version is also used.
        doc["id"] = "ncap://project.local/edit/c_" + digest(impl)[7:27]
        doc["realizations"] = [impl]
        for key in ("interface_digest", "contract_digest", "children_digest"):
            doc.pop(key, None)
        store.put(doc)
        return doc

    return rebuild(root, path)


def planning_report(store, payload, options, *, qualification_realization=None):
    from . import semantics

    request = dict(payload)
    parent_ref = payload.get("report_ref")
    if parent_ref:
        row = store.db.execute("SELECT request FROM planning WHERE ref=?", (parent_ref,)).fetchone()
        if not row:
            raise Problem("reference_unavailable", "Unknown planning report")
        request = store.get(row[0])
        payload = dict(
            payload,
            registry_key=request.get("registry_key"),
            vocabulary_refs=request.get("vocabulary_refs", []),
            package_refs=request.get("package_refs", []),
        )
    snapshot = request.get("registry_key") or store.snapshot()
    refs = set(request.get("vocabulary_refs", []))
    refs.update(request.get("package_refs", []))
    refs.update(request.get("goal", {}).get("vocabulary_refs", []))
    if request.get("component"):
        refs.update(request["component"].get("vocabulary_refs", []))
    if parent_ref and payload.get("delta"):
        delta = payload["delta"]
        if delta.get("op") == "provide_material":
            supplied = store.get(delta["material_ref"])
            refs.update(supplied.get("vocabulary_refs", []))
        if delta.get("op") == "replace_subgraph":
            refs.update(delta["component"].get("vocabulary_refs", []))
    for artifact_ref in request.get("material_refs", []):
        material = store.get(artifact_ref)
        refs.update(material.get("vocabulary_refs", []))
    request["vocabulary_refs"] = sorted(refs)
    payload = dict(payload)
    payload["vocabulary_refs"] = request["vocabulary_refs"]
    with semantics.use(store, snapshot, request["vocabulary_refs"]):
        return _report_scoped(store, payload, options, qualification_realization)


def _report_scoped(store, payload, options, qualification_realization):
    from .planner import plan

    parent_ref = payload.get("report_ref")
    local_components = []
    if parent_ref:
        old_report = store.get(parent_ref)
        row = store.db.execute("SELECT request FROM planning WHERE ref=?", (parent_ref,)).fetchone()
        if not row:
            raise Problem("reference_unavailable", "Unknown planning report")
        request = store.get(row[0])
        if "exploratory" in payload:
            request["exploratory"] = payload["exploratory"]
        delta = payload["delta"]
        if delta["op"] == "more_search":
            prior = request.get("budget", DEFAULT_BUDGET)
            request["budget"] = {k: prior[k] + v for k, v in delta["additional_budget"].items()}
        elif delta["op"] == "provide_material":
            if not any(g["gap_ref"] == delta["gap_ref"] for g in old_report["gaps"]):
                raise ValueError("Gap is outside this report")
            request.setdefault("material_refs", []).append(delta["material_ref"])
        else:
            if "plan_ref" not in old_report:
                raise ValueError("No existing component graph to edit")
            old_plan = store.get(old_report["plan_ref"])
            new = delta["component"]
            request["component"] = _replace(store, old_plan["root"], delta["node_id"], new)

            def collect(c):
                for impl in c["realizations"]:
                    for child in impl.get("children", []):
                        doc = store.get(child["digest"])
                        if doc["status"] == "draft" and doc not in local_components:
                            local_components.append(doc)
                            collect(doc)

            collect(request["component"])
            request["_locals"] = local_components
        request["vocabulary_refs"] = sorted(
            set(request.get("vocabulary_refs", [])) | set(payload.get("vocabulary_refs", []))
        )
    else:
        request = dict(payload)
        request["vocabulary_refs"] = sorted(
            set(request.get("vocabulary_refs", []))
            | set(request.get("package_refs", []))
            | set(request.get("goal", {}).get("vocabulary_refs", []))
        )
    budget = request.get("budget", DEFAULT_BUDGET)
    snapshot = request.setdefault("registry_key", store.snapshot())
    from . import semantics

    goal = dict(request["goal"])
    with semantics.use(store, snapshot, request.get("vocabulary_refs", [])):
        goal["vocabulary_refs"] = semantics.pin_ports(goal["outputs"], goal.get("vocabulary_refs"))
    request["vocabulary_refs"] = sorted(
        set(request.get("vocabulary_refs", [])) | set(goal["vocabulary_refs"])
    )
    request["goal"] = goal
    goal_ref = store.record_goal(goal)
    if not store.active_goal(goal_ref):
        raise Problem("goal_changed", "Planning is closed for the previous Goal")
    catalog = store.catalog(snapshot)
    for c in request.get("_locals", []):
        catalog[c["id"], c["version"]] = c
    materials = planning_materials(store, request.get("material_refs", []))
    for material in materials.values():
        semantics.pin_ports([material["port"]], material.get("vocabulary_refs", []), material=True)
    known_methods = store.get(snapshot)["methods"]
    method_refs = request.get("method_refs", known_methods)
    if set(method_refs) - set(known_methods):
        raise Problem("reference_unavailable", "Method is outside the library snapshot")
    from .callgraph import walk as execution_nodes
    from .qualification_planning import assess_call, required_claims

    purpose = "normal"
    if qualification_realization is not None:
        purpose = "qualification"
    elif request.get("exploratory"):
        purpose = "exploratory"
    arguments = {
        "component": request.get("component"),
        "budget": budget,
        "methods": [store.get(ref) for ref in method_refs],
        "category_hints": request.get("category_hints", []),
        "chosen": qualification_realization,
    }
    seq = store.get(snapshot)["governance_seq"]
    decisions = {}

    def assess(component, realization, inputs, pending, root_goal):
        if component["status"] == "draft":
            return {"status": "unqualified"}, inputs, {}
        ref = digest(component)
        key = (ref, realization, tuple(sorted(inputs.items())), tuple(sorted(pending)), root_goal)
        if key not in decisions:
            claims = required_claims(component, goal["acceptance"] if root_goal else ())
            decisions[key] = assess_call(
                store, ref, realization, claims, inputs, pending=pending, seq=seq
            )
        return decisions[key]

    if purpose == "qualification":
        outcome = plan(goal, catalog, materials, **arguments)
    else:
        outcome = plan(goal, catalog, materials, assess=assess, **arguments)
        # Exploration may use a complete unqualified route when the admitted one
        # would discard supplied inputs and wait for another material.
        retry_partial = purpose == "exploratory" and outcome["status"] == "partial"
        if retry_partial or outcome["status"] == "blocked":
            alternative = plan(
                goal, catalog, materials, assess=assess, allow_unqualified=True, **arguments
            )
            if not retry_partial or (
                alternative.get("root") and len(alternative["gaps"]) < len(outcome["gaps"])
            ):
                outcome = alternative
        if outcome.get("root"):
            for path, node in execution_nodes(outcome["root"]):
                support = node.pop("qualification_gap", None)
                if support is None:
                    continue
                outcome["gaps"].append(
                    {
                        "kind": "guarantee_shortfall",
                        "fulfillment": "subgoal",
                        "detail": f"{path}: {node['id']}#{node['realization_id']} lacks matching qualification",
                        "component_ref": node["component_ref"],
                        "realization_id": node["realization_id"],
                        "eligibility": support,
                    }
                )
                outcome["status"] = "partial" if purpose == "exploratory" else "blocked"
                outcome["level"] = "bindable"
                outcome["stop_reason"] = "missing_information"
    for definition in outcome.get("definitions", []):
        store.put(definition)
    root = outcome.get("root")
    plan_vocabulary_refs = set(request.get("vocabulary_refs", []))
    if root:

        def collect_vocabulary_refs(node):
            component_definition = store.get(node["component_ref"])
            plan_vocabulary_refs.update(component_definition.get("vocabulary_refs", []))
            for child in node.get("children", []):
                collect_vocabulary_refs(child)

        collect_vocabulary_refs(root)
    stop = outcome["stop_reason"]
    scope = {
        "registry_key": snapshot,
        "semantics_ref": store.put(
            {
                "registry_key": snapshot,
                "vocabulary_refs": sorted(plan_vocabulary_refs),
                "rules_ref": semantics.rules_ref(store),
            }
        ),
        "bounds_ref": store.put(budget),
        "depth_bound": outcome.get("depth_bound", budget["expansions"]),
        "fragment": "typed_component",
        "stop_reason": stop,
        "search_state": "complete" if stop == "scope_exhausted" else "incomplete",
    }
    gaps = []
    for item in outcome["gaps"]:
        kind, detail = item["kind"], item["detail"]
        action = {
            "missing_material": "provide_material",
            "missing_capability": "register_component",
            "ambiguity": "resolve_ambiguity",
            "guarantee_shortfall": "provide_evidence",
            "interface_mismatch": "propose_subgoal",
            "spec_conflict": "change_goal",
            "budget_shortfall": "more_search",
            "environment": "repair_environment",
        }[kind]
        gaps.append(
            {
                "kind": kind,
                "detail": detail,
                "owner": "external_ai",
                "gap_ref": store.put({"goal_ref": goal_ref, "scope": scope, "gap": item}),
                "witness_ref": store.put(item),
                "next_action": action,
                "fulfillment": item.get("fulfillment", "subgoal"),
            }
        )
    report = {
        "goal_ref": goal_ref,
        "purpose": purpose,
        "scope": scope,
        "level": outcome["level"],
        "status": outcome["status"],
        "gaps": gaps,
        "cards": [],
        "confirmed_steps": [],
        "more_details": True,
        "next_actions": list(dict.fromkeys(g["next_action"] for g in gaps)),
    }
    if outcome.get("alternative_rejections"):
        report["alternative_rejections"] = outcome["alternative_rejections"]
    if parent_ref:
        report["parent_report_ref"] = parent_ref
    if root:
        report["plan_ref"] = store.put(
            {
                "root": root,
                "purpose": purpose,
                "project_material_refs": request.get("material_refs", []),
                "goal_ref": goal_ref,
                "registry_key": snapshot,
                "semantics_ref": scope["semantics_ref"],
                "definitions": outcome.get("definitions", []),
                "vocabulary_refs": sorted(plan_vocabulary_refs),
            }
        )
        if store.status(root["id"], root["version"]) == "published" and options.get("max_cards", 3):
            report["cards"].append(
                card(store, store.get(root["component_ref"]), "Matches the requested output")
            )
        if report["status"] in {"planned", "partial"}:
            report["next_actions"].append("plan.freeze")
    if outcome.get("connections"):
        report["connections"] = outcome["connections"]
    if gaps:
        report["witness_ref"] = gaps[0]["witness_ref"]
    report_ref = store.put(report)
    store.db.execute(
        "INSERT OR REPLACE INTO planning VALUES(?,?)", (report_ref, store.put(request))
    )
    store.recent("report", report_ref)
    result = dict(report, report_ref=report_ref)
    budget_bytes = options.get("default_report_budget", 4096)
    if len(encode(result)) > budget_bytes:
        result.pop("alternative_rejections", None)
    if len(encode(result)) > budget_bytes:
        result.pop("connections", None)
        result["more_details"] = True
    if len(encode(result)) > budget_bytes:
        result = dict(
            result, cards=[], confirmed_steps=[], gaps=result["gaps"][:1], more_details=True
        )
        if len(encode(result)) > budget_bytes:
            raise Problem(
                "invalid_request",
                "Report budget is smaller than its required status and references",
                "/options/default_report_budget",
            )
    return result
