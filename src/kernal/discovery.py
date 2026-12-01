"""Small, snapshot-bound discovery pages backed by SQLite's local FTS index."""

from collections import defaultdict
import re

from .vocabulary import category_matches
from .composition import compatible

from .store import Problem, digest


def card(store, component, reason, qualification=None):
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
        "categories": component.get("categories", []),
        **({"qualification": qualification} if qualification is not None else {}),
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
        context = current().context
        parent = payload.get("category")
        if parent:
            context.term(parent, "category")
        categories = context.category_parents
        has_children = {ancestor for ancestors in categories.values() for ancestor in ancestors}
        result.update(
            protocol_version="3.0",
            categories=paged(
                [
                    {
                        "id": c,
                        "title": context.term(c, "category")["label"],
                        "has_children": c in has_children,
                    }
                    for c in sorted(categories)
                    if (parent in categories[c] if parent else not categories[c])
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
    available = {}
    for ref in payload.get("material_refs", []):
        material = store.get(ref)
        if not isinstance(material, dict) or material.get("kind") != "material":
            raise ValueError("Search expects typed material references")
        port = material["port"]
        available[port["name"]] = dict(material, artifact_ref=ref)
    visible = {r["ref"]: r for r in rows}
    query = "SELECT i.* FROM component_index AS i"
    ranked = []
    qualifications = {}
    from . import eligibility, semantics

    # The snapshot pins both definitions and suites, including suites registered later
    # than the target component. Only an implementation case can confer eligibility.
    suites_by_component = defaultdict(set)
    for package_ref in manifest["packages"]:
        cases = store.get(package_ref).get("cases", [])
        for case in cases:
            if case["target"] == "realization" and case.get("expect", "pass") == "pass":
                suites_by_component[case["component_ref"]].add(package_ref)

    context = current().context
    category_args = []
    if "category" in payload:
        context.term(payload["category"], "category")
        category_args = sorted(
            category
            for category in context.category_parents
            if category_matches(context, [category], [payload["category"]])
        )
        placeholders = ",".join("?" for _ in category_args)
        query += f" WHERE i.ref IN (SELECT ref FROM component_categories WHERE category IN ({placeholders}))"

    for indexed in store.db.execute(query, category_args):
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
        categories = component.get("categories", [])
        category_rank = not category_matches(context, categories, payload.get("category_hints", []))
        # Rank in the pinned result set. Scores from an evolving FTS corpus would move
        # existing hits between pages when an unrelated document is published.
        rank = 1 if ref in lexical else None
        if words and rank is None and not payload.get("output_type") and not available:
            continue
        matched = 0
        bindings = {}
        for port in component["interface"]["inputs"]:
            matches = [m for m in available.values() if compatible(m["port"], port)]
            if matches:
                matched += 1
                named = [m for m in matches if m["port"]["name"] == port["name"]]
                if len(named or matches) == 1:
                    bindings[port["name"]] = (named or matches)[0]["artifact_ref"]
        if available and not matched and not payload.get("output_type") and rank is None:
            continue
        realizations = []
        for item in component["realizations"]:
            evidence = eligibility.eligibility(
                store,
                ref,
                item["id"],
                component["contract"]["post"],
                bindings if available else None,
                seq=manifest["governance_seq"],
            )
            realizations.append({"id": item["id"], "status": evidence["status"]})
        qualified = any(r["status"] == "qualified" for r in realizations)
        if not qualified and payload.get("qualified_only", False):
            continue
        statuses = {r["status"] for r in realizations}
        status = next(
            state
            for state in ("qualified", "challenged", "needs_revalidation", "unqualified")
            if state in statuses
        )
        qualifications[ref] = {
            "status": status,
            "realizations": realizations,
            "package_refs": sorted(suites_by_component[ref]),
        }
        name = visible[ref]["id"]
        version = tuple(-int(v) for v in indexed["version"].split("."))
        ranked.append(
            (
                (
                    name != payload.get("query"),
                    not qualified,
                    -matched,
                    -indexed["composite"],
                    category_rank,
                    rank or float("inf"),
                    name,
                    version,
                ),
                ref,
            )
        )
    ranked.sort()
    result["cards"] = []
    for _, ref in paged(ranked):
        component = store.get(ref)
        result["cards"].append(card(store, component, component["summary"], qualifications[ref]))
    if mode == "search":
        result["channels"] = ["structural"] + (["lexical"] if words else [])
    return result
