"""Exact-identity impact queries over explicitly connected workspace ledgers."""

from __future__ import annotations

from pathlib import Path

from . import evidence


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _escape(part):
    return str(part).replace("~", "~0").replace("/", "~1")


def _locations(value, identity, path=""):
    if isinstance(value, dict):
        for key in sorted(value):
            if key == identity:
                yield {"pointer": path + "/" + _escape(key), "kind": "key"}
            yield from _locations(value[key], identity, path + "/" + _escape(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _locations(item, identity, path + "/" + str(index))
    elif isinstance(value, str) and value == identity:
        yield {"pointer": path, "kind": "value"}


def _finding_summary(finding):
    return {key: finding.get(key) for key in
            ("id", "invocation", "proposition", "verdict", "conclusion") if key in finding}


def _support(finding):
    try:
        return evidence.support_identity(finding)
    except (KeyError, TypeError, ValueError):
        return None


def query(ledger, identity, *, projects=None, offset=0, limit=100):
    """Find workspace run and delivery records that exactly reference ``identity``.

    The query reads only project ledgers explicitly registered by constructing a
    ``Ledger`` with the same workspace. It opens those SQLite files read-only and
    never loads delivered files or executes component programs.
    """
    _text(identity, "Impact identity")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 through 100")

    connected = ledger.workspace_projects()
    if projects is None:
        selected_paths = {record["project"] for record in connected}
    else:
        if isinstance(projects, (str, bytes)) or not isinstance(projects, (list, tuple, set)):
            raise TypeError("projects must be a collection of connected project paths")
        wanted = {str(Path(item).expanduser().resolve()) for item in projects}
        known = {record["project"] for record in connected}
        unknown = wanted - known
        if unknown:
            raise ValueError(f"Projects are not connected to this workspace: {sorted(unknown)}")
        selected_paths = wanted
    selected = [record for record in connected
                if record["project"] in selected_paths and record["available"]]

    matches = []
    runs_scanned = 0
    for record in ledger.workspace_runs([item["project"] for item in selected]):
        runs_scanned += 1
        run = record["run"]
        locations = []
        for section in ("run", "events", "frames", "findings", "questions", "artifacts"):
            locations.extend({"record": section, **location}
                             for location in _locations(record[section], identity))

        matching_findings = []
        for index, finding in enumerate(record["findings"]):
            finding_locations = list(_locations(finding, identity))
            if _support(finding) == identity:
                locations.append({"record": "findings", "pointer": "/" + str(index),
                                  "kind": "support_identity"})
                finding_locations.append({"kind": "support_identity"})
            if finding_locations:
                matching_findings.append(_finding_summary(finding))
        if not locations:
            continue
        unique = {}
        for location in locations:
            key = (location["record"], location["pointer"], location["kind"])
            unique[key] = location
        component = run["component"]
        matches.append({
            "kind": "run",
            "project": record["project"],
            "run": run["id"],
            "status": run["status"],
            "simulation": run["simulation"],
            "component": component.get("id"),
            "revision": run["revision"],
            "recorded_at": run["created_at"],
            "locations": sorted(unique.values(), key=lambda item: (
                item["record"], item["pointer"], item["kind"])),
            "findings": matching_findings,
        })

    delivery_records_scanned = 0
    for record in ledger.workspace_delivery_records([item["project"] for item in selected]):
        delivery_records_scanned += 1
        delivery = record["delivery"]
        locations = [
            {"record": "delivery", **location}
            for location in _locations(delivery, identity)
        ]
        if not locations:
            continue
        unique = {}
        for location in locations:
            key = (location["record"], location["pointer"], location["kind"])
            unique[key] = location
        component = delivery["component"]
        matches.append({
            "kind": "delivery",
            "project": record["project"],
            "delivery": delivery["id"],
            "component": component["id"],
            "revision": component["revision"],
            "group": delivery["group"],
            "destination": delivery["destination"],
            "manifest_digest": delivery["manifest_digest"],
            "recorded_at": delivery["recorded_at"],
            "locations": sorted(unique.values(), key=lambda item: (
                item["record"], item["pointer"], item["kind"])),
        })

    matches.sort(key=lambda item: (
        item["project"], item["recorded_at"], item["kind"],
        item.get("run", item.get("delivery"))))
    unavailable = [record["project"] for record in connected
                   if record["project"] in selected_paths and not record["available"]]
    page = matches[offset:offset + limit]
    next_offset = offset + len(page) if offset + len(page) < len(matches) else None
    return {
        "identity": identity,
        "workspace": str(ledger.workspace_root),
        "projects_scanned": len(selected),
        "unavailable_projects": unavailable,
        "runs_scanned": runs_scanned,
        "delivery_records_scanned": delivery_records_scanned,
        "total": len(matches),
        "offset": offset,
        "limit": limit,
        "matches": page,
        "next_offset": next_offset,
    }
