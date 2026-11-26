"""Dispatch one request from the local CLI or MCP transport."""

from __future__ import annotations

import base64
from contextlib import nullcontext
import json
import mimetypes
import os
from pathlib import Path

from .contracts import validate
from .discovery import card, discover
from .store import Problem, Store, digest, encode

ACTIONS = ("discover", "check", "freeze", "run", "submit", "inspect", "register")
DEFAULT_BUDGET = {"wall_ms": 30000, "expansions": 10000}


def _bootstrap(store):
    from . import science, execution

    if store.db.execute("SELECT 1 FROM settings WHERE key='initialized'").fetchone():
        return
    with store.writer(), store.transaction():
        if not store.db.execute("SELECT 1 FROM settings WHERE key='initialized'").fetchone():
            science.seed(store)
            execution.init_execution(store.db)
            store.db.execute("INSERT INTO settings VALUES('initialized','1')")


def _recent(store, kind, ref):
    store.db.execute("INSERT OR REPLACE INTO recent(kind,ref) VALUES(?,?)", (kind, ref))


def _upload(store, payload, base):
    path = (base / payload["file"]).resolve()
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise Problem("reference_unavailable", str(error), "/payload/file") from error
    blob_ref = store.blob(raw)
    mime = (
        payload.get("media_type")
        or mimetypes.guess_type(path.name)[0]
        or "application/octet-stream"
    )
    from . import semantics

    registry = payload.get("registry_key") or store.snapshot()
    with semantics.use(store, registry, payload.get("vocabulary_refs", [])):
        artifact_ref = store.material(
            blob_ref, payload["port"], mime, payload.get("vocabulary_refs", [])
        )
    return {"artifact_ref": artifact_ref, "blob_ref": blob_ref}


def _materials(store, refs):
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
    from .planner import pin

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


def _report(store, payload, options):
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
        return _report_scoped(store, payload, options)


def _report_scoped(store, payload, options):
    from .planner import plan

    parent_ref = payload.get("report_ref")
    local_components = []
    if parent_ref:
        old_report = store.get(parent_ref)
        row = store.db.execute("SELECT request FROM planning WHERE ref=?", (parent_ref,)).fetchone()
        if not row:
            raise Problem("reference_unavailable", "Unknown planning report")
        request = store.get(row[0])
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
            set(request.get("vocabulary_refs", []))
            | set(payload.get("vocabulary_refs", []))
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
        goal["vocabulary_refs"] = semantics.pin_ports(
            goal["outputs"], goal.get("vocabulary_refs")
        )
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
    materials = _materials(store, request.get("material_refs", []))
    for material in materials.values():
        semantics.pin_ports(
            [material["port"]], material.get("vocabulary_refs", []), material=True
        )
    known_methods = store.get(snapshot)["methods"]
    method_refs = request.get("method_refs", known_methods)
    if set(method_refs) - set(known_methods):
        raise Problem("reference_unavailable", "Method is outside the library snapshot")
    outcome = plan(
        goal,
        catalog,
        materials,
        component=request.get("component"),
        budget=budget,
        methods=[store.get(ref) for ref in method_refs],
        category_hints=request.get("category_hints", []),
    )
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
        "semantics_ref": store.put({
            "registry_key": snapshot,
            "vocabulary_refs": sorted(plan_vocabulary_refs),
            "rules_ref": semantics.rules_ref(store),
        }),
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
        report["next_actions"].append("freeze")
    if outcome.get("connections"):
        report["connections"] = outcome["connections"]
    if gaps:
        report["witness_ref"] = gaps[0]["witness_ref"]
    report_ref = store.put(report)
    store.db.execute(
        "INSERT OR REPLACE INTO planning VALUES(?,?)", (report_ref, store.put(request))
    )
    _recent(store, "report", report_ref)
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


def _inspect(store, projection, payload):
    from . import execution

    if projection in ("trace", "status", "verdict"):
        result = execution.inspect(store, projection, payload)
        if projection == "trace" and "step_id" in payload:
            path = payload["step_id"].split("/")
            node = result["trace"]
            if path[0] != "root":
                raise ValueError("Trace paths begin at root")
            for i in range(1, len(path)):
                target = "/".join(path[: i + 1])
                node = next((c for c in node["children"] if c["step_id"] == target), None)
                if node is None:
                    raise Problem("reference_unavailable", f"Unknown trace step {target}")
            result["trace"] = node
        return result
    if projection == "artifact":
        ref = payload["artifact_ref"]
        data = store.read(ref)
        media = "application/json"
        try:
            item = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            item = None
            media = "application/octet-stream"
        if isinstance(item, dict) and item.get("kind") == "material":
            data = store.read(item["blob_ref"])
            media = item["media_type"]
        offset = payload.get("offset", 0)
        chunk = data[offset : offset + payload.get("length", 4096)]
        return {
            "artifact_ref": ref,
            "media_type": media,
            "total_bytes": len(data),
            "offset": offset,
            "data_base64": base64.b64encode(chunk).decode(),
        }
    ref = payload["report_ref"]
    report = store.get(ref)
    if not store.db.execute("SELECT 1 FROM planning WHERE ref=?", (ref,)).fetchone():
        raise Problem("reference_unavailable", "Unknown report")
    if projection == "report":
        return dict(report, report_ref=ref)
    for gap in report["gaps"]:
        if gap["gap_ref"] == payload["gap_ref"]:
            return {"report_ref": ref, "scope": report["scope"], "gap": gap}
    raise Problem("reference_unavailable", "Gap is outside this report")


