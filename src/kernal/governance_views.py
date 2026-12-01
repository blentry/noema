"""Lifecycle decisions, reverse references and deduplicated project uses."""

from collections import defaultdict, deque
from fractions import Fraction

from .callgraph import walk
from .store import Problem, digest, encode
from .vocabulary import Context


def lifecycle(store, payload):
    """Record an immutable decision in the same transaction as its visible state."""
    ref, status = payload["component_ref"], payload["status"]
    if status not in {"deprecated", "withdrawn"} or not payload.get("reason", "").strip():
        raise Problem("invalid_request", "Expected a lifecycle decision with a reason")
    if not isinstance(payload.get("scope"), dict):
        raise Problem("invalid_request", "A lifecycle decision needs a scope")
    with store.transaction():
        row = store.db.execute("SELECT status FROM components WHERE ref=?", (ref,)).fetchone()
        if not row:
            raise Problem("reference_unavailable", f"Unknown Component {ref}")
        old = row["status"]
        if old == "withdrawn" and status != old:
            raise Problem("invalid_request", "The withdrawn version is terminal")
        replacement = payload.get("replacement_ref")
        if replacement:
            entry = store.db.execute(
                "SELECT status FROM components WHERE ref=?", (replacement,)
            ).fetchone()
            if not entry or entry["status"] != "published" or replacement == ref:
                raise Problem("reference_unavailable", "Expected a distinct published replacement")
        for evidence_ref in payload.get("evidence_refs", []):
            store.read(evidence_ref)
        event = dict(payload, kind="lifecycle", previous_status=old)
        event_ref = store.put(event)
        store.db.execute(
            "INSERT OR IGNORE INTO governance_events(kind,ref) VALUES('lifecycle',?)",
            (event_ref,),
        )
        store.db.execute("UPDATE components SET status=? WHERE ref=?", (status, ref))
        return event_ref


def _semantic_port(port, context):
    """Use term meanings and exact unit identity, independently of vocabulary packaging."""
    from .semantics import FACETS

    result = dict(port)
    for field in FACETS.keys() & port.keys():
        result[field] = context.meaning(port[field])
    if "subject" in port:
        subject = dict(port["subject"])
        for field in ("type", "resource"):
            if field in subject:
                subject[field] = context.meaning(subject[field])
        result["subject"] = subject
    if "unit" in port:
        result["unit"] = context.meaning(context.unit(port["unit"])["id"])
    for field in ("possible_output", "tolerated_input"):
        if field in port:
            result[field] = {k: str(Fraction(v)) for k, v in port[field].items()}
    if "sampling_period_s" in port:
        result["sampling_period_s"] = str(Fraction(port["sampling_period_s"]))
    if "fields" in port:
        result["fields"] = {k: _semantic_port(v, context) for k, v in port["fields"].items()}
    return result


def use_key(store, frozen, state):
    """Fingerprint the engineering question and its actual external project materials."""
    goal = store.get(frozen["goal_ref"])
    contexts = {}

    def author(refs):
        key = tuple(sorted(refs))
        if key not in contexts:
            contexts[key] = Context(store, None, key)
        return contexts[key]

    goal_context = author(goal.get("vocabulary_refs", frozen.get("vocabulary_refs", [])))
    inputs = set(frozen["root"].get("inputs", {}).values())
    inputs.update(state["deliveries"].values())
    submitted = set(frozen["project_material_refs"])
    for _, node in walk(frozen["root"]):
        if node["kind"] != "data":
            continue
        component = store.get(node["component_ref"])
        realization = next(
            r for r in component["realizations"] if r["id"] == node["realization_id"]
        )
        material_ref = realization["source_revision"]
        if material_ref in submitted:
            inputs.add(material_ref)
    operands = []
    for ref in sorted(inputs):
        material = store.get(ref)
        operands.append(
            {
                "content": material["blob_ref"],
                "port": _semantic_port(material["port"], author(material["vocabulary_refs"])),
            }
        )
    problem = {
        "outputs": sorted((_semantic_port(p, goal_context) for p in goal["outputs"]), key=encode),
        "constraints": sorted(goal.get("constraints", []), key=encode),
        "acceptance": sorted(goal["acceptance"], key=encode),
        "inputs": sorted(operands, key=encode),
    }
    return digest(problem)


