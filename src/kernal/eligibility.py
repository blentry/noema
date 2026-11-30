"""Read recorded evidence to decide which component uses it supports."""

from importlib.resources import files
from . import qualification_scope, semantics
from .environment import runtime_environment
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
                "scope_rules": store.blob(
                    files("kernal").joinpath("qualification_scope.py").read_bytes()
                ),
                "qualification": store.blob(
                    files("kernal").joinpath("qualification.py").read_bytes()
                ),
            }
        )
    return store._qualification_epoch


def claim_key(claim):
    return digest({"check_ref": claim["check_ref"], "parameters": claim.get("parameters", {})})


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
    claims = {claim_key(claim) for claim in observation["claims"]}
    required = {
        case["id"]
        for case in package.get("cases", [])
        if case["target"] == "realization"
        and case["component_ref"] == observation["component_ref"]
        and case["realization_id"] == observation["realization_id"]
        and case.get("required", True)
        and case.get("expect") == "reject"
        and claims.intersection(claim_key(c) for c in case["goal"]["acceptance"])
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
    required = {claim_key(c): c for c in claims}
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
            claim_key(c)
            for c in record["claims"]
            if claim_key(c) in required
            and c.get("min_grade", 0) >= required[claim_key(c)].get("min_grade", 0)
            and c.get("evidence_kind")
            == required[claim_key(c)].get("evidence_kind", c.get("evidence_kind"))
        }
        if not matches or not qualification_scope.contains(store, record["scope"], relevant_scope):
            continue
        if record["epoch_ref"] != epoch(store):
            stale.append(ref)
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
        "counterexamples": counterexamples,
        "stale_refs": stale,
        "uncovered_claims": [required[key] for key in required if key not in supported],
    }
