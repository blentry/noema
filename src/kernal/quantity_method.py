"""Goal-directed quantity adoption with separately scoped scientific checks."""

import base64
import hashlib
import time
from copy import deepcopy
from pathlib import Path

from .empirical import evaluate_model, read_observations
from .methods import MethodCapability, MethodOutcome
from .mmt_worker import WorkerTransportError
from .quantity_input import FAMILY
from .quantity_math import (adapt_model, affine_range, approximation_bound,
                            check_affine_equivalence, check_approximation_bound,
                            check_model_adaptation, exact, parse_exact, propagate_affine)
from .semantic_session import SemanticSession, digest, merge_files
from .state import Ref, ResearchError
from .quantity_provenance import merge_provenance


def _check(role, assessment="supported", basis_type="method_support", **details):
    return {"role": role, "assessment": assessment, "basis_type": basis_type, **details}


def _describe(session, ref, category):
    value = session.rpc("quantity.describe", {"ref": ref})
    if value.get("category") != category:
        raise ResearchError(f"{ref} is not a quantity {category}")
    return {k: v for k, v in value.items() if k not in ("operation_status", "diagnostics", "input_refs")}


def _generated(model, files):
    """Save an independently parseable native definition of the adopted model."""
    key = digest({k: model[k] for k in ("input", "output", "subject", "environment", "slope", "intercept", "domain")})
    namespace = "http://noema.local/quantity-result/" + key
    archive = "Noema/quantity-" + key
    refs = [model["input"]["ref"], model["output"]["ref"], model["subject"], model["environment"]]
    namespaces = sorted({ref.split("?")[0] for ref in refs})
    aliases = {uri: "s" + str(i) for i, uri in enumerate(namespaces)}
    names = [aliases[r.split("?")[0]] + "?" + "?".join(r.split("?")[1:]) for r in refs]
    def rational(value):
        n = parse_exact(value)
        return f"(rat {n.numerator} {n.denominator})"
    body = "affine " + " ".join(names + [rational(model[k]) for k in ("slope", "intercept")]
                                      + [rational(x) for x in model["domain"]])
    source = (f"namespace {namespace}❚\nimport qty http://noema.local/quantities❚\n"
              + "".join(f"import {alias} {uri}❚\n" for uri, alias in aliases.items())
              + "theory Result : http://cds.omdoc.org/urtheories?LF =\n include qty?Core ❙\n"
              + "".join(f" include {aliases[ns]}?{theory} ❙\n" for ns, theory in sorted({tuple(r.split("?")[:2]) for r in refs}))
              + f" model : AffineModel ❘ = {body} ❙\n❚\n")
    existing = [f for f in files if f["archive"] == archive]
    if existing:
        saved = next((f for f in existing if f["path"] == "source/result.mmt"), None)
        if saved is None or base64.b64decode(saved["bytes_base64"]).decode() != source:
            raise ResearchError("generated quantity identity conflicts with saved native definition")
        return namespace + "?Result?model", files, []
    additions = []
    dependencies = ",".join(sorted({f["archive"] for f in files}))
    for path, text in (("META-INF/MANIFEST.MF", f"id: {archive}\ncontent-base: {namespace}\ndependencies: {dependencies}\n"),
                       ("source/result.mmt", source)):
        raw = text.encode()
        additions.append({"archive": archive, "path": path, "sha256": hashlib.sha256(raw).hexdigest(),
                          "bytes_base64": base64.b64encode(raw).decode()})
    return namespace + "?Result?model", merge_files(files, additions), additions