def _reverse_parents(definitions, target_ref, wanted_realization):
    reverse = defaultdict(list)
    for ref, component in definitions.items():
        for implementation in component["realizations"]:
            for pin in implementation.get("children", []):
                reverse[pin["digest"]].append((ref, implementation["id"], pin))

    parents = []
    # Each route preserves its call IDs even when two calls use one definition.
    routes = deque([(target_ref, wanted_realization, (), frozenset([target_ref]))])
    while routes:
        child_ref, child_realization, tail, visited = routes.popleft()
        for ref, realization, pin in reverse[child_ref]:
            pinned_choice = pin.get("realization_id")
            if ref in visited or (
                child_realization and pinned_choice and child_realization != pinned_choice
            ):
                continue
            path = (pin["call_id"], *tail)
            parents.append(
                {"component_ref": ref, "realization_id": realization, "path": list(path)}
            )
            routes.append((ref, realization, path, visited | {ref}))
    return parents


def _packaged_paths(store, packages, subject_ref, parents):
    by_ref = defaultdict(list)
    for item in parents:
        by_ref[item["component_ref"]].append(item)
    by_ref[subject_ref].append({"component_ref": subject_ref, "path": []})
    matches = []
    for package_ref in packages:
        package = store.get(package_ref)
        for pin in package.get("pins", []):
            for path in by_ref.get(pin["digest"], []):
                matches.append({"package_ref": package_ref, **path})
    return matches


def _execution_use(store, job, frozen_ref, frozen, paths):
    state = store.get(job["latest"])
    rows = store.db.execute(
        "SELECT step,ref FROM execution_events WHERE job=? AND event='finished' ORDER BY seq",
        (job["ref"],),
    )
    calls = []
    key = None
    for event in rows:
        if event["step"] not in paths:
            continue
        step = store.get(event["ref"])
        judgments = step["judgments"]
        actual = {
            "path": event["step"],
            "realization_id": step["realization_id"],
            "status": step["status"],
            "judgment_refs": [j["judgment_ref"] for j in judgments],
        }
        passed = bool(judgments) and all(j["verdict"] == "pass" for j in judgments)
        if (
            frozen["purpose"] == "normal"
            and state["status"] == step["status"] == "succeeded"
            and passed
        ):
            if key is None:
                key = use_key(store, frozen, state)
            actual["use_key"] = key
        calls.append(actual)
    return {
        "execution_ref": job["ref"],
        "frozen_plan_ref": frozen_ref,
        "state_ref": job["latest"],
        "status": state["status"],
        "purpose": frozen["purpose"],
        "planned_paths": paths,
        "calls": calls,
    }


def _execution_paths(store, ref, wanted):
    plans, executions = [], []
    for row in store.db.execute("SELECT ref FROM frozen_plans ORDER BY ref"):
        frozen_ref = row["ref"]
        frozen = store.get(frozen_ref)
        paths = [
            path
            for path, node in walk(frozen["root"])
            if node["component_ref"] == ref and (not wanted or node["realization_id"] == wanted)
        ]
        if not paths:
            continue
        jobs = store.db.execute(
            "SELECT ref,latest FROM executions WHERE frozen=? ORDER BY ref", (frozen_ref,)
        )
        uses = [_execution_use(store, job, frozen_ref, frozen, paths) for job in jobs]
        pending = [
            use["execution_ref"]
            for use in uses
            if use["status"] not in {"succeeded", "failed", "aborted"}
        ]
        executions.extend(uses)
        plans.append(
            {
                "frozen_plan_ref": frozen_ref,
                "purpose": frozen["purpose"],
                "paths": paths,
                "started": bool(uses),
                "unfinished_executions": pending,
            }
        )
    return plans, executions


def _reuse(parents, packages, plans, executions):
    passed = {"root": set(), "child": set()}
    count = 0
    for execution in executions:
        if execution["purpose"] != "normal":
            continue
        for call in execution["calls"]:
            count += 1
            if "use_key" in call:
                passed["root" if call["path"] == "root" else "child"].add(call["use_key"])
    return {
        "package_count": len({p["package_ref"] for p in packages if not p["path"]}),
        "affected_package_count": len({p["package_ref"] for p in packages}),
        "parent_count": len({p["component_ref"] for p in parents if len(p["path"]) == 1}),
        "frozen_plan_count": sum(p["purpose"] == "normal" for p in plans),
        "executed_calls": count,
        "root_uses": sorted(passed["root"]),
        "child_uses": sorted(passed["child"]),
        "distinct_passed_uses": len(passed["root"] | passed["child"]),
    }


