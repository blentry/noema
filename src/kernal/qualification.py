"""Reproducible, independently checked qualification of pinned realizations."""

from __future__ import annotations

import json
from . import eligibility
from .evidence import predicate_key, measured_verdict, missing_acquisitions
from .eligibility import observations_for, typed_material, evidence_event as _event

from . import execution, qualification_scope, semantics
from .registration import validate_cases
from .store import Problem, digest

FINAL = {"passed", "failed", "regression"}


def _source_closure(store, component, implementation):
    refs = {component["provenance"]["ref"]}
    if implementation["kind"] == "bound":
        source = implementation["executor_digest"]
        refs.add(source)
        refs.update(implementation["binding"].get("modules", {}).values())
    if implementation["kind"] == "composite":
        for child in implementation["children"]:
            c = store.get(child["digest"])
            for r in c["realizations"]:
                if r["id"] == child.get("realization_id", r["id"]):
                    refs.update(_source_closure(store, c, r))
    return refs


def disposition(store, payload):
    ref = payload["judgment_ref"]
    if (
        not store.db.execute(
            "SELECT 1 FROM qualification_observations WHERE judgment_ref=?", (ref,)
        ).fetchone()
        or store.get(ref)["verdict"] != "fail"
    ):
        raise Problem(
            "invalid_request", "A disposition must reference a failed qualification judgment"
        )
    if not payload["reason"].strip():
        raise Problem("invalid_request", "Empty counterexample disposition reason")
    failure = store.get(ref)
    component = store.get(failure["component_ref"])
    qualification_scope.validate_scope(
        store, payload["scope"], (p["name"] for p in component["interface"]["inputs"])
    )
    if not qualification_scope.contains(store, failure["scope"], payload["scope"]):
        raise Problem("invalid_request", "Disposition must be within the failure scope")
    for evidence_ref in payload.get("evidence_refs", []):
        store.read(evidence_ref)
    event_ref = store.put(dict(payload, kind="disposition"))
    with store.transaction():
        _event(store, "disposition", event_ref)
    return {"judgment_ref": ref, "disposition_ref": event_ref, "registry_key": store.snapshot()}


def _native_material(store, ref, context):
    material = typed_material(store, ref)
    payload = store.read(material["blob_ref"])
    encoding = context.author(material.get("vocabulary_refs")).encoding(material["port"]["type"])
    if encoding == "bytes":
        return payload
    return json.loads(payload)


def _prepare(store, run, case):
    from .reports import planning_report

    component = store.get(case["component_ref"])
    try:
        report = planning_report(
            store,
            {
                "goal": case["goal"],
                "component": component,
                "material_refs": case["material_refs"],
                "registry_key": run["registry_key"],
            },
            {},
            qualification_realization=case["realization_id"],
        )
    except Problem as error:
        return None, {"stage": "plan", "code": error.code, "reason": str(error)}
    if report["status"] != "planned":
        return None, {
            "stage": "plan",
            "code": report["gaps"][0]["kind"] if report["gaps"] else "incomplete",
            "reason": "Case materials did not produce a complete plan",
            "report_ref": report["report_ref"],
        }
    try:
        frozen = execution.freeze(
            store,
            {
                "report_ref": report["report_ref"],
                "plan_ref": report["plan_ref"],
                "budget": {"wall_ms": 120000, "expansions": 10000},
            },
            qualification=True,
        )
    except Problem as error:
        return None, {
            "stage": "freeze",
            "code": error.code,
            "reason": str(error),
            "report_ref": report["report_ref"],
        }
    return frozen["frozen_plan_ref"], {}


