"""Read recorded evidence to decide which component uses it supports."""

from importlib.resources import files
from . import qualification_scope, semantics
from .evidence import predicate_key, matches_obligation
from .environment import runtime_environment, dependency_manifest
from .store import Problem, digest


def epoch(store):
    # Shared lookup within a dispatcher invocation. A new CLI/MCP call opens a new Store.
    if not hasattr(store, "_qualification_epoch"):
        store._qualification_epoch = store.put(
            {
                "runtime": runtime_environment(),
                "semantics": semantics.rules_ref(store),
                "eligibility_rules": store.blob(
                    files("kernal").joinpath("eligibility.py").read_bytes()
                ),
                "evidence_rules": store.blob(files("kernal").joinpath("evidence.py").read_bytes()),
                "coverage_rules": store.blob(files("kernal").joinpath("coverage.py").read_bytes()),
                "measurement_rules": store.blob(
                    files("kernal").joinpath("measurement.py").read_bytes()
                ),
                "scope_rules": store.blob(
                    files("kernal").joinpath("qualification_scope.py").read_bytes()
                ),
                "qualification": store.blob(
                    files("kernal").joinpath("qualification.py").read_bytes()
                ),
            }
        )
    return store._qualification_epoch


def evidence_event(store, kind, ref):
    store.db.execute("INSERT OR IGNORE INTO governance_events(kind,ref) VALUES(?,?)", (kind, ref))
    return store.db.execute(
        "SELECT seq FROM governance_events WHERE kind=? AND ref=?", (kind, ref)
    ).fetchone()[0]


def current_basis(store, record):
    if record["epoch_ref"] != epoch(store):
        return False
    if "dependency_ref" not in record:
        return True
    return record["dependency_ref"] == store.put(
        dependency_manifest(
            store, record["component_ref"], record["realization_id"], record.get("checker_ref")
        )
    )


def record_counterexamples(store, node, inputs, judgments, purpose):
    """Record definite failures from completed executions in the qualification evidence index."""
    if purpose not in {"normal", "exploratory"}:
        return
    for judgment in judgments:
        if judgment["verdict"] != "fail":
            continue
        claim = store.get(judgment["claim_ref"])
        if claim["phase"] not in {"post", "goal", "system"}:
            continue
        predicate = claim["predicate"]
        actual_axis = judgment["axis"]
        if predicate.get("axis", actual_axis) != actual_axis:
            continue
        component_ref, realization = node["component_ref"], node["realization_id"]
        record = {
            "kind": "execution_counterexample",
            "component_ref": component_ref,
            "realization_id": realization,
            "execution_ref": claim["execution_ref"],
            "execution_judgment_ref": judgment["judgment_ref"],
            "assurance_ref": judgment["judgment_ref"],
            "qualification_ref": None,
            "package_ref": None,
            "case_id": None,
            "axis": actual_axis,
            "target": "realization",
            "claims": [
                dict(
                    predicate, min_grade=judgment["grade"], evidence_kind=judgment["evidence_kind"]
                )
            ],
            "checker_ref": predicate["check_ref"],
            "epoch_ref": epoch(store),
            "dependency_ref": store.put(
                dependency_manifest(store, component_ref, realization, predicate["check_ref"])
            ),
            "scope": {"inputs": dict(inputs)},
            "material_refs": list(inputs.values()),
            "positive": False,
            "verdict": "fail",
        }
        ref = store.put(record)
        seq = evidence_event(store, "execution_counterexample", ref)
        store.db.execute(
            "INSERT OR IGNORE INTO qualification_observations VALUES(?,?,?,?,?,?)",
            (ref, seq, claim["execution_ref"], component_ref, realization, "realization"),
        )


def typed_material(store, ref):
    descriptor = store.get(ref)
    if not isinstance(descriptor, dict) or descriptor.get("kind") != "material":
        raise Problem("invalid_request", f"Expected a typed qualification material at {ref}")
    return descriptor


def _dispositions(store, cutoff):
    return [
        store.get(row[0])
        for row in store.db.execute(
            "SELECT ref FROM governance_events WHERE kind='disposition' AND seq<=? ORDER BY seq",
            (cutoff,),
        )
    ]


def observations_for(store, component_ref, realization_id, cutoff, target="realization"):
    rows = store.db.execute(
        """SELECT judgment_ref FROM qualification_observations
           WHERE component_ref=? AND realization_id=? AND target=? AND seq<=? ORDER BY seq""",
        (component_ref, realization_id, target, cutoff),
    )
    return [(row[0], store.get(row[0])) for row in rows]