def _register(store, mode, payload):
    if mode == "component":
        if "component_ref" in payload:
            ref = payload["component_ref"]
            store.lifecycle(ref, payload["status"])
        else:
            from . import semantics

            from copy import deepcopy

            component = deepcopy(payload["component"])
            with semantics.use(store, store.snapshot(), component.get("vocabulary_refs", [])):
                component["vocabulary_refs"] = semantics.pin_ports(
                    [*component["interface"]["inputs"], *component["interface"]["outputs"]],
                    component.get("vocabulary_refs"),
                )
                ref = store.publish(component)
    else:
        package = payload["package"]
        if "vocabulary" in package:
            from .vocabulary import register_package

            register_package(store, package)
        for pin in package.get("pins", []):
            if store.component_ref(pin["id"], pin["version"]) != pin["digest"] or store.status(
                pin["id"], pin["version"]
            ) not in ("published", "deprecated"):
                raise ValueError("Unavailable package pin")
        for dependency in package.get("dependencies", []):
            if not store.db.execute(
                "SELECT 1 FROM packages WHERE ref=?", (dependency,)
            ).fetchone():
                raise Problem(
                    "reference_unavailable",
                    f"Unavailable Package dependency {dependency}",
                )
        for method in package.get("methods", []):
            method_ref = store.put(method)
            previous = store.db.execute(
                "SELECT ref FROM methods WHERE id=?", (method["id"],)
            ).fetchone()
            if previous and previous["ref"] != method_ref:
                raise Problem(
                    "version_conflict", f"Different rule already registered as {method['id']}"
                )
            store.db.execute(
                "INSERT OR IGNORE INTO methods VALUES(?,?)", (method["id"], method_ref)
            )
        ref = store.put(package)
        store.db.execute("INSERT OR IGNORE INTO packages VALUES(?)", (ref,))
    result = {mode + "_ref": ref, "registry_key": store.snapshot()}
    if "gap_ref" in payload:
        store.get(payload["gap_ref"])
        result["gap_ref"] = payload["gap_ref"]
    return result


def _handle(store, message, uploaded=None):
    from . import execution

    action, p = message["action"], message["payload"]
    mode = message.get("mode", message.get("projection"))
    if action == "discover":
        from . import semantics

        if "cursor" in p:
            page = store.get(p["cursor"])
            snapshot = page["snapshot"]
        else:
            snapshot = p.get("registry_key") or store.snapshot()
        with semantics.use(store, snapshot, p.get("package_refs", [])):
            if mode == "terms":
                from .vocabulary import terms

                return terms(store, p, max(1, int(os.environ.get("KERNAL_PAGE_SIZE", "3"))))
            return discover(store, mode, p, max(1, int(os.environ.get("KERNAL_PAGE_SIZE", "3"))))
    if action == "check":
        if mode == "plan":
            return _report(store, p, message.get("options", {}))
        if mode == "validate":
            if "source" in p:
                from .vocabulary import import_vocabulary, validate_package

                package = import_vocabulary(store, p["source"])
                ref = validate_package(store, package)
                return {"package": package, "package_ref": ref}
            if "package" in p:
                from .vocabulary import validate_package

                ref = validate_package(store, p["package"])
                return {"package": p["package"], "package_ref": ref}
            if "component" in p:
                from . import semantics

                from copy import deepcopy

                draft = deepcopy(p["component"])
                with semantics.use(store, store.snapshot(), draft.get("vocabulary_refs", [])):
                    draft["vocabulary_refs"] = semantics.pin_ports(
                        [*draft["interface"]["inputs"], *draft["interface"]["outputs"]],
                        draft.get("vocabulary_refs"),
                    )
                    component = store.prepare_publication(draft)
                return {"component": component, "component_ref": store.put(component)}
            from . import semantics

            materials = _materials(store, p.get("material_refs", []))
            goal = dict(p["goal"])
            with semantics.use(store, store.snapshot(), goal.get("vocabulary_refs", [])):
                goal["vocabulary_refs"] = semantics.pin_ports(
                    goal["outputs"], goal.get("vocabulary_refs")
                )
                for item in materials.values():
                    semantics.pin_ports([item["port"]], item["vocabulary_refs"], material=True)
            return {
                "goal_ref": store.record_goal(goal),
                "normalized_goal": goal,
                "status": "ready",
                "diagnostics": [],
            }
        parent = p["parent_goal_ref"]
        if not store.db.execute("SELECT 1 FROM goals WHERE ref=?", (parent,)).fetchone():
            raise Problem("reference_unavailable", "Unknown parent Goal")
        if not store.active_goal(parent):
            raise Problem("goal_changed", "Parent Goal already has a successor")
        from . import semantics

        goal = dict(p["goal"], parent_goal_ref=parent)
        semantic_snapshot = store.snapshot()
        with semantics.use(
            store, semantic_snapshot, goal.get("vocabulary_refs", [])
        ):
            goal["vocabulary_refs"] = semantics.pin_ports(
                goal["outputs"], goal.get("vocabulary_refs")
            )
        ref = store.record_goal(goal)
        store.db.execute("UPDATE goals SET successor=? WHERE ref=?", (ref, parent))
        return {
            "parent_goal_ref": parent,
            "goal_ref": ref,
            "diff_ref": store.put({"before": parent, "after": ref, "reason": p["reason"]}),
        }
    if action == "freeze":
        return execution.freeze(store, p)
    if action == "run":
        result = execution.run(store, p, message["request_key"])
        _recent(store, "execution", result["execution_ref"])
        return result
    if action == "submit":
        if "file" in p:
            if "execution_ref" not in p:
                return uploaded
            p = {k: v for k, v in p.items() if k not in ("port", "media_type", "file")}
            p["artifact_ref"] = uploaded["artifact_ref"]
        return execution.submit(store, p)
    if action == "inspect":
        return _inspect(store, mode, p)
    return _register(store, mode, p)