def _record_case(store, run, case, actual):
    expected = case.get("expect", "pass")
    kind = actual["kind"]
    rejected = expected == "reject"
    expected_rejection = (
        rejected
        and kind == "rejected"
        and all(actual.get(k) == v for k, v in case["rejection"].items())
    )
    if kind == "blocked" or (kind == "rejected" and rejected and not expected_rejection):
        status, verdict = "blocked", "unknown"
    elif kind == "regression":
        status, verdict = "regression", "unknown"
    elif expected_rejection or (kind == "accepted" and not rejected):
        status, verdict = "passed", "pass"
    else:
        status, verdict = "failed", "fail"
    input_refs = {typed_material(store, ref)["port"]["name"]: ref for ref in case["material_refs"]}
    if (
        kind == "accepted"
        and case["goal"]["acceptance"]
        and any(
            c["check_ref"] == "urn:noema:check:population.success_fraction"
            for c in case["goal"]["acceptance"]
        )
        and actual.get("coverage_certificate", {}).get("method")
        != "finite_population_hypergeometric"
    ):
        status, verdict = "blocked", "unknown"
        actual = dict(
            actual,
            kind="blocked",
            stage="oracle",
            code="missing_sampling_design",
            reason="The population claim requires a certificate bound to the raw sample",
        )
    value_names = case["scope"].get("values", {}).keys()
    point = {
        kind: refs
        for kind, refs in (
            ("values", {n: r for n, r in input_refs.items() if n in value_names}),
            ("inputs", {n: r for n, r in input_refs.items() if n not in value_names}),
        )
        if refs
    }
    scope = actual.get("verified_scope", point or {"inputs": {}})
    record = {
        "kind": "qualification_judgment",
        "case_ref": digest(case),
        "qualification_ref": digest(run),
        "package_ref": run["package_ref"],
        "component_ref": case["component_ref"],
        "realization_id": case["realization_id"],
        "case_id": case["id"],
        "target": case["target"],
        "axis": case["axis"],
        "checker_ref": case["checker_ref"],
        "oracle_ref": case["oracle_ref"],
        "claims": case["goal"]["acceptance"],
        "scope": scope,
        "material_refs": case["material_refs"],
        "epoch_ref": run["epoch_ref"],
        "dependency_ref": run["dependencies"][case["id"]],
        "registry_key": run["registry_key"],
        "verdict": verdict,
        "positive": not rejected and status == "passed",
        "observed": actual,
        "conditions": sorted(set(actual.get("coverage_certificate", {}).get("premises", []))
                             | set(actual.get("conditions", []))),
    }
    # Each case outcome indexes the same assurance bundle shape as an actual execution.
    from .contracts import validate

    case_ref = store.put(case)
    scope_ref = store.put(scope)
    evidence = store.put(
        {"oracle_ref": case["oracle_ref"], "inputs": input_refs, "observation": actual}
    )
    statement = (
        "expected rejection" if rejected else " and ".join(c["check_ref"] for c in record["claims"])
    )
    bundle = {
        "claim": {
            "statement": statement,
            "scope": {"subject": case["component_ref"], "conditions": [case_ref, scope_ref]},
        },
        "claim_kind": "contract",
        "axis": case["axis"],
        "evidence": [
            {"kind": k, "blob_ref": evidence}
            for k in sorted({c["evidence_kind"] for c in record["claims"]})
        ],
        "judgment": {
            "checker_ref": case["checker_ref"].removeprefix("urn:noema:check:"),
            "epoch_ref": run["epoch_ref"],
            "grade": 2 if verdict in {"pass", "fail"} else 0,
            "verdict": "conditional" if verdict == "pass" and record["conditions"] else verdict,
            "conditions": record["conditions"],
            "reasons": [actual.get("reason") or actual.get("code") or status],
        },
    }
    validate("assurance", bundle)
    record["assurance_ref"] = store.put(bundle)
    ref = store.put(record)
    return {
        "id": case["id"],
        "required": case.get("required", True),
        "status": status,
        "judgment_ref": ref,
        **{k: v for k, v in actual.items() if k != "verified_scope"},
    }


