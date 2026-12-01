"""Dispatch one request from the local CLI or MCP transport."""

from __future__ import annotations

import base64
from contextlib import nullcontext
import json
import mimetypes
import os
from pathlib import Path

from .contracts import validate
from .discovery import discover
from .registration import prepare_component, publish_component, register_package, validate_cases
from .reports import planning_materials, planning_report
from .workspace import initialize_workspace
from .store import Problem, Store, digest

ACTIONS = ("discover", "plan", "run", "resume", "submit", "inspect", "register")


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
            blob_ref, payload["port"], mime, payload.get("vocabulary_refs", []),
            origin={k: payload[k] for k in ("acquisition_id", "partition") if k in payload},
        )
    return {"artifact_ref": artifact_ref, "blob_ref": blob_ref}


def _inspect(store, projection, payload):
    from . import execution, governance_views, qualification

    if projection == "project":
        from . import projects

        return projects.view(store, projects.read(store, payload["project_ref"]))
    if projection == "receipt":
        row = store.db.execute(
            "SELECT result FROM receipts WHERE key=?", (payload["request_key"],)
        ).fetchone()
        if row is None or row[0] is None:
            raise Problem("reference_unavailable", "No completed receipt for this key")
        return {"request_key": payload["request_key"], "response": store.get(row[0])}
    if projection == "qualification":
        return qualification.inspect_qualification(store, payload)
    if projection == "impact":
        return governance_views.impact(store, payload)
    if projection == "usage":
        return governance_views.usage(store, payload)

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


def _waiting(store, payload):
    if "cursor" in payload:
        page = store.get(payload["cursor"])
        if page.get("kind") != "waiting_page":
            raise Problem("invalid_request", "Unknown waiting cursor")
        items = page["items"]
    else:
        from . import project_assessment

        items = []
        for row in store.db.execute("SELECT ref, state, target FROM projects ORDER BY rowid DESC"):
            state = json.loads(row["state"])
            basis = project_assessment.basis(store, uses_library=state["uses_library"])
            gaps = state["gaps"]
            if basis != state["basis_ref"]:
                gaps = gaps if state.get("active") and gaps else [{"kind": "evidence_changed"}]
            elif state["status"] not in {"waiting", "ready", "running", "partial", "unknown"}:
                continue
            items.append(
                {
                    "kind": "project",
                    "ref": row["ref"],
                    "target": row["target"],
                    "gaps": gaps,
                }
            )
        for row in store.db.execute("SELECT ref,latest,frozen FROM executions ORDER BY rowid DESC"):
            state = store.get(row["latest"])
            if state["status"] == "waiting":
                frozen = store.get(row["frozen"])
                items.append(
                    {
                        "kind": "execution",
                        "ref": row["ref"],
                        "target": store.get(frozen["goal_ref"])["target"],
                        "reason": state.get("reason"),
                        "pending": state.get("pending_step"),
                    }
                )
        items = [
            item
            for item in items
            if payload.get("target", "").casefold() in item["target"].casefold()
        ]
    count = max(1, int(os.environ.get("KERNAL_PAGE_SIZE", "3")))
    result = {"items": items[:count]}
    if len(items) > count:
        result["next_cursor"] = store.put({"kind": "waiting_page", "items": items[count:]})
    return result


def _register(store, mode, payload):
    from . import governance_views, qualification

    if mode == "qualification":
        return qualification.disposition(store, payload)
    event = None
    if mode == "component":
        if "project_ref" in payload:
            from .project_files import promote
            ref = promote(store, payload)
        elif "component_ref" in payload:
            ref = payload["component_ref"]
            event = governance_views.lifecycle(store, payload)
        else:
            ref = publish_component(store, payload["component"])
    else:
        ref = register_package(store, payload["package"])
    result = {mode + "_ref": ref, "registry_key": store.snapshot()}
    if event is not None:
        result["event_ref"] = event
    if "gap_ref" in payload:
        store.get(payload["gap_ref"])
        result["gap_ref"] = payload["gap_ref"]
    return result


