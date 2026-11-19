"""Scientific task methods for affine revision; all persistence belongs to Core."""

from copy import deepcopy
from dataclasses import replace
import hashlib
from pathlib import Path
import time

from .affine_estimation import least_squares, check_least_squares, residual_feasibility, check_residuals
from .empirical import read_observations, evaluate_model
from .methods import MethodCapability, MethodOutcome, PlanningOperation
from .mmt_worker import WorkerTransportError
from .quantity_math import exact, parse_exact, unit_transform, affine_value, adapt_model
from .quantity_method import QuantityResearchMethod, _describe, _generated
from .quantity_provenance import merge_provenance
from .research_tasks import TASK_FAMILY
from .semantic_session import SemanticSession, digest, merge_files
from .state import ResearchError


def value(request, key):
    item = request.contents[key]
    return item["value"] if item.get("role") == "ResearchTaskResult" else item


def remaining(deadline):
    result = int((deadline - time.monotonic()) * 1000)
    if result < 1:
        raise TimeoutError("research_task_budget_exhausted")
    return result


def candidate_key(candidate):
    m = candidate["model"]
    return digest({k: m[k] for k in ("input", "output", "subject", "environment", "domain", "slope", "intercept")})


def read_batch(request, batch, record, purpose):
    raw = request.material_paths[batch["binding"]].read_bytes()
    if hashlib.sha256(raw).hexdigest() != batch["sha256"]:
        raise ResearchError("frozen_material_digest_mismatch")
    rows = read_observations(raw)
    record.setdefault("material_uses", []).append({"batch_id": batch["batch_id"],
        "identity": batch["identity"], "material_ref": batch["material_ref"], "sha256": batch["sha256"],
        "observation_ids": [r["id"] for r in rows], "use": purpose,
        "metadata": deepcopy(batch["metadata"])})
    return rows