def _run_case(store, run, case, frozen):
    case_key = digest([digest(run), case["id"]])
    job = execution.run(store, {"frozen_plan_ref": frozen}, case_key, qualification=True)
    exec_ref = job["execution_ref"]
    trace = execution.inspect(store, "trace", job)["trace"]
    if (trace["component_ref"], trace["realization_id"]) != (
        case["component_ref"],
        case["realization_id"],
    ):
        raise Problem("invalid_plan", "Qualification traced a different component or realization")
    observations = trace["judgments"]
    details = {
        "execution_ref": exec_ref,
        "frozen_plan_ref": frozen,
        "execution_judgments": [r["judgment_ref"] for r in observations],
        "outputs": trace["outputs"],
        "inputs": trace["inputs"],
    }
    status = trace["execution_status"]
    checker = case["checker_ref"].removeprefix("urn:noema:check:")
    component = store.get(case["component_ref"])
    impl = next(r for r in component["realizations"] if r["id"] == case["realization_id"])
    from .python_binding import call, checker_entry

    checker_source, checker_function, _, binding = checker_entry(store, checker)
    if {checker_source, *binding.get("modules", {}).values()} & _source_closure(
        store, component, impl
    ):
        return dict(
            details,
            kind="regression",
            stage="oracle",
            code="same_source",
            reason="The qualification checker is part of the target implementation",
        )
    if status != "succeeded":
        reason = trace["stop_reason"]
        if status != "failed":
            return dict(details, kind="blocked", stage="run", code=status, reason=reason)
        known_failures = [c for c in observations if c["verdict"] == "fail"]
        # A tool/checker exception, a missing oracle or an inconclusive judgment
        # cannot by itself contradict an engineering assertion.
        if reason.startswith("CheckFailed: "):
            reason = reason.removeprefix("CheckFailed: ")
        if known_failures and case.get("expect") == "reject":
            code = next(
                (
                    c["check_ref"]
                    for c in known_failures
                    if case["rejection"]["code"] == c["check_ref"]
                ),
                "claim_failed",
            )
            return dict(details, kind="rejected", stage="run", code=code, reason=reason)
        code = reason.split(":", 1)[0]
        if case.get("expect") == "reject" and case["rejection"] == {"stage": "run", "code": code}:
            return dict(details, kind="rejected", stage="run", code=code, reason=reason)
        if not known_failures or not trace["outputs"] or case.get("expect") == "reject":
            return dict(details, kind="blocked", stage="run", code=code, reason=reason)

    expected_criteria = {predicate_key(c) for c in case["goal"]["acceptance"]}
    actual_criteria = set()
    for obs in observations:
        claim = store.get(obs["claim_ref"])
        if claim["phase"] == "goal" and obs["verdict"] in {"pass", "conditional"}:
            actual_criteria.add(predicate_key(claim["predicate"]))
    with semantics.use(store, run["registry_key"], component.get("vocabulary_refs", [])) as context:
        values = {
            name: _native_material(store, ref, context) for name, ref in trace["outputs"].items()
        }
        material_inputs = {
            name: _native_material(store, ref, context) for name, ref in trace["inputs"].items()
        }
        params = {
            "reference": _native_material(store, case["oracle_ref"], context),
            "inputs": material_inputs,
            "scope": case["scope"],
            "component_ref": case["component_ref"],
            "realization_id": case["realization_id"],
        }
        answer = call(store, checker_source, checker_function, values, params, binding)
    if isinstance(answer, dict):
        if set(answer) not in ({"passed", "scope"}, {"passed", "scope", "certificate"}):
            raise Problem("invalid_request", "Checker must return passed and a verified scope")
        verified = answer["scope"]
        qualification_scope.validate_scope(
            store, verified, (p["name"] for p in component["interface"]["inputs"])
        )
        if not qualification_scope.contains(store, case["scope"], verified):
            raise Problem("invalid_request", "Checker's scope exceeds this case declaration")
        if not qualification_scope.contains(store, verified, {"inputs": trace["inputs"]}):
            raise Problem("invalid_request", "Checker's scope excludes the inputs it checked")
        if "certificate" in answer:
            from .coverage import affine_certificate, statistical_certificate

            cert = answer["certificate"]
            if answer["passed"] is not True or not isinstance(cert, dict):
                raise Problem("invalid_request", "Expected a positive coverage certificate")
            if cert.get("method") == "integer_affine":
                checked = affine_certificate(store, case, impl, verified, cert, material_inputs)
            elif cert.get("method") == "finite_population_hypergeometric":
                checked = statistical_certificate(
                    store, case, verified, cert, material_inputs, values
                )
            else:
                raise Problem("invalid_request", "Unsupported coverage certificate")
            details["coverage_certificate"] = checked
        elif not qualification_scope.contains(store, {"values": trace["inputs"]}, verified):
            if set(verified) != {"finite_inputs"} or answer["passed"] is not True:
                raise Problem(
                    "invalid_request", "An unsampled domain needs a checkable coverage certificate"
                )
            witnesses = []
            previous = observations_for(
                store,
                case["component_ref"],
                case["realization_id"],
                store.governance_seq(),
                case["target"],
            )
            for point in verified["finite_inputs"]:
                if point == trace["inputs"]:
                    continue
                witness = next(
                    (
                        ref
                        for ref, item in previous
                        if item["positive"]
                        and item["qualification_ref"] == digest(run)
                        and item["axis"] == case["axis"]
                        and item["claims"] == case["goal"]["acceptance"]
                        and item["observed"]["inputs"] == point
                    ),
                    None,
                )
                if not witness:
                    raise Problem(
                        "invalid_request", "Finite-domain certificate is missing a passed point"
                    )
                witnesses.append(witness)
            details["coverage_certificate"] = {
                "method": "finite_enumeration",
                "witness_refs": witnesses,
                "current_execution_ref": exec_ref,
            }
        details["verified_scope"] = answer["scope"]
        answer = answer["passed"]
    if case["axis"] == "validation":
        from .measurement import comparison, dependencies

        details["measurement_dependencies"] = dependencies(store, params["reference"])
        details["conditions"] = missing_acquisitions(store.get(r) for r in case["material_refs"])
        measured = comparison(store, case, values)
        opinion = "unknown" if type(answer) is not bool else ("supported" if answer else "refuted")
        decision = measured_verdict(opinion or "unknown", measured)
        answer = {"supported": True, "refuted": False, "unknown": None}[decision]
        details["measurement_comparison"] = {
            "verdict": "unknown" if answer is None else ("pass" if answer else "fail"),
            "oracle_ref": case["oracle_ref"],
        }
    if type(answer) is not bool:
        return dict(
            details,
            kind="blocked",
            stage="oracle",
            code="inconclusive",
            reason="Checker returned no decision",
        )
    if answer:
        if status != "succeeded" or not expected_criteria <= actual_criteria:
            return dict(
                details,
                kind="blocked",
                stage="run",
                code="claim_unestablished",
                reason="The execution did not establish all requested claims",
            )
        return dict(details, kind="accepted", stage="oracle", code="pass")
    return dict(
        details,
        kind="rejected",
        stage="oracle",
        code="oracle_mismatch",
        reason="Actual outputs failed independent reference check",
    )


