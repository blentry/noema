"""Immutable records for files delivered by an explicit component operation."""

from __future__ import annotations

import json

from .model import canonical, digest


def record(ledger, *, component, group, destination, manifest):
    payload = {
        "component": component,
        "group": group,
        "destination": destination,
    }
    operation_key = digest(payload)
    manifest_digest = digest(canonical(manifest))
    component_closure = manifest.get("components", [component])
    if (not isinstance(component_closure, list)
            or not all(isinstance(item, dict) and isinstance(item.get("id"), str)
                       and isinstance(item.get("revision"), str) for item in component_closure)
            or component not in component_closure):
        raise ValueError("A delivery manifest must pin its complete component closure")
    value = {
        "id": "urn:noema:delivery:" + operation_key.removeprefix("sha256:"),
        **payload,
        "components": component_closure,
        "manifest_digest": manifest_digest,
        "files": manifest["files"],
    }
    encoded_value = canonical(value)
    with ledger.atomic() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS delivery_records (
            operation_key TEXT PRIMARY KEY,
            payload_digest TEXT NOT NULL,
            result TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS delivery_records_no_update
            BEFORE UPDATE ON delivery_records
            BEGIN SELECT RAISE(ABORT, 'Delivery records are immutable'); END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS delivery_records_no_delete
            BEFORE DELETE ON delivery_records
            BEGIN SELECT RAISE(ABORT, 'Delivery records are retained'); END""")
        previous = db.execute(
            "SELECT payload_digest, result, recorded_at FROM delivery_records WHERE operation_key = ?",
            (operation_key,),
        ).fetchone()
        if previous is not None:
            if previous["payload_digest"] != digest(payload):
                raise ValueError("A delivery identity cannot be reused for another payload")
            previous_value = json.loads(previous["result"])
            if previous_value["manifest_digest"] != manifest_digest:
                raise ValueError("A delivery identity cannot be reused for another manifest")
            return {**previous_value, "recorded_at": previous["recorded_at"]}
        from .ledger import _now

        recorded_at = _now()
        value["recorded_at"] = recorded_at
        db.execute(
            "INSERT INTO delivery_records VALUES (?, ?, ?, ?)",
            (operation_key, digest(payload), encoded_value.decode(), recorded_at),
        )
    return value


def records(ledger):
    with ledger.connection() as db:
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'delivery_records'"
        ).fetchone()
        if exists is None:
            return []
        rows = db.execute("SELECT result, recorded_at FROM delivery_records ORDER BY recorded_at, operation_key")
        return [{**json.loads(row["result"]), "recorded_at": row["recorded_at"]} for row in rows]
