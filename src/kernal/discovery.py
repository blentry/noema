"""Small, snapshot-bound discovery pages backed by SQLite's local FTS index."""

import json
import re

from .planner import compatible

from .store import Problem, digest


def card(store, component, reason):
    children = [
        child["digest"] for r in component["realizations"] for child in r.get("children", [])
    ]
    contract = component["contract"]
    return {
        "kind": "component",
        "id": component["id"],
        "version": component["version"],
        "ref": store.component_ref(component["id"], component["version"]),
        "title": component["title"],
        "reason": reason,
        "interface": {
            key: [p["type"] for p in ports]
            for key, ports in component["interface"].items()
            if key in ("inputs", "outputs")
        },
        "contract": {
            "preconditions": len(contract["pre"]),
            "postconditions": len(contract["post"]),
            "checks": [p["check_ref"] for p in contract["post"]],
            "scope": ", ".join(
                dict.fromkeys(
                    ", ".join(p.get("subject", {}).values())
                    for p in component["interface"]["outputs"]
                    if p.get("subject")
                )
            )
            or component["title"],
        },
        "realization_kinds": sorted({r["kind"] for r in component["realizations"]}),
        "children": {"count": len(children), "refs": sorted(set(children))[:3]},
    }


def discover(store, mode, payload, page_size):
    from .semantics import current

    cursor = payload.get("cursor")
    if cursor:
        page = store.get(cursor)
        filters = {k: v for k, v in payload.items() if k != "cursor"}
        if (
            not isinstance(page, dict)
            or page.get("kind") != "discovery_page"
            or page["mode"] != mode
            or (filters and filters != page["filters"])
        ):
            raise ValueError("Cursor belongs to a different query")
        payload = page["filters"]
        snapshot, offset = page["snapshot"], page["offset"]
    else:
        snapshot, offset = payload.get("registry_key") or store.snapshot(), 0
    manifest = store.get(snapshot)
    if not isinstance(manifest, dict) or manifest.get("kind") != "snapshot":
        raise ValueError("Expected a library snapshot")
    rows = [r for r in manifest["components"] if r["status"] == "published"]
    if "output_type" in payload and current():
        current().context.term(payload["output_type"], "artifact_type")
    result = {"registry_key": snapshot}

    def paged(values):
        if len(values) > offset + page_size:
            result["next_cursor"] = store.put(
                {
                    "kind": "discovery_page",
                    "mode": mode,
                    "filters": payload,
                    "snapshot": snapshot,
                    "offset": offset + page_size,
                }
            )
        return values[offset : offset + page_size]

    if mode == "describe":
        categories = sorted({row["id"].split("/")[-2] for row in rows})
        result.update(
            protocol_version="2.0",
            categories=paged(
                [
                    {"id": c, "title": c, "has_children": True}
                    for c in categories
                    if c == payload.get("category", c)
                ]
            ),
        )
        if "ref" in payload:
            row = next((r for r in manifest["components"] if r["ref"] == payload["ref"]), None)
            if row is None:
                raise Problem("reference_unavailable", "Component is outside this snapshot")
            result["component"] = store.get(row["ref"])
            result["lifecycle"] = row["status"]
        else:
            result["recent"] = [
                {"kind": r[0], "ref": r[1]}
                for r in store.db.execute(
                    "SELECT kind, ref FROM recent ORDER BY seq DESC LIMIT ?", (page_size,)
                )
            ]
        return result
    if mode == "methods":
        methods = [store.get(ref) for ref in manifest["methods"]]
        result["methods"] = paged(
            [
                m
                for m in methods
                if payload.get("query", "").lower() in (m["id"] + " " + m["strategy"]).lower()
                and payload.get("package", "") in m["id"]
            ]
        )
        result["method_refs"] = [digest(m) for m in result["methods"]]
        return result

    lexical = set()
    words = re.findall(r"[^\W_]+", payload.get("query", ""), flags=re.UNICODE)
    if words:
        match = " OR ".join('"' + word + '"' for word in words)
        lexical = {
            r[0]
            for r in store.db.execute(
                "SELECT ref FROM component_words WHERE component_words MATCH ?", (match,)
            )
        }
    available = []
    for ref in payload.get("material_refs", []):
        material = store.get(ref)
        if not isinstance(material, dict) or material.get("kind") != "material":
            raise ValueError("Search expects typed material references")
        available.append(material["port"])
    visible = {r["ref"]: r for r in rows}
    query = "SELECT i.* FROM component_index AS i"
    ranked = []
    from . import semantics

    for indexed in store.db.execute(query):
        ref = indexed["ref"]
        if ref not in visible:
            continue
        component = store.get(ref)
        semantics.pin_ports(
            [*component["interface"]["inputs"], *component["interface"]["outputs"]],
            component.get("vocabulary_refs"),
        )
        if "output_type" in payload and not any(
            semantics.type_accepts(port["type"], payload["output_type"])
            for port in component["interface"]["outputs"]
        ):
            continue
        category = indexed["category"]
        if "category" in payload and category != payload["category"]:
            continue
        category_rank = 0 if category in payload.get("category_hints", []) else 1
        # Rank in the pinned result set. Scores from an evolving FTS corpus would move
        # existing hits between pages when an unrelated document is published.
        rank = 1 if ref in lexical else None
        if words and rank is None and not payload.get("output_type") and not available:
            continue
        matched = (
            sum(
                any(compatible(material, p) for material in available)
                for p in json.loads(indexed["inputs"])
            )
            if available
            else 0
        )
        if available and not matched and not payload.get("output_type") and rank is None:
            continue
        name = visible[ref]["id"]
        version = tuple(-int(v) for v in indexed["version"].split("."))
        ranked.append(((-matched, -indexed["composite"], category_rank, rank or float("inf"), name, version), ref))
    ranked.sort()
    result["cards"] = []
    for _, ref in paged(ranked):
        component = store.get(ref)
        result["cards"].append(card(store, component, component["summary"]))
    if mode == "search":
        result["channels"] = ["structural"] + (["lexical"] if words else [])
    return result