class QuantityResearchMethod:
    def describe(self):
        files = sorted(Path(__file__).parent.glob("quantity*.py")) + [Path(__file__).with_name("empirical.py")]
        version = digest([{"path": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files])
        return MethodCapability("quantity-research", "1+" + version, FAMILY,
                                "rational affine real quantities",
                                ("discover", "adapt", "approximation", "uncertainty", "evaluate_observations"),
                                ("native typed quantities", "explicit physical scope"),
                                ("supported", "counterexample", "unknown", "unsupported", "failed"),
                                ("method_support", "empirical_support"),
                                ("finite affine domain", "finite empirical observations", "no probability coverage inference"))

    def ready(self, request):
        return request.family == FAMILY

    def handle(self, request):
        spec = request.contents["spec"]
        search = request.contents["quantity_search"]
        previous = search["previous"]
        progress = deepcopy(previous["record"]["progress"]) if previous else {}
        if progress.get("corpus_key") != search["corpus_key"]:
            progress = {"corpus_key": search["corpus_key"], "phase": "discover", "source_index": 0,
                        "offset": 0, "candidates": [], "candidate_index": 0, "failures": []}
        if progress.get("retryable") and request.timeout_ms > progress.get("budget", 0):
            progress["done"] = False
            if progress.get("retry_sources"):
                progress.update(phase="discover", source_index=min(progress["retry_sources"]), offset=0)
                progress["retry_sources"] = []
            elif progress.get("retry_candidates"):
                progress["candidate_index"] = min(progress["retry_candidates"])
            progress["retry_candidates"] = []
        baseline = deepcopy(progress)
        progress.update(budget=request.timeout_ms, retryable=bool(progress.get("retry_sources") or progress.get("retry_candidates")))
        paths = sorted(Path(__file__).parent.glob("quantity*.py")) + [Path(__file__).with_name("empirical.py")]
        paths += sorted(Path(__file__).parent.glob("worker/src/main/scala/noema/*.scala"))
        record = {"role": "StudyRecord", "family": FAMILY, "schema": 1,
                  "input_refs": {k: r.json() for k, r in request.refs.items()},
                  "files": spec["files"], "worker": [], "checks": [], "open_obligations": [],
                  "diagnostics": [], "progress": progress,
                  "implementation_sources": [{"path": str(p.relative_to(Path(__file__).parent)),
                      "text": p.read_text(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]}
        imports = []
        if previous:
            record["previous_evidence_refs"] = [previous["ref"]]
            imports.append(Ref(**previous["ref"]))
        deadline = time.monotonic() + request.timeout_ms / 1000
        outcome, candidate = "inconclusive", None
        status, reason = "completed", "research_in_progress"
        try:
            if progress["phase"] == "discover":
                reason = self._discover(spec, search, progress, record, deadline)
            elif progress["candidate_index"] < len(progress["candidates"]):
                entry = progress["candidates"][progress["candidate_index"]]
                candidate = self._evaluate(request, entry, record, deadline)
                progress["candidate_index"] += 1
                if record.get("acceptance") and all(record["acceptance"].values()):
                    outcome, reason = "answered", "quantity_target_accepted"
                    progress["done"] = True
                else:
                    reason = "quantity_obligations_open"
                    progress["failures"].append({"model": entry["model"]["ref"],
                        "checks": record["checks"], "open_obligations": record["open_obligations"]})
                    if any(c["assessment"] == "counterexample" for c in record["checks"]):
                        outcome = "candidate_refuted"
                    elif candidate:
                        outcome = "conditional_result"
                    if any(c.get("solver", {}).get("result") == "unknown" for c in record["checks"]):
                        progress["retryable"] = True
                        progress.setdefault("retry_candidates", []).append(progress["candidate_index"] - 1)
                source = entry["source"]
                if source.get("source_ref"):
                    imports += [Ref(**r) for r in [source["source_ref"], *source.get("judgment_refs", []), *source.get("evidence_refs", [])]]
                    record["source_result_ref"] = source["source_ref"]
                    record["source_evidence_refs"] = source.get("evidence_refs", [])
                if progress["candidate_index"] >= len(progress["candidates"]):
                    progress["done"] = True
            else:
                reason = "no_supported_quantity_candidate"
                progress["done"] = True
                record["open_obligations"] = [{"kind": "model_discovery", "assessment": "unknown"}]
        except (TimeoutError, WorkerTransportError, OSError) as exc:
            progress = baseline | {"retryable": True, "budget": request.timeout_ms}
            if progress["phase"] == "discover":
                progress.setdefault("retry_sources", []).append(progress["source_index"])
                progress["source_index"] += 1
                progress["offset"] = 0
                if progress["source_index"] >= len(search["sources"]):
                    progress["phase"] = "evaluate"
                progress["done"] = progress["phase"] == "evaluate" and not progress["candidates"]
            else:
                progress.setdefault("retry_candidates", []).append(progress["candidate_index"])
                progress["candidate_index"] += 1
                progress["done"] = progress["candidate_index"] >= len(progress["candidates"])
            record["progress"] = progress
            record.pop("acceptance", None)
            record["open_obligations"].append({"kind": "execution", "assessment": "unknown"})
            record["diagnostics"].append({"category": "worker", "message": str(exc)})
            status, reason, candidate, outcome = "failed", "quantity_execution_incomplete", None, "inconclusive"
        except (ResearchError, ValueError) as exc:
            record.pop("acceptance", None)
            record["diagnostics"].append({"category": "quantity", "message": str(exc)})
            record["open_obligations"].append({"kind": "unsupported_semantics", "assessment": "unknown", "reason": str(exc)})
            if progress["phase"] == "evaluate":
                progress["candidate_index"] += 1
                progress["done"] = progress["candidate_index"] >= len(progress["candidates"])
            else:
                progress["done"] = True
            status, reason, candidate, outcome = "unsupported", "quantity_semantics_unavailable", None, "inconclusive"
        record["outcome"] = {"operation_status": status, "contribution": outcome, "reason": reason,
                             "obligations": record["open_obligations"], "open_conditions": record["open_obligations"]}
        local = lambda name: {"local_id": name}
        declarations = [{"local_id": "quantity_record", "kind": "evidence", "content": record}]
        results, judgments = [], []
        if candidate is not None:
            declarations.append({"local_id": "quantity_model", "kind": "knowledge", "content": candidate})
            results.append("quantity_model")
            for i, check in enumerate(record["checks"]):
                name = "quantity_judgment_" + str(i)
                declarations.append({"local_id": name, "kind": "judgment", "target_ref": local("quantity_model"),
                    "assessment": check["assessment"], "claim": check["role"],
                    "basis_refs": [local("quantity_record")], "content": check})
                judgments.append(name)
            if record.get("source_result_ref"):
                declarations.append({"local_id": "quantity_adoption", "kind": "semantic_relation",
                    "relation_type": "checked_quantity_adoption",
                    "explanation": "New use is evaluated against the current target; source judgments retain their own scopes.",
                    "participants": [{"role": "source", "ref": record["source_result_ref"]},
                        {"role": "result", "ref": local("quantity_model")},
                        {"role": "problem", "ref": request.problem_ref.json()}],
                    "basis_refs": [local("quantity_record")], "content": {"open_obligations": record["open_obligations"]}})
        return MethodOutcome(status, outcome, reason.replace("_", " "), tuple(declarations),
                             tuple(results), ("quantity_record",), tuple(judgments), reason=reason,
                             imported_refs=tuple(dict.fromkeys(imports)))

    def _discover(self, spec, search, progress, record, deadline):
        if progress["source_index"] >= len(search["sources"]):
            progress["phase"] = "evaluate"
            return "quantity_discovery_complete"
        source = search["sources"][progress["source_index"]]
        try:
            files = merge_files(spec["files"], source["files"])
            record["files"] = files
            with SemanticSession(files, deadline, record) as session:
                if source.get("model_ref"):
                    models = [_describe(session, source["model_ref"], "model")]
                    complete = True
                else:
                    page = session.rpc("quantity.discover", {"offset": progress["offset"], "limit": 16})
                    record["diagnostics"].extend(page["diagnostics"])
                    models, complete = page["candidates"], page["complete"]
                    progress["offset"] = page["next_offset"]
                seen = {digest({"model": c["model"], "source_ref": c["source"].get("source_ref")}) for c in progress["candidates"]}
                for model in models:
                    if model["ref"] == spec["quantity"].get("reference", {}).get("ref"):
                        continue
                    key = digest({"model": model, "source_ref": source.get("source_ref")})
                    if key not in seen:
                        progress["candidates"].append({"model": model, "files": files, "source": source})
        except ResearchError as exc:
            record["diagnostics"].append({"category": "quantity_discovery", "message": str(exc)})
            complete = True
        if complete:
            progress["source_index"] += 1
            progress["offset"] = 0
        if progress["source_index"] >= len(search["sources"]):
            progress["phase"] = "evaluate"
        return "quantity_candidates_discovered"

    def _evaluate(self, request, entry, record, deadline):
        spec, source = request.contents["spec"], entry["model"]
        q, goal = spec["quantity"], spec["goal"]
        record["files"] = entry["files"]
        with SemanticSession(entry["files"], deadline, record) as session:
            input_port = _describe(session, q["input_port"], "port")
            output_port = _describe(session, q["output_port"], "port")
            _describe(session, q["subject"], "subject")
            _describe(session, q["environment"], "environment")
            source = _describe(session, source["ref"], "model")
            if source["subject"] != q["subject"] or source["environment"] != q["environment"]:
                record["checks"].append(_check("physical_context", "unknown", source=source["ref"]))
                record["open_obligations"].append({"kind": "physical_context", "assessment": "unknown"})
                return {"role": "QuantityCandidate", "model": source}
            adapted = adapt_model(source, input_port, output_port, q["domain"])
            from .quantity_context import definition_key
            source_key = definition_key(source)
            known = request.contents["quantity_search"]["training"].get(source_key, {})
            provenance = merge_provenance(entry["source"], known)
            training_ids = set(entry["source"].get("training_observation_ids", []))
            training_materials = set(entry["source"].get("training_material_sha256", []))
            training_ids.update(known.get("training_observation_ids", []))
            training_materials.update(known.get("training_material_sha256", []))
            adapted["training_observation_ids"] = sorted(training_ids)
            numerical = check_model_adaptation(source, adapted, input_port, output_port, q["domain"], session.remaining())
            record["checks"].append(_check("exact_quantity_adaptation",
                "supported" if numerical["result"] == "unsat" else "unknown", solver=numerical,
                scope={"kind": "model_definition", "domain": q["domain"], "subject": q["subject"],
                       "environment": q["environment"], "input_port": q["input_port"], "output_port": q["output_port"]}))
            if "reference" in q:
                reference = _describe(session, q["reference"]["ref"], "model")
                if reference["subject"] != q["subject"] or reference["environment"] != q["environment"]:
                    record["checks"].append(_check("reference_context", "unknown"))
                else:
                    reference = adapt_model(reference, input_port, output_port, q["domain"])
                    bounded = approximation_bound(adapted, reference, q["domain"], q["reference"]["max_error"])
                    solver = check_approximation_bound(adapted, reference, q["domain"], q["reference"]["max_error"], session.remaining())
                    expected = "unsat" if bounded["assessment"] == "supported" else "sat"
                    assessment = bounded["assessment"] if solver["result"] == expected else "unknown"
                    record["checks"].append(_check("deterministic_model_approximation", assessment,
                        calculation=bounded, solver=solver, reference=q["reference"]["ref"],
                        scope={"kind": "model_to_model", "domain": q["domain"], "reality_claimed": False}))
            if "output_range" in q:
                image = [exact(x) for x in affine_range(adapted["slope"], adapted["intercept"], q["domain"])]
                lo, hi = map(parse_exact, q["output_range"])
                supported = lo <= parse_exact(image[0]) <= parse_exact(image[1]) <= hi
                record["checks"].append(_check("output_range", "supported" if supported else "counterexample",
                                                image=image, required=q["output_range"], domain=q["domain"]))
            if "uncertainty" in q:
                u = q["uncertainty"]
                propagation = propagate_affine(adapted["slope"], adapted["intercept"], u["means"], u["covariance"])
                support = u.get("input_support")
                valid = support is not None and bool(u.get("support_basis")) and (
                    parse_exact(q["domain"][0]) <= parse_exact(support[0]) <= parse_exact(u["means"][0])
                    <= parse_exact(support[1]) <= parse_exact(q["domain"][1]))
                if valid:
                    low, high = map(parse_exact, support)
                    mean = parse_exact(u["means"][0])
                    # E[(X-low)(high-X)] >= 0 implies this necessary variance bound.
                    valid = parse_exact(u["covariance"][0][0]) <= (high - mean) * (mean - low)
                estimated = provenance.get("parameter_origin") == "estimated"
                if estimated:
                    valid = valid and u.get("coefficient_treatment") == "fixed_estimates"
                    propagation.update(parameter_uncertainty="not_evaluated",
                        coefficient_treatment="fixed_point_estimates",
                        excluded_contributions=["parameter_estimation_uncertainty"],
                        total_measurement_uncertainty_claimed=False)
                if u.get("coefficient_treatment") == "total_measurement":
                    valid = False
                record["checks"].append(_check("affine_uncertainty_propagation", "supported" if valid else "unknown",
                    calculation=propagation, input_support=support, support_basis=u.get("support_basis"), source=u["source"],
                    scope={"kind": "given_moments", "coverage_probability_claimed": False}))
            if "observations" in q:
                metadata = deepcopy(q["observations"])
                for field in ("input_port", "output_port"):
                    metadata[field] = _describe(session, metadata[field], "port")
                raw = request.material_paths["observations"].read_bytes()
                record["observation_material"] = {"ref": request.refs["observations"].json(),
                    "sha256": hashlib.sha256(raw).hexdigest(), "bytes_base64": base64.b64encode(raw).decode()}
                rows = read_observations(raw)
                metadata["training_observation_ids"] = sorted(set(metadata.get("training_observation_ids", [])) | training_ids)
                if hashlib.sha256(raw).hexdigest() in training_materials:
                    metadata["used_for_model_building"] = True
                evaluated = evaluate_model(adapted, rows, metadata, domain=q["domain"],
                    tolerance=metadata["tolerance"], require_measured=metadata.get("require_measured", False),
                    require_holdout=metadata.get("require_holdout", False))
                record["checks"].append(_check("finite_observation_agreement", evaluated["assessment"],
                    evaluated["basis_type"], evaluation=evaluated, scope=evaluated.get("scope")))
                training_ids.update(metadata["training_observation_ids"])
                if metadata["used_for_model_building"]:
                    training_ids.update(row["id"] for row in rows)
                    training_materials.add(hashlib.sha256(raw).hexdigest())
            if q["claim"] not in {"model_analysis", "sample_agreement"}:
                record["checks"].append(_check("requested_claim", "unsupported", claim=q["claim"]))
        model_ref, captured, generated = _generated(adapted, entry["files"])
        record["generated_files"] = generated
        with SemanticSession(captured, deadline, record) as session:
            final = _describe(session, model_ref, "model")
            roundtrip = check_affine_equivalence(adapted, final, q["domain"], session.remaining())
            identity = all(final[k] == adapted[k] for k in ("subject", "environment")) and all(
                final[k]["ref"] == adapted[k]["ref"] for k in ("input", "output"))
            native_ok = identity and roundtrip["result"] == "unsat"
            record["checks"].append(_check("final_native_correspondence", "supported" if native_ok else "unknown", solver=roundtrip))
        accepted = goal.get("acceptable_evidence", ["method_support", "empirical_support"])
        interpretation = isinstance(goal.get("interpretation_basis"), str) and bool(goal["interpretation_basis"].strip()) and not any(
            goal.get(k) for k in ("constraints", "preferences", "restrictions"))
        record["acceptance"] = {"interpretation": interpretation, "context": True, "domain": True,
            "mathematics": numerical["result"] == "unsat",
            "requirements": all(c["assessment"] == "supported" for c in record["checks"]),
            "evidence": all(c["basis_type"] in accepted for c in record["checks"]), "final_native": native_ok}
        record["open_obligations"] = [{"kind": k, "assessment": "unknown"} for k, v in record["acceptance"].items() if not v]
        record["open_obligations"] += [{"kind": c["role"], "assessment": c["assessment"]}
                                       for c in record["checks"] if c["assessment"] != "supported"]
        return {"role": "QuantityModel", "schema": 1, "model": final,
                "reuse_contract": {**provenance, "files": captured, "model_ref": model_ref,
                                   "training_observation_ids": sorted(training_ids),
                                   "training_material_sha256": sorted(training_materials)},
                "basis_types": sorted({c["basis_type"] for c in record["checks"]}),
                "support_scope": {"claim": q["claim"], "subject": q["subject"],
                                  "environment": q["environment"], "domain": q["domain"]},
                "open_obligations": record["open_obligations"],
                "source_ref": entry["source"].get("source_ref"), "source_model": source["ref"],
                "source_definition_key": source_key}