def _run_info(store, ref):
    row = store.db.execute(
        "SELECT package_ref FROM qualification_runs WHERE ref=?", (ref,)
    ).fetchone()
    if not row:
        raise Problem("reference_unavailable", f"Unknown qualification run {ref}")
    return store.get(ref)


def _package_result(store, run):
    run_ref = digest(run)
    package = store.get(run["package_ref"])
    outcomes = []
    cutoff = store.governance_seq()
    dispositions = eligibility._dispositions(store, cutoff)
    counterexamples = set()
    for case in package["cases"]:
        row = store.db.execute(
            "SELECT outcome_ref FROM qualification_cases WHERE run_ref=? AND case_id=?",
            (run_ref, case["id"]),
        ).fetchone()
        outcome = (
            store.get(row[0])
            if row and row[0]
            else {
                "id": case["id"],
                "required": case.get("required", True),
                "status": "pending",
            }
        )
        if case.get("required", True):
            actual_scope = (
                store.get(outcome["judgment_ref"])["scope"]
                if "judgment_ref" in outcome
                else case["scope"]
            )
            for failed_ref, failure in observations_for(
                store, case["component_ref"], case["realization_id"], cutoff, case["target"]
            ):
                if (
                    failure["verdict"] != "fail"
                    or not eligibility.current_basis(store, failure)
                    or failure.get("axis", "verification") != case["axis"]
                    or (
                        case["target"] == "package" and failure["package_ref"] != run["package_ref"]
                    )
                    or not {predicate_key(c) for c in case["goal"]["acceptance"]}.intersection(
                        predicate_key(c) for c in failure["claims"]
                    )
                ):
                    continue
                overlap = qualification_scope.intersection(store, failure["scope"], actual_scope)
                if overlap is not None and not eligibility._disposed(
                    store, failed_ref, overlap, dispositions
                ):
                    counterexamples.add(failed_ref)
        outcomes.append(outcome)
    required = [row["status"] for row in outcomes if row["required"]]
    environment_matches = run["epoch_ref"] == eligibility.epoch(store) and all(
        run["dependencies"][c["id"]]
        == store.put(
            eligibility.dependency_manifest(
                store, c["component_ref"], c["realization_id"], c["checker_ref"]
            )
        )
        for c in package["cases"]
    )
    if not environment_matches:
        status = "needs_revalidation"
    elif counterexamples or "failed" in required:
        status = "failed"
    elif not required or "regression" in required or "blocked" in required:
        status = "blocked"
    elif "pending" in required:
        status = "running"
    else:
        status = "passed"
    return {
        "qualification_ref": run_ref,
        "package_ref": run["package_ref"],
        "registry_key": run["registry_key"],
        "epoch_ref": run["epoch_ref"],
        "environment_matches": environment_matches,
        "event_seq": cutoff,
        "status": status,
        "cases": outcomes,
        "counterexamples": sorted(counterexamples),
        "coverage": (
            "end_to_end"
            if any(
                c["target"] == "package"
                and c.get("required", True)
                and c.get("expect", "pass") == "pass"
                for c in package["cases"]
            )
            else "realizations"
        ),
    }