def _disposed(store, observation_ref, relevant_scope, dispositions):
    return any(
        event["judgment_ref"] == observation_ref
        and qualification_scope.contains(store, event["scope"], relevant_scope)
        for event in dispositions
    )


def _boundaries_passed(store, observation, observations):
    """Use only the same run's boundary cases for the same implementation and claims."""
    package = store.get(observation["package_ref"])
    claims = {predicate_key(claim) for claim in observation["claims"]}
    required = {
        case["id"]
        for case in package.get("cases", [])
        if case["target"] == "realization"
        and case["component_ref"] == observation["component_ref"]
        and case["realization_id"] == observation["realization_id"]
        and case.get("required", True)
        and case.get("expect") == "reject"
        and claims.intersection(predicate_key(c) for c in case["goal"]["acceptance"])
    }
    passing = {
        entry["case_id"]
        for _, entry in observations
        if entry["qualification_ref"] == observation["qualification_ref"]
        and entry["verdict"] == "pass"
    }
    return required <= passing


def eligibility(store, component_ref, realization_id, claims, materials, *, seq=None):
    cutoff = store.governance_seq() if seq is None else seq
    if claims is None:
        claims = store.get(component_ref)["contract"]["post"]
    required = {digest(c): c for c in claims}
    dispositions = _dispositions(store, cutoff)
    observations = observations_for(store, component_ref, realization_id, cutoff)
    if materials is None and observations:
        # A card can advertise all claims only at one common, witnessed use.
        # Cross-field constraints might overlap on paper but have no possible joint input.
        witnesses = {tuple(sorted(record["material_refs"])) for _, record in observations}
        summaries = []
        for refs in sorted(witnesses):
            actual = {typed_material(store, ref)["port"]["name"]: ref for ref in refs}
            summaries.append(_at_inputs(store, required, dispositions, observations, actual))
        priority = {"qualified": 0, "challenged": 1, "needs_revalidation": 2, "unqualified": 3}
        best = min(summaries, key=lambda r: (priority[r["status"]], len(r["uncovered_claims"])))
        best["counterexamples"] = sorted({ref for r in summaries for ref in r["counterexamples"]})
        return best
    return _at_inputs(store, required, dispositions, observations, materials or {})


def _at_inputs(store, required, dispositions, observations, materials):
    supported = set()
    counterexamples, evidence, stale = [], [], []
    relevant_scope = {"inputs": materials}
    for ref, record in observations:
        matches = {
            key for key, requirement in required.items()
            if any(matches_obligation(requirement, claim, record["axis"]) for claim in record["claims"])
            and (not record.get("conditions") or "min_grade" not in requirement
                 or requirement.get("accept_conditional", False))
        }
        if not matches or not qualification_scope.contains(store, record["scope"], relevant_scope):
            continue
        if not current_basis(store, record):
            stale.append(ref)
            continue
        if record["verdict"] == "pass" and record["positive"]:
            revoked = []
            for failed_ref, failure in observations:
                if failure["verdict"] != "fail" or failure.get("axis") != record.get("axis"):
                    continue
                if not any(
                    predicate_key(required[key]) == predicate_key(claim)
                    for key in matches for claim in failure["claims"]
                ):
                    continue
                overlap = qualification_scope.intersection(store, record["scope"], failure["scope"])
                if (
                    overlap is not None
                    and current_basis(store, failure)
                    and not _disposed(store, failed_ref, overlap, dispositions)
                ):
                    revoked.append(failed_ref)
            if revoked:
                counterexamples.extend(revoked)
                continue
        if record["verdict"] == "fail" and not _disposed(store, ref, relevant_scope, dispositions):
            counterexamples.append(ref)
        elif (
            record["verdict"] == "pass"
            and record["positive"]
            and _boundaries_passed(store, record, observations)
        ):
            supported.update(matches)
            evidence.append(ref)
    status = "unqualified"
    if counterexamples:
        status = "challenged"
    elif required and required.keys() <= supported:
        status = "qualified"
    elif stale:
        status = "needs_revalidation"
    return {
        "status": status,
        "evidence_refs": evidence,
        "counterexamples": sorted(set(counterexamples)),
        "stale_refs": stale,
        "uncovered_claims": [required[key] for key in required if key not in supported],
    }
