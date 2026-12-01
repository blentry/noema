"""Assess recorded project deliveries under the current acceptance revision."""

from fractions import Fraction
from importlib.resources import files

from . import project_search
from .evidence import accepted, holdout_identities
from . import eligibility
from . import project_runtime as runtime
from .store import digest


def basis(store, *, uses_library):
    """Pin both the scientific rules and the library evidence consulted by this task."""
    if not hasattr(store, "_project_rules"):
        store._project_rules = store.put(
            {
                "qualification": eligibility.epoch(store),
                **{
                    name: store.blob(files("kernal").joinpath(name).read_bytes())
                    for name in ("project_assessment.py", "project_runtime.py")
                },
            }
        )
    record = {"rules_ref": store._project_rules}
    if uses_library:
        record["governance_seq"] = store.governance_seq()
    return store.put(record)


def _judge(store, state, manifest, delivery, phase, check_time, consumed=()):
    route = delivery["route"]
    judgments = []
    development_refs = sorted(
        c["reference_ref"]
        for c in manifest["checks"]
        if c.get("reference_ref") and not c.get("holdout_refs")
    )
    for check in manifest["checks"]:
        if (phase == "final") != bool(check.get("holdout_refs")):
            continue
        # A local obligation is determined by its pinned checker, basis, delivery and
        # any final-sample exclusions. The global eligibility ledger has its own epoch.
        cache_key = digest(
            [
                store.put(delivery),
                store.put(check),
                state["basis_ref"],
                manifest["materials"],
                phase,
                sorted(consumed),
                development_refs if phase == "final" else [],
            ]
        )
        cached = bool(check.get("source_ref"))
        if cached and cache_key in state["assessment_cache"]:
            judgments.append(state["assessment_cache"][cache_key])
            continue
        check_time()
        checked = runtime.check_deliveries(
            store,
            manifest,
            route,
            delivery["outputs"],
            set(delivery["sources"]),
            set(consumed),
            phase=phase,
            checks=[check],
        )
        judgment = next(j for j in checked if j.get("claim") == check["id"])
        judgment = runtime.library_judgment(store, manifest, route, check, judgment)
        if cached:
            state["assessment_cache"][cache_key] = judgment
        judgments.append(judgment)
    return judgments


def assess(store, state, manifest, record, before_check):
    criteria = {c["id"]: c for c in manifest["checks"]}
    delivery = store.get(record["delivery_ref"])
    judgments = _judge(store, state, manifest, delivery, "development", before_check)
    for declaration in manifest["outputs"]:
        spec = project_search.port(declaration)
        name = spec.get("name", spec["type"])
        if not any(c["output"] == name for c in manifest["checks"]):
            judgments.append(
                {
                    "output": name,
                    "verdict": "unknown",
                    "reason": "Supply independent acceptance criteria",
                }
            )
    record.update(
        revision_ref=state["revision_ref"],
        judgments=judgments,
        status="selected" if all(accepted(j, criteria) for j in judgments) else "partial",
    )
    return record


def current(state):
    return [
        (i, attempt)
        for i, attempt in enumerate(state["attempts"])
        if attempt["revision_ref"] == state["revision_ref"]
    ]


def best(records, manifest):
    criteria = {c["id"]: c for c in manifest["checks"]}

    def rank(item):
        _, attempt = item
        return (
            attempt["status"] not in ("selected", "succeeded"),
            -sum(accepted(j, criteria) for j in attempt["judgments"]),
            Fraction(attempt["cost"]),
            -project_search.named_outputs(manifest, attempt["bindings"]),
            attempt["route_ref"],
        )

    return min((a for a in records if a[1].get("delivery_ref")), key=rank, default=None)


def selection_key(store, manifest, delivery):
    route = delivery["route"]
    return digest(
        {
            "target": manifest["target"],
            "outputs": manifest["outputs"],
            "criteria": manifest["checks"],
            "dependencies": delivery["dependencies"],
            "inputs": manifest["materials"],
            "steps": {i: project_search.definition(manifest, route, i) for i in route["order"]},
            "parameters": route["parameters"],
            "bindings": route["bindings"],
            "delivered": delivery["outputs"],
        }
    )


def reserve_samples(store, selection, checks):
    """Consume the first unused acquisition per check before revealing it to the checker."""
    unavailable = set()
    for check in checks:
        for ref in check.get("holdout_refs", []):
            keys = holdout_identities(store, check, ref)
            if any(
                row[0] != selection
                for key in keys
                for row in store.db.execute(
                    "SELECT selection FROM final_samples WHERE identity=?", (key,)
                )
            ):
                unavailable.update(keys)
                unavailable.add(ref)
                continue
            store.db.executemany(
                "INSERT OR IGNORE INTO final_samples VALUES(?,?)",
                ((key, selection) for key in keys),
            )
            break
    return unavailable


def finish(store, state, manifest, save, check_time):
    rows = current(state)
    chosen = best(rows, manifest)
    state.update(outputs={}, judgments=[], optimal=None, gaps=[])
    if not chosen:
        if state["frontier"] or state["unresolved"]:
            state.update(
                status="unknown",
                gaps=[
                    {"kind": "budget_shortfall" if state["frontier"] else "unresolved_parameters"}
                ],
            )
        elif state["missing"]:
            state.update(status="waiting", gaps=state["missing"])
        else:
            state.update(
                status="blocked",
                gaps=[
                    {
                        "kind": "no_feasible_route",
                        "detail": "No successful delivery in the declared trials",
                    }
                ],
            )
        return
    i, record = chosen
    state.update(outputs=record["outputs"], judgments=record["judgments"])
    if record["status"] == "selected":
        holdouts = [c for c in manifest["checks"] if c.get("holdout_refs")]
        if holdouts:
            check_time()
            if state["frontier"] and manifest.get("optimize"):
                state.update(
                    status="unknown",
                    gaps=[
                        {
                            "kind": "budget_shortfall",
                            "detail": "Selection is pending before final evaluation",
                        }
                    ],
                )
                return
            delivery = store.get(record["delivery_ref"])
            selection = selection_key(store, manifest, delivery)
            with store.transaction():
                state["selection"] = selection
                unavailable = reserve_samples(store, selection, holdouts)
                save(store, state)
            judgments = record["judgments"] + _judge(
                store, state, manifest, delivery, "final", check_time, unavailable
            )
        else:
            judgments = record["judgments"]
        criteria = {c["id"]: c for c in manifest["checks"]}
        passed = bool(judgments) and all(accepted(j, criteria) for j in judgments)
        record = dict(record, judgments=judgments, status="succeeded" if passed else "partial")
        state["attempts"][i] = record
        state.update(judgments=judgments)
    state["status"] = record["status"]
    if state["status"] == "succeeded":
        if manifest.get("optimize"):
            value = Fraction(record["cost"])
            state["optimal"] = (
                not state["unresolved"]
                and not state["frontier"]
                and all(Fraction(c["cost"]) >= value for c in state["candidates"])
                and all(
                    Fraction(a["cost"]) >= value
                    or any(j["verdict"] == "refuted" for j in a["judgments"])
                    for _, a in rows
                )
            )
    else:
        criteria = {c["id"]: c for c in manifest["checks"]}
        state["gaps"] = [
            {"kind": "missing_evidence", "output": j["output"], "detail": j["reason"]}
            for j in state["judgments"]
            if not accepted(j, criteria)
        ]