def qualify(store, payload, request_key):
    """Commit intent and plan before executing, then commit each case with its event."""
    if "qualification_ref" in payload:
        run_ref = payload["qualification_ref"]
        run = _run_info(store, run_ref)
    else:
        package_ref = payload["package_ref"]
        if not store.db.execute("SELECT 1 FROM packages WHERE ref=?", (package_ref,)).fetchone():
            raise Problem("reference_unavailable", "Qualification requires a registered Package")
        package = store.get(package_ref)
        if not any(
            c.get("required", True) and c.get("expect", "pass") == "pass"
            for c in package.get("cases", [])
        ):
            raise Problem(
                "invalid_request", "Package qualification requires a positive required case"
            )
        previous = store.db.execute(
            "SELECT ref,package_ref FROM qualification_runs WHERE request_key=?", (request_key,)
        ).fetchone()
        if previous:
            if previous["package_ref"] != package_ref:
                raise Problem("key_conflict", "This key started a different Package qualification")
            run_ref = previous["ref"]
            run = _run_info(store, run_ref)
        else:
            validate_cases(store, package)
            run = {
                "kind": "qualification_run",
                "package_ref": package_ref,
                "request_key": request_key,
                "registry_key": store.snapshot(),
                "epoch_ref": eligibility.epoch(store),
                "dependencies": {
                    c["id"]: store.put(
                        eligibility.dependency_manifest(
                            store, c["component_ref"], c["realization_id"], c["checker_ref"]
                        )
                    )
                    for c in package["cases"]
                },
            }
            run_ref = store.put(run)
            with store.transaction():
                store.db.execute(
                    "INSERT INTO qualification_runs VALUES(?,?,?)",
                    (run_ref, package_ref, request_key),
                )
    if _package_result(store, run)["status"] == "needs_revalidation":
        return _package_result(store, run)
    for case in store.get(run["package_ref"])["cases"]:
        row = store.db.execute(
            "SELECT frozen_ref,outcome_ref FROM qualification_cases WHERE run_ref=? AND case_id=?",
            (run_ref, case["id"]),
        ).fetchone()
        if row and row["outcome_ref"] and store.get(row["outcome_ref"])["status"] in FINAL:
            continue
        frozen = row["frozen_ref"] if row else None
        try:
            rejection = None
            if frozen is None:
                with store.transaction():
                    frozen, rejection = _prepare(store, run, case)
                    store.db.execute(
                        """INSERT INTO qualification_cases VALUES(?,?,?,NULL)
                           ON CONFLICT(run_ref,case_id) DO UPDATE SET frozen_ref=excluded.frozen_ref""",
                        (run_ref, case["id"], frozen),
                    )
            if rejection:
                expected = case.get("expect") == "reject"
                interface_errors = {
                    "interface_mismatch",
                    "guarantee_shortfall",
                    "spec_conflict",
                    "ambiguity",
                }
                kind = (
                    "rejected" if expected and rejection["code"] in interface_errors else "blocked"
                )
                actual = dict(rejection, kind=kind)
            else:
                actual = _run_case(store, run, case, frozen)
        except Exception as error:
            # A user's checker can fail before reaching a verdict; other tests may continue.
            actual = {
                "kind": "blocked",
                "stage": "qualification",
                "code": getattr(error, "code", "environment"),
                "reason": str(error),
            }
        outcome = _record_case(store, run, case, actual)
        outcome_ref = store.put(outcome)
        judgment = outcome["judgment_ref"]
        with store.transaction():
            seq = _event(store, "qualification", judgment)
            store.db.execute(
                "INSERT OR IGNORE INTO qualification_observations VALUES(?,?,?,?,?,?)",
                (
                    judgment,
                    seq,
                    run_ref,
                    case["component_ref"],
                    case["realization_id"],
                    case["target"],
                ),
            )
            store.db.execute(
                """INSERT INTO qualification_cases VALUES(?,?,?,?)
                   ON CONFLICT(run_ref,case_id) DO UPDATE SET outcome_ref=excluded.outcome_ref""",
                (run_ref, case["id"], frozen, outcome_ref),
            )
    return _package_result(store, run)