def _implementation_sources():
    root = Path(__file__).parent
    names = ("revision_methods.py", "revision_method.py", "revision_input.py", "research_tasks.py",
             "affine_estimation.py", "quantity_math.py", "quantity_method.py", "quantity_context.py",
             "quantity_provenance.py", "empirical.py", "semantic_session.py", "mmt_worker.py",
             "nonlinear_input.py", "nonlinear_research.py")
    paths = [root / n for n in names] + sorted(root.glob("worker/src/main/scala/noema/*.scala"))
    return [{"path": str(p.relative_to(root)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
             "text": p.read_text()} for p in paths if p.is_file()]


class TaskMethod:
    method_id = "research-task"
    operations = ()
    planning_operations = ()

    def describe(self):
        version = digest([{k: v for k, v in p.items() if k != "text"} for p in _implementation_sources()])
        return MethodCapability(self.method_id, "1+" + version, TASK_FAMILY,
            "exact forward affine quantities and finite observations", self.operations,
            ("explicit inputs and material uses",),
            ("supported", "counterexample", "unknown", "inapplicable", "failed"),
            ("method_support", "empirical_support"),
            ("no physical parameter containment or probability guarantee",), self.planning_operations)

    def ready(self, request):
        return request.family == TASK_FAMILY and request.contents.get("task", {}).get("operation") in self.operations

    def handle(self, request):
        task = request.contents["task"]
        record = {"role": "StudyRecord", "schema": 1, "family": TASK_FAMILY,
                  "task_ref": request.problem_ref.json(), "root_problem_ref": task["root_problem_ref"],
                  "operation": task["operation"], "input_refs": {k: r.json() for k, r in request.refs.items()},
                  "budget": request.timeout_ms, "worker": [], "checks": [], "diagnostics": [],
                  "material_uses": [], "implementation_sources": _implementation_sources()}
        deadline = time.monotonic() + request.timeout_ms / 1000
        try:
            assessment, reason, output = self.execute(request, record, deadline)
            remaining(deadline)
            result = {"role": "ResearchTaskResult", "schema": 1, "operation": task["operation"],
                      "task_ref": request.problem_ref.json(), "root_problem_ref": task["root_problem_ref"],
                      "input_refs": record["input_refs"], "assessment": assessment, "reason": reason,
                      "value": output}
            record["outcome"] = {"operation_status": "completed", "contribution": "task_completed",
                                 "method_result": assessment, "reason": reason}
            record["retryable"] = False
            return MethodOutcome("completed", "task_completed", reason.replace("_", " "), (
                {"local_id": "task_record", "kind": "evidence", "content": record},
                {"local_id": "task_result", "kind": "knowledge", "content": result},
                {"local_id": "task_judgment", "kind": "judgment", "target_ref": {"local_id": "task_result"},
                 "assessment": assessment, "claim": "Scoped result of " + task["operation"],
                 "basis_refs": [{"local_id": "task_record"}],
                 "content": {"basis_type": "method_support", "task_completion_is_root_acceptance": False}},
            ), ("task_result",), ("task_record",), ("task_judgment",), reason=reason)
        except (TimeoutError, WorkerTransportError, OSError) as exc:
            record["retryable"] = True
            record["diagnostics"].append({"category": "execution", "message": str(exc)})
            record["outcome"] = {"operation_status": "failed", "contribution": "inconclusive",
                                 "method_result": "unknown", "reason": "task_execution_incomplete"}
            return MethodOutcome("failed", "inconclusive", "Task execution is incomplete, not scientifically refuted.",
                ({"local_id": "task_record", "kind": "evidence", "content": record},),
                evidence_names=("task_record",), reason="task_execution_incomplete")
        except (ResearchError, ValueError) as exc:
            # Semantic/data gaps are durable task conclusions. A different input
            # creates a new task; silently repeating the same request does not.
            reason = str(exc)
            record["diagnostics"].append({"category": "scientific_precondition", "message": reason})
            record["outcome"] = {"operation_status": "unsupported", "contribution": "inconclusive",
                                 "method_result": "unknown", "reason": reason}
            record["retryable"] = False
            return MethodOutcome("unsupported", "inconclusive", "A task premise or supported capability is missing.",
                ({"local_id": "task_record", "kind": "evidence", "content": record},),
                evidence_names=("task_record",), reason=reason)


class AffineEstimationMethod(TaskMethod):
    method_id = "affine-estimation"
    operations = ("estimate_affine",)
    planning_operations = (PlanningOperation("estimate_affine", ("development_square_loss",),
                                              ("development",), ("affine_fit",)),)

    def execute(self, request, record, deadline):
        development = value(request, "development")
        fit = least_squares(development["rows"], development["weights"], deadline=deadline)
        if fit["assessment"] != "supported":
            return "unknown", fit["reason"], fit
        certificate = check_least_squares(development["rows"], fit, development["weights"], deadline=deadline)
        record["checks"].append(certificate)
        return certificate["assessment"], certificate["reason"], {**fit, "certificate": certificate}


class ResidualFeasibilityMethod(TaskMethod):
    method_id = "affine-residual-feasibility"
    operations = ("residual_feasibility",)
    planning_operations = (PlanningOperation("residual_feasibility", ("development_max_abs_residual",),
                                              ("development", "spec"), ("affine_fit",)),)

    def execute(self, request, record, deadline):
        development = value(request, "development")
        tolerance = request.contents["spec"]["quantity"]["validation"]["tolerance"]
        result = residual_feasibility(development["rows"], tolerance, timeout_ms=remaining(deadline))
        record["checks"].append(result)
        if result["assessment"] == "unknown":
            raise TimeoutError("residual_feasibility_solver_unknown")
        return result["assessment"], result.get("reason", "finite_residual_witness"), result


class QuantityTaskMethod(TaskMethod):
    method_id = "quantity-task"
    operations = ("prepare_development", "discover_models", "diagnose_model", "materialize_model",
                  "evaluate_history", "evaluate_holdout", "accept_revision")

    def execute(self, request, record, deadline):
        op = request.contents["task"]["operation"]
        return getattr(self, "_" + op)(request, record, deadline)

    def _prepare_development(self, request, record, deadline):
        spec, config = request.contents["spec"], request.contents["input"]
        q = spec["quantity"]
        rows, precision, obligations, origins = {}, {}, [], {}
        used_ids, used_materials, bases = set(), set(), set()
        weighted, scales = False, set()
        with SemanticSession(spec["files"], deadline, record) as session:
            target = {"input": _describe(session, q["input_port"], "port"),
                      "output": _describe(session, q["output_port"], "port"),
                      "subject": q["subject"], "environment": q["environment"], "domain": q["domain"]}
            _describe(session, q["subject"], "subject")
            _describe(session, q["environment"], "environment")
            for batch in config["batches"]:
                remaining(deadline)
                meta = batch["metadata"]
                raw_rows = read_batch(request, batch, record, "development")
                used_ids.update(batch["observation_ids"])
                used_ids.update(meta.get("training_observation_ids", []))
                used_materials.add(batch["sha256"])
                if meta["subject"] != q["subject"] or meta["environment"] != q["environment"]:
                    obligations.append("development_physical_context_mismatch")
                    continue
                if meta.get("reference_uncertainty") != "negligible" or not meta.get("reference_uncertainty_basis"):
                    obligations.append("development_reference_uncertainty_open")
                input_port = _describe(session, meta["input_port"], "port")
                output_port = _describe(session, meta["output_port"], "port")
                tx, ty = unit_transform(input_port, target["input"]), unit_transform(output_port, target["output"])
                p = meta.get("precision")
                if p is not None:
                    weighted = True
                    if not p.get("basis") or not p.get("scale"):
                        obligations.append("precision_basis_or_common_scale_missing")
                    scales.add(p.get("scale", ""))
                for row in raw_rows:
                    converted = {"id": row["id"], "x": exact(affine_value(tx["slope"], tx["intercept"], row["x"])),
                                 "y": exact(affine_value(ty["slope"], ty["intercept"], row["y"]))}
                    key = row["id"]
                    if key in rows and (rows[key] != converted or origins[key] != meta["origin"]):
                        obligations.append("development_observation_identity_conflict")
                    rows[key], origins[key] = converted, meta["origin"]
                    if p is not None and key in p.get("relative_variance", {}):
                        variance = parse_exact(p["relative_variance"][key]) * parse_exact(ty["slope"]) ** 2
                        if key in precision and precision[key] != variance:
                            obligations.append("conflicting_precision_for_observation")
                        precision[key] = variance
                bases.add(meta["origin"])
        normalized = list(rows.values())
        if not normalized:
            obligations.append("development_observations_missing")
            span = None
        else:
            xs = [parse_exact(r["x"]) for r in normalized]
            span = [exact(min(xs)), exact(max(xs))]
            lo, hi = map(parse_exact, q["domain"])
            if not (min(xs) <= lo <= hi <= max(xs)):
                obligations.append("development_span_does_not_cover_target")
        weights = None
        if weighted:
            if len(scales) != 1:
                obligations.append("precision_scales_not_comparable")
            if any(r["id"] not in precision or precision[r["id"]] <= 0 for r in normalized):
                obligations.append("complete_positive_precision_required")
            if not obligations:
                weights = [exact(1 / precision[r["id"]]) for r in normalized]
        result = {"target": target, "rows": normalized, "weights": weights,
                  "precision_supplied": weighted, "training_span": span,
                  "training_observation_ids": sorted(used_ids), "training_material_sha256": sorted(used_materials),
                  "material_uses": deepcopy(record["material_uses"]), "origins": sorted(bases),
                  "obligations": sorted(set(obligations))}
        return ("unknown" if obligations else "supported",
                "development_preconditions_open" if obligations else "development_interpreted", result)

    def _discover_models(self, request, record, deadline):
        spec, config = request.contents["spec"], request.contents["input"]
        source = config["source"]
        files = merge_files(spec["files"], source["files"])
        with SemanticSession(files, deadline, record) as session:
            if source.get("model_ref"):
                models = [_describe(session, source["model_ref"], "model")]
                complete, next_offset = True, 0
            else:
                page = session.rpc("quantity.discover", {"offset": config.get("offset", 0), "limit": 16})
                models, complete, next_offset = page["candidates"], page["complete"], page["next_offset"]
                record["diagnostics"].extend(page["diagnostics"])
        reference = spec["quantity"].get("reference", {}).get("ref")
        return "supported", "models_discovered", {
            "candidates": [{"model": m, "files": files, "source": source} for m in models if m["ref"] != reference],
            "complete": complete, "next_offset": next_offset}

    def _checked_candidate(self, request, entry, development, record, deadline, *, formed=False):
        spec = deepcopy(request.contents["spec"])
        q = spec["quantity"]
        q.pop("validation", None)
        q["claim"] = "model_analysis"
        adapted_request = replace(request, contents={"spec": spec,
            "quantity_search": {"training": request.contents["input"].get("known_provenance", {})}})
        candidate = QuantityResearchMethod()._evaluate(adapted_request, entry, record, deadline)
        acceptance = record.pop("acceptance", {})
        record["model_acceptance"] = acceptance
        if any(str(c.get("solver", {}).get("result", "")).startswith("unknown") for c in record["checks"]):
            raise TimeoutError("candidate_solver_unknown")
        if candidate.get("role") != "QuantityModel":
            return "unknown", "model_applicability_open", {"candidate": candidate}
        candidate["reuse_contract"] = {
            **candidate["reuse_contract"],
            **merge_provenance(candidate["reuse_contract"], development,
                              {"formation_refs": [request.refs["development"].json()]})}
        # All development rows are retained. Screening only claims use where the
        # source model covers the entire development span, independently of D.
        try:
            diagnostic = adapt_model(entry["model"], development["target"]["input"],
                                     development["target"]["output"], development["training_span"])
            check = check_residuals(development["rows"], diagnostic,
                                   request.contents["spec"]["quantity"]["validation"]["tolerance"])
        except ValueError as exc:
            check = {"assessment": "unknown", "reason": "development_screening_scope_open", "detail": str(exc)}
        record["checks"].append({"role": "development_screening", **check})
        metrics = {}
        if "rows" in check:
            weights = development["weights"] or ["1"] * len(check["rows"])
            metrics = {
                "square_loss": exact(sum(parse_exact(w) * parse_exact(row["residual"]) ** 2
                                         for w, row in zip(weights, check["rows"], strict=True))),
                "weighted": development["weights"] is not None,
                "max_abs_residual": check["max_abs_error"], "tolerance": check["tolerance"],
            }
        # Development tolerance guides construction/selection; it is NOT an
        # extra root requirement. A computed fit with larger training residuals
        # remains a candidate for the separately specified finite final claim.
        ok = bool(acceptance) and all(acceptance.values()) and (formed or check["assessment"] == "supported")
        assessment = "supported" if ok else "counterexample" if check["assessment"] == "counterexample" else "unknown"
        candidate["development_check"] = check
        return assessment, "development_candidate_supported" if ok else "candidate_requires_further_research", {
            "candidate": candidate, "candidate_key": candidate_key(candidate), "checks": deepcopy(record["checks"]),
            "model_acceptance": acceptance, "development_check": check,
            "formation_criterion": entry["source"].get("criterion"), "development_criteria": metrics}

    def _diagnose_model(self, request, record, deadline):
        config = request.contents["input"]
        discovered = value(request, "discovery")["candidates"][config["candidate_index"]]
        return self._checked_candidate(request, discovered, value(request, "development"), record, deadline)

    def _materialize_model(self, request, record, deadline):
        development, fit = value(request, "development"), value(request, "fit")
        if fit.get("assessment") != "supported":
            raise ResearchError("a_supported_fit_is_required")
        if fit.get("criterion") == "finite_residual_feasibility":
            certificate = check_residuals(development["rows"], fit,
                                         request.contents["spec"]["quantity"]["validation"]["tolerance"])
        elif fit.get("criterion") == ("weighted_least_squares" if development["weights"] is not None else "least_squares"):
            certificate = check_least_squares(development["rows"], fit, development["weights"], deadline=deadline)
        else:
            raise ResearchError("unsupported_fit_criterion")
        record["checks"].append({"role": "independent_fit_certificate", **certificate})
        if certificate["assessment"] != "supported":
            raise ResearchError("independent_estimation_certificate_failed")
        model = {**development["target"], "domain": development["training_span"],
                 "slope": fit["slope"], "intercept": fit["intercept"]}
        model_ref, files, generated = _generated(model, request.contents["spec"]["files"])
        record["generated_files"] = generated
        with SemanticSession(files, deadline, record) as session:
            native = _describe(session, model_ref, "model")
        provenance = merge_provenance(development, {"parameter_origin": "estimated",
            "formation_refs": [request.refs["fit"].json(), request.refs["development"].json()]})
        from .quantity_context import definition_key
        provenance["provenance_keys"] = [definition_key(native)]
        return self._checked_candidate(request, {"model": native, "files": files,
            "source": {**provenance, "origin": "estimated", "criterion": fit["criterion"]}},
            development, record, deadline, formed=True)

    def _evaluate(self, request, record, deadline, holdout):
        config, spec = request.contents["input"], request.contents["spec"]
        candidate = deepcopy(value(request, "candidate")["candidate"])
        candidate["reuse_contract"] = {**candidate["reuse_contract"],
            **merge_provenance(candidate["reuse_contract"], config.get("feedback"))}
        model = deepcopy(candidate["model"])
        model["training_observation_ids"] = candidate["reuse_contract"].get("training_observation_ids", [])
        q = spec["quantity"]
        checks = []
        with SemanticSession(candidate["reuse_contract"]["files"], deadline, record) as session:
            for batch in config["batches"]:
                rows = read_batch(request, batch, record, "holdout_evaluation" if holdout else "historical_requirement")
                meta = deepcopy(batch["metadata"])
                meta["input_port"] = _describe(session, meta["input_port"], "port")
                meta["output_port"] = _describe(session, meta["output_port"], "port")
                if batch["sha256"] in candidate["reuse_contract"].get("training_material_sha256", []):
                    meta["used_for_model_building"] = True
                evaluated = evaluate_model(model, rows, meta, domain=q["domain"],
                    tolerance=q["validation"]["tolerance"], require_holdout=holdout,
                    require_measured=q["validation"]["require_measured"])
                check = {"role": "finite_holdout" if holdout else "historical_sample_requirement",
                         "batch_id": batch["batch_id"], "batch_identity": batch["identity"],
                         "material_ref": batch["material_ref"], **evaluated}
                checks.append(check)
        record["checks"].extend(checks)
        supported = bool(checks) and all(c["assessment"] == "supported" for c in checks)
        assessment = "supported" if supported else "counterexample" if any(c["assessment"] == "counterexample" for c in checks) else "unknown"
        return assessment, "finite_materials_supported" if supported else "finite_material_requirements_open", {
            "candidate_key": candidate_key(candidate), "candidate_ref": request.refs["candidate"].json(),
            "candidate": candidate, "checks": checks, "uses": deepcopy(record["material_uses"]),
            "target_key": digest(spec), "holdout": holdout,
            "batch_identities": [b["identity"] for b in config["batches"]]}

    def _evaluate_history(self, request, record, deadline):
        return self._evaluate(request, record, deadline, False)

    def _evaluate_holdout(self, request, record, deadline):
        return self._evaluate(request, record, deadline, True)

    def _accept_revision(self, request, record, deadline):
        spec, config = request.contents["spec"], request.contents["input"]
        final_result = request.contents["holdout"]
        final = value(request, "holdout")
        candidate = deepcopy(value(request, "candidate")["candidate"])
        key = candidate_key(candidate)
        evaluation_results = [final_result]
        if "history" in request.contents:
            evaluation_results.append(request.contents["history"])
        checks, uses, batch_ids = [], [], []
        for result in evaluation_results:
            ev = result["value"]
            if result["assessment"] != "supported" or ev["candidate_key"] != key or ev["target_key"] != digest(spec):
                raise ResearchError("evaluation_does_not_support_this_candidate_and_target")
            if ev["candidate_ref"] != request.refs["candidate"].json():
                raise ResearchError("evaluation_candidate_identity_mismatch")
            checks.extend(ev["checks"])
            uses.extend(ev["uses"])
            batch_ids.extend(ev["batch_identities"])
        if not final["holdout"] or not final["checks"] or sorted(batch_ids) != sorted(config["required_batches"]):
            raise ResearchError("acceptance_requires_all_samples_and_a_scoped_holdout")
        accepted = spec["goal"].get("acceptable_evidence", ["method_support", "empirical_support"])
        if any(c["basis_type"] not in accepted for c in checks):
            return "unknown", "evidence_requirement_open", {"checks": checks}
        # Re-read the final native model and independently reapply the original
        # model requirements. Evaluation task completion alone is insufficient.
        target = deepcopy(spec)
        target["quantity"].pop("validation")
        target["quantity"]["claim"] = "model_analysis"
        adapted_request = replace(request, contents={"spec": target, "quantity_search": {"training": {}}})
        source = {**candidate["reuse_contract"], "source_ref": candidate.get("source_ref")}
        checked = QuantityResearchMethod()._evaluate(adapted_request,
            {"model": candidate["model"], "files": candidate["reuse_contract"]["files"], "source": source}, record, deadline)
        acceptance = record.pop("acceptance", {})
        if not acceptance or not all(acceptance.values()) or candidate_key(checked) != key:
            return "unknown", "original_target_acceptance_open", {"checks": record["checks"]}
        lineage = merge_provenance(candidate["reuse_contract"], final["candidate"]["reuse_contract"],
            {"formation_refs": [request.refs["candidate"].json()], "evaluation_uses": uses})
        checked["reuse_contract"] = {**checked["reuse_contract"], **lineage}
        checked["support_scope"] = {"claim": "sample_agreement", "subject": spec["quantity"]["subject"],
            "environment": spec["quantity"]["environment"], "domain": spec["quantity"]["domain"],
            "evaluation_protocol": "development_and_fresh_holdout_v1", "parameter_uncertainty": lineage.get("parameter_uncertainty", "not_requested")}
        checked["basis_types"] = sorted(set(checked["basis_types"]) | {c["basis_type"] for c in checks})
        checked["open_obligations"] = []
        checked["revision_evidence"] = {"candidate_ref": request.refs["candidate"].json(),
            "evaluation_refs": [request.refs[k].json() for k in ("history", "holdout") if k in request.refs],
            "target_key": digest(spec), "required_batches": config["required_batches"]}
        record["checks"].extend(checks)
        record["acceptance"] = {**acceptance, "finite_requirements": True, "fresh_holdout": True,
                                "all_current_materials": True}
        return "supported", "revision_target_accepted", {"model": checked, "acceptance": record["acceptance"],
            "target_key": digest(spec), "required_batches": config["required_batches"]}