def _handle(store, message, uploaded=None, base=None):
    from . import execution

    action, p = message["action"], message["payload"]
    mode = message.get("mode", message.get("projection"))
    if (
        (action in ("plan","run") and "project" in p)
        or (action in ("resume","submit") and "project_ref" in p)
    ):
        from . import projects

        if action in ("plan", "run"):
            return projects.start(store, base / p["project"], message.get("request_key"))
        if action == "resume":
            return projects.resume(
                store,
                p["project_ref"],
                p.get("additional_budget"),
                message["request_key"],
                p.get("observed_action"),
            )
        return projects.supplement(store, p)
    if action == "discover" and mode == "waiting":
        return _waiting(store, p)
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
    if action == "register":
        if mode == "qualify":
            from .qualification import qualify

            return qualify(store, p, message["request_key"])
        return _register(store, mode, p)
    if action == "plan":
        if mode == "freeze":
            return execution.freeze(store,p)
        if mode == "component":
            return planning_report(store, p, message.get("options", {}))
        if mode == "validate":
            if "source" in p:
                from .vocabulary import import_vocabulary, validate_package

                package = import_vocabulary(store, p["source"])
                validate_package(store, package)
                return {"package": package, "package_ref": store.put(package)}
            if "package" in p:
                from .vocabulary import validate_package

                validate_cases(store, p["package"])
                validate_package(store, p["package"])
                return {"package": p["package"], "package_ref": store.put(p["package"])}
            if "component" in p:
                component = prepare_component(store, p["component"])
                return {"component": component, "component_ref": store.put(component)}
            from . import semantics

            materials = planning_materials(store, p.get("material_refs", []))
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
        with semantics.use(store, semantic_snapshot, goal.get("vocabulary_refs", [])):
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
    if action in ("run","resume"):
        result = execution.run(store, p, message["request_key"])
        store.recent("execution", result["execution_ref"])
        return result
    if action == "submit":
        if "file" in p:
            if "execution_ref" not in p:
                return uploaded
            p = {k: v for k, v in p.items() if k not in ("port", "media_type", "file")}
            p["artifact_ref"] = uploaded["artifact_ref"]
        return execution.submit(store, p, request_key=message["request_key"])
    if action == "inspect":
        return _inspect(store, mode, p)
    raise Problem("unknown_action", f"Unknown action {action}")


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
        initialize_workspace(store)
        key = message.get("request_key")
        with store.writer() if action != "discover" and action != "inspect" else nullcontext():
            # Executions commit each step independently so a killed process can resume.
            with (
                store.transaction()
                if action not in ("run", "resume", "discover", "inspect")
                and message.get("mode") != "qualify"
                and not (action == "submit" and "component" in message["payload"])
                else nullcontext()
            ):
                body = {k: v for k, v in message.items() if k != "request_id"}
                base = Path(base_dir or Path.cwd())
                if action in {"run", "plan"} and "project" in body["payload"]:
                    project = str((base / body["payload"]["project"]).resolve())
                    body = dict(body, payload=dict(body["payload"], project=project))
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
                        if row["result"] is not None:
                            return store.get(row["result"])
                    else:
                        # An interrupted execution or qualification commits progress
                        # before it can return its final receipt.
                        store.db.execute(
                            "INSERT INTO receipts(key,request) VALUES(?,?)", (key, fingerprint)
                        )
                result = _handle(store, message, uploaded, base)
                envelope = {
                    k: v for k, v in message.items() if k in ("action", "mode", "projection")
                }
                envelope["result"] = result
                validate("protocol", envelope, "response")
                terminal = message.get("mode") != "qualify" or result["status"] in {
                    "passed",
                    "failed",
                }
                if key and terminal:
                    store.db.execute(
                        "UPDATE receipts SET result=? WHERE key=?",
                        (store.put(envelope), key),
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