def inspect_qualification(store, payload):
    if "component_ref" in payload:
        ref = payload["component_ref"]
        c = store.get(ref)
        if store.component_ref(c["id"], c["version"]) != ref:
            raise Problem("reference_unavailable", "Unknown Component")
        requested = payload.get("realization_id")
        results = [
            dict(id=r["id"], **eligibility.eligibility(store, ref, r["id"], None, None))
            for r in c["realizations"]
            if requested is None or r["id"] == requested
        ]
        if not results:
            raise Problem("reference_unavailable", f"Unknown realization {requested}")
        return {
            "component_ref": ref,
            "status": "qualified"
            if all(r["status"] == "qualified" for r in results)
            else "unqualified",
            "realizations": results,
            "event_seq": store.governance_seq(),
        }
    if "qualification_ref" in payload:
        return _package_result(store, _run_info(store, payload["qualification_ref"]))
    ref = payload["package_ref"]
    latest = store.db.execute(
        "SELECT ref FROM qualification_runs WHERE package_ref=? ORDER BY rowid DESC LIMIT 1", (ref,)
    ).fetchone()
    if latest:
        return _package_result(store, _run_info(store, latest[0]))
    if not store.db.execute("SELECT 1 FROM packages WHERE ref=?", (ref,)).fetchone():
        raise Problem("reference_unavailable", f"Unknown Package {ref}")
    return {"package_ref": ref, "status": "untested", "cases": []}