def dispatch(workspace, message, base_dir=None):
    action = message.get("action") if isinstance(message, dict) else None
    if not isinstance(action, str) or action not in ACTIONS:
        return {
            "requested_action": str(action or "(missing)"),
            "error": {"code": "unknown_action", "path": "/action", "message": "Unknown action"},
        }
    store = None
    try:
        validate("protocol", message, "request")
        store = Store(workspace)
        _bootstrap(store)
        key = message.get("request_key")
        with store.writer() if action != "discover" and action != "inspect" else nullcontext():
            # Executions commit each step independently so a killed process can resume.
            with (
                store.transaction()
                if action not in ("run", "discover", "inspect")
                else nullcontext()
            ):
                body = {k: v for k, v in message.items() if k != "request_id"}
                base = Path(base_dir or Path.cwd())
                uploaded = None
                if action == "submit" and "file" in message["payload"]:
                    upload_payload = dict(message["payload"])
                    if "execution_ref" in upload_payload:
                        execution_state = store.db.execute(
                            "SELECT latest FROM executions WHERE ref=?",
                            (upload_payload["execution_ref"],),
                        ).fetchone()
                        if execution_state is None:
                            raise Problem("reference_unavailable", "Unknown execution")
                        frozen_ref = store.get(execution_state["latest"])["frozen"]
                        frozen = store.get(frozen_ref)
                        upload_payload.setdefault("registry_key", frozen["registry_key"])
                        upload_payload.setdefault(
                            "vocabulary_refs", frozen.get("vocabulary_refs", [])
                        )
                    uploaded = _upload(store, upload_payload, base)
                    body = dict(
                        body,
                        payload=dict(upload_payload, file=uploaded["blob_ref"]),
                    )
                fingerprint = digest(body)
                if key:
                    row = store.db.execute(
                        "SELECT request,result FROM receipts WHERE key=?", (key,)
                    ).fetchone()
                    if row:
                        if row["request"] != fingerprint:
                            raise Problem(
                                "key_conflict",
                                "Request key is already bound to a different request",
                            )
                        return store.get(row["result"])
                result = _handle(store, message, uploaded)
                envelope = {
                    k: v for k, v in message.items() if k in ("action", "mode", "projection")
                }
                envelope["result"] = result
                validate("protocol", envelope, "response")
                if key:
                    store.db.execute(
                        "INSERT INTO receipts VALUES(?,?,?)",
                        (key, fingerprint, store.put(envelope)),
                    )
                return envelope
    except (ValueError, KeyError, OSError) as error:
        default = "environment" if isinstance(error, OSError) else "invalid_request"
        code = getattr(error, "code", getattr(error, "kind", default))
        return {
            "action": action,
            "error": {"code": code, "path": getattr(error, "path", ""), "message": str(error)},
        }
    finally:
        if store is not None:
            store.close()