def dependency_impact(store, ref):
    """Return immutable uses of an identified dependency in execution and qualification."""

    def uses(value):
        if isinstance(value, dict):
            return any(uses(k) or uses(v) for k, v in value.items())
        if isinstance(value, list):
            return any(map(uses, value))
        return isinstance(value, str) and (value == ref or value == "urn:noema:check:" + ref)

    with store.read_transaction():
        plans, judgments, executions = [], [], []
        for (plan_ref,) in store.db.execute("SELECT ref FROM frozen_plans ORDER BY ref"):
            plan = store.get(plan_ref)
            found = False
            for path, manifest_ref in plan.get("dependencies", {}).items():
                manifest = store.get(manifest_ref)
                if ref != manifest_ref and not uses(manifest):
                    continue
                found = True
                plans.append(
                    {
                        "frozen_plan_ref": plan_ref,
                        "path": path,
                        "manifest_ref": manifest_ref,
                        "component_ref": manifest["component_ref"],
                        "realization_id": manifest["realization_id"],
                    }
                )
            if found:
                executions.extend(
                    {"execution_ref": row[0], "frozen_plan_ref": plan_ref}
                    for row in store.db.execute(
                        "SELECT ref FROM executions WHERE frozen=? ORDER BY ref", (plan_ref,)
                    )
                )
        for (judgment_ref,) in store.db.execute(
            "SELECT judgment_ref FROM qualification_observations ORDER BY seq"
        ):
            record = store.get(judgment_ref)
            manifest_ref = record.get("dependency_ref")
            if manifest_ref and (
                manifest_ref == ref
                or uses(store.get(manifest_ref))
                or ref == record.get("oracle_ref")
                or ref in record["material_refs"]
                or uses(record.get("observed", {}).get("measurement_dependencies", {}))
                or any(store.get(m)["blob_ref"] == ref for m in record["material_refs"])
            ):
                judgments.append(
                    {
                        "judgment_ref": judgment_ref,
                        "component_ref": record["component_ref"],
                        "realization_id": record["realization_id"],
                        "dependency_ref": manifest_ref,
                    }
                )
        report = {
            "dependency_ref": ref,
            "registry_key": store.snapshot(),
            "event_seq": store.governance_seq(),
            "plans": plans,
            "judgments": judgments,
            "executions": executions,
        }
        return dict(report, impact_ref=store.put(report))


def impact(store, payload):
    """Read one consistent view and retain it with immutable execution state references."""
    if "dependency_ref" in payload:
        return dependency_impact(store, payload["dependency_ref"])
    ref = payload["component_ref"]
    wanted = payload.get("realization_id")
    with store.read_transaction():
        snapshot = store.snapshot()
        manifest = store.get(snapshot)
        definitions = {row["ref"]: store.get(row["ref"]) for row in manifest["components"]}
        if ref not in definitions:
            raise Problem("reference_unavailable", f"Unknown Component {ref}")
        if wanted and wanted not in {r["id"] for r in definitions[ref]["realizations"]}:
            raise Problem("reference_unavailable", f"Unknown realization {wanted}")
        parents = _reverse_parents(definitions, ref, wanted)
        packages = _packaged_paths(store, manifest["packages"], ref, parents)
        plans, executions = _execution_paths(store, ref, wanted)
        events = []
        for row in store.db.execute(
            "SELECT seq,ref FROM governance_events WHERE kind='lifecycle' AND seq<=? ORDER BY seq",
            (manifest["governance_seq"],),
        ):
            event = store.get(row["ref"])
            if event["component_ref"] == ref:
                events.append(dict(event, event_ref=row["ref"], seq=row["seq"]))
        report = {
            "component_ref": ref,
            "registry_key": snapshot,
            "event_seq": manifest["governance_seq"],
            "parents": parents,
            "packages": packages,
            "plans": plans,
            "executions": executions,
            "events": events,
            "reuse": _reuse(parents, packages, plans, executions),
        }
        if wanted:
            report["realization_id"] = wanted
        return dict(report, impact_ref=store.put(report))


def usage(store, payload):
    report = impact(store, payload)
    return {
        key: report[key]
        for key in (
            "component_ref",
            "realization_id",
            "registry_key",
            "event_seq",
            "impact_ref",
            "reuse",
        )
        if key in report
    }
