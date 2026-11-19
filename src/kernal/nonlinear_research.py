"""Stage-nine nonlinear regression on the frozen NIST Misra1a dataset."""

from __future__ import annotations

import base64
import hashlib
import math
import time
from copy import deepcopy
from fractions import Fraction

import numpy as np
from scipy.optimize import least_squares

from .methods import MethodCapability, MethodOutcome
from .nonlinear_input import (
    DEVELOPMENT_IDS, EVALUATION_IDS, FAMILY, OBSERVATION_IDS, REUSE_DOMAIN,
)
from .quantity_method import _describe, _generated
from .research_tasks import TASK_FAMILY, implementation_key
from .revision_method import task_result
from .revision_methods import TaskMethod
from .semantic_session import SemanticSession, digest, merge_files
from .state import Ref, ResearchError

OPERATIONS = ("fit_misra1a", "nist_reference_fit", "evaluate_partition",
             "revise_model_family", "reuse_subdomain")
CERTIFIED = {
    "capacity": 238.94212918,
    "rate": 0.00055015643181,
    "capacity_standard_deviation": 2.7070075241,
    "rate_standard_deviation": 0.0000072668688436,
    "residual_sum_squares": 0.12455138894,
    "residual_standard_deviation": 0.10187876330,
}
CERTIFIED_RELATIVE_TOLERANCE = 0.00005
INITIAL_VALUES = ((500.0, 0.0001), (250.0, 0.0005))
_POSITIVE = np.nextafter(0.0, 1.0)


def _fraction(value):
    return Fraction(repr(float(value)))


def _rational(value):
    number = _fraction(value)
    return f"(rat {number.numerator} {number.denominator})"


def _as_float(value):
    return float(Fraction(value))


def _numbers(rows):
    x = np.asarray([_as_float(row["x"]) for row in rows], dtype=np.float64)
    y = np.asarray([_as_float(row["y"]) for row in rows], dtype=np.float64)
    if len(rows) <= 2 or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ResearchError("Misra1a regression needs at least three finite observations")
    if np.any(x <= 0) or len(set(x.tolist())) < 2:
        raise ResearchError("Misra1a predictors must be positive and identifiable")
    return x, y


def _predict(parameters, x):
    capacity, rate = parameters
    return capacity * -np.expm1(-rate * x)


def _jacobian(parameters, x):
    capacity, rate = parameters
    exponential = np.exp(-rate * x)
    return np.column_stack((-np.expm1(-rate * x), capacity * x * exponential))


def _fit(rows, deadline=None):
    x, y = _numbers(rows)

    def residual(parameters):
        return _predict(parameters, x) - y

    def enforce_deadline(_intermediate):
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("nonlinear_fit_budget_exhausted")

    attempts, candidates = [], []
    for start in INITIAL_VALUES:
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("nonlinear_fit_budget_exhausted")
        result = least_squares(
            residual, np.asarray(start, dtype=np.float64),
            jac=lambda parameters: _jacobian(parameters, x),
            bounds=([_POSITIVE, _POSITIVE], [np.inf, np.inf]),
            method="trf", x_scale="jac", loss="linear",
            ftol=1e-12, xtol=1e-12, gtol=1e-12, max_nfev=10000,
            callback=enforce_deadline if deadline is not None else None,
        )
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("nonlinear_fit_budget_exhausted")
        residuals = residual(result.x)
        rss = float(residuals @ residuals)
        attempts.append({
            "initial_parameters": list(start), "success": bool(result.success),
            "status": int(result.status), "message": str(result.message),
            "cost": float(result.cost), "function_evaluations": int(result.nfev),
            "jacobian_evaluations": None if result.njev is None else int(result.njev),
            "residual_sum_squares": rss,
        })
        if result.success and np.all(np.isfinite(result.x)) and np.all(result.x > 0):
            candidates.append((rss, result))
    if not candidates:
        raise ResearchError("nonlinear_optimizer_did_not_converge_from_published_starts")
    rss, result = min(candidates, key=lambda candidate: candidate[0])
    jacobian = _jacobian(result.x, x)
    if int(np.linalg.matrix_rank(jacobian)) != 2:
        raise ResearchError("nonlinear_parameter_jacobian_is_rank_deficient")
    degrees_of_freedom = len(rows) - 2
    if degrees_of_freedom <= 0:
        raise ResearchError("nonlinear_covariance_requires_positive_residual_degrees_of_freedom")
    try:
        covariance = (rss / degrees_of_freedom) * np.linalg.inv(jacobian.T @ jacobian)
    except np.linalg.LinAlgError as exc:
        raise ResearchError("nonlinear_parameter_covariance_is_singular") from exc
    if not np.all(np.isfinite(covariance)) or np.any(np.diag(covariance) < 0):
        raise ResearchError("nonlinear_parameter_covariance_is_invalid")
    standard_deviations = np.sqrt(np.diag(covariance))
    correlations = covariance / np.outer(standard_deviations, standard_deviations)
    import scipy
    return {
        "parameters": {"capacity": float(result.x[0]), "rate": float(result.x[1])},
        "parameter_estimate_encoding": {
            "capacity": repr(float(result.x[0])), "rate": repr(float(result.x[1])),
            "semantics": "shortest_round_trip_decimal_encoded_as_MMT_rational_estimate",
        },
        "residual_sum_squares": rss,
        "residual_standard_deviation": math.sqrt(rss / degrees_of_freedom),
        "degrees_of_freedom": degrees_of_freedom,
        "observation_count": len(rows),
        "jacobian_rank": 2,
        "jacobian": jacobian.tolist(),
        "parameter_covariance": covariance.tolist(),
        "parameter_standard_deviations": {
            "capacity": float(standard_deviations[0]), "rate": float(standard_deviations[1]),
        },
        "parameter_correlation": float(correlations[0, 1]),
        "covariance_method": "RSS/(n-p) * inverse(J.T @ J), evaluated at the least-squares estimate",
        "covariance_assumptions": [
            "fixed predictor coordinates",
            "independent, identically distributed, zero-mean normal response errors",
            "unknown common response-error variance estimated by RSS/(n-p)",
            "local asymptotic covariance approximation",
        ],
        "interval_or_coverage_claimed": False,
        "solver": {
            "name": "scipy.optimize.least_squares", "version": scipy.__version__,
            "method": "trf", "jacobian": "analytic", "x_scale": "jac", "loss": "linear",
            "bounds": {"capacity": "> 0", "rate": "> 0"},
            "tolerances": {"ftol": 1e-12, "xtol": 1e-12, "gtol": 1e-12},
            "attempts": attempts,
            "selected_attempt": min(range(len(attempts)),
                                     key=lambda index: attempts[index]["residual_sum_squares"]
                                     if attempts[index]["success"] else float("inf")),
        },
    }


def _check_nist_reference(fit):
    actual = {
        "capacity": fit["parameters"]["capacity"], "rate": fit["parameters"]["rate"],
        "capacity_standard_deviation": fit["parameter_standard_deviations"]["capacity"],
        "rate_standard_deviation": fit["parameter_standard_deviations"]["rate"],
        "residual_sum_squares": fit["residual_sum_squares"],
        "residual_standard_deviation": fit["residual_standard_deviation"],
    }
    errors = {key: abs(actual[key] - expected) / abs(expected)
              for key, expected in CERTIFIED.items()}
    return {
        "assessment": "supported" if all(value <= CERTIFIED_RELATIVE_TOLERANCE
                                           for value in errors.values()) else "unknown",
        "basis_type": "method_support",
        "claim": "numerical_reproduction_of_NIST_Misra1a_certified_values",
        "scope": {"dataset": "NIST/Misra1a", "observations": 14, "parameter_count": 2},
        "relative_tolerance": CERTIFIED_RELATIVE_TOLERANCE,
        "actual": actual, "certified": CERTIFIED, "relative_errors": errors,
        "certified_digits_are_not_statistical_precision_claims": True,
    }


def _read_dataset(request, record, purpose):
    raw = request.material_paths["dataset"].read_bytes()
    spec = request.contents["spec"]
    if hashlib.sha256(raw).hexdigest() != spec["dataset"]["sha256"]:
        raise ResearchError("frozen_misra1a_dataset_digest_mismatch")
    from .empirical import read_observations
    rows = read_observations(raw)
    if [row["id"] for row in rows] != list(OBSERVATION_IDS):
        raise ResearchError("Misra1a observation identities or order changed")
    record.setdefault("material_uses", []).append({
        "dataset_ref": request.refs["dataset"].json(),
        "sha256": spec["dataset"]["sha256"], "observation_ids": list(OBSERVATION_IDS),
        "use": purpose, "origin": "NIST_published_observed_data",
        "statistical_independence": "not_claimed",
    })
    return rows


def _model_archive(spec, parameters):
    quantity = spec["quantity"]
    refs = [quantity[key] for key in ("input_port", "output_port", "subject", "environment")]
    namespaces = sorted({value.split("?")[0] for value in refs})
    aliases = {uri: f"s{index}" for index, uri in enumerate(namespaces)}
    names = [aliases[ref.split("?")[0]] + "?" + "?".join(ref.split("?")[1:]) for ref in refs]
    key = digest({"refs": refs, "parameters": parameters, "domain": quantity["domain"]})
    namespace = "http://noema.local/nonlinear-result/" + key
    archive = "Noema/nonlinear-" + key
    source = (
        f"namespace {namespace}❚\nimport q http://noema.local/quantities❚\n"
        + "".join(f"import {alias} {uri}❚\n" for uri, alias in aliases.items())
        + "theory Result : http://cds.omdoc.org/urtheories?LF =\n include q?Core ❙\n"
        + "".join(f" include {aliases[uri]}?{theory} ❙\n"
                 for uri, theory in sorted({tuple(ref.split("?")[:2]) for ref in refs}))
        + " model : ExponentialModel ❘ = exponential_saturation "
        + " ".join(names + [_rational(parameters["capacity"]), _rational(parameters["rate"]),
                            _rational(float(quantity["domain"][0])),
                            _rational(float(quantity["domain"][1]))]) + " ❙\n❚\n"
    )
    additions = [{
        "archive": archive, "path": path,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "bytes_base64": base64.b64encode(text.encode()).decode("ascii"),
    } for path, text in (
        ("META-INF/MANIFEST.MF", f"id: {archive}\ncontent-base: {namespace}\ndependencies: "
         + ",".join(sorted({item["archive"] for item in spec["files"]})) + "\n"),
        ("source/result.mmt", source),
    )]
    files = merge_files(spec["files"], additions)
    return namespace + "?Result?model", files, additions


def _project_model(session, model_ref):
    value = session.rpc("quantity.describe", {"ref": model_ref})
    if value.get("category") != "exponential_model":
        raise ResearchError("generated MMT resource is not an ExponentialModel")
    return {key: item for key, item in value.items()
            if key not in {"operation_status", "diagnostics", "input_refs", "source_paths"}}


class NonlinearTaskMethod(TaskMethod):
    method_id = "nonlinear-quantity-task"
    operations = OPERATIONS

    def execute(self, request, record, deadline):
        operation = request.contents["task"]["operation"]
        rows = _read_dataset(request, record, operation)
        if operation == "fit_misra1a":
            return self._fit_development(request, rows, record, deadline)
        if operation == "nist_reference_fit":
            return self._fit_reference(rows, record, deadline)
        if operation == "evaluate_partition":
            return self._evaluate(request, rows, record)
        if operation == "revise_model_family":
            return self._revise_model_family(request, rows, record)
        if operation == "reuse_subdomain":
            return self._reuse(request, rows, record)
        raise ResearchError("unsupported_stage_nine_operation")

    def _fit_development(self, request, rows, record, deadline):
        spec = request.contents["spec"]
        development = [row for row in rows if row["id"] in DEVELOPMENT_IDS]
        if len(development) != 7:
            raise ResearchError("Misra1a development partition must contain seven rows")
        fit = _fit(development, deadline)
        x, y = _numbers(development)
        design = np.column_stack((x, np.ones_like(x)))
        affine_parameters, *_ = np.linalg.lstsq(design, y, rcond=None)
        affine_residuals = design @ affine_parameters - y
        fit["affine_reference_diagnostic"] = {
            "slope": float(affine_parameters[0]), "intercept": float(affine_parameters[1]),
            "residual_sum_squares": float(affine_residuals @ affine_residuals),
            "purpose": "diagnostic_comparison_only; requested model family is NIST-specified",
            "model_selection_claimed": False,
        }
        fit["development_observation_ids"] = [row["id"] for row in development]
        fit["evaluation_observation_ids"] = list(EVALUATION_IDS)
        model_ref, files, generated = _model_archive(spec, fit["parameters"])
        record["generated_model_ref"] = model_ref
        record["generated_files"] = generated
        with SemanticSession(files, deadline, record) as session:
            model = _project_model(session, model_ref)
            affine_target = {
                "input": _describe(session, spec["quantity"]["input_port"], "port"),
                "output": _describe(session, spec["quantity"]["output_port"], "port"),
                "subject": spec["quantity"]["subject"],
                "environment": spec["quantity"]["environment"],
                "domain": spec["quantity"]["domain"],
                "slope": repr(float(affine_parameters[0])),
                "intercept": repr(float(affine_parameters[1])),
            }
        affine_ref, affine_files, affine_generated = _generated(affine_target, spec["files"])
        record["generated_files"].extend(affine_generated)
        with SemanticSession(affine_files, deadline, record) as session:
            affine_model = _describe(session, affine_ref, "model")
        exact_values = {key: f"{_fraction(fit['parameters'][key]).numerator}/{_fraction(fit['parameters'][key]).denominator}"
                        for key in ("capacity", "rate")}
        model["estimated_parameters"] = exact_values
        if model["capacity"] != exact_values["capacity"] or model["rate"] != exact_values["rate"]:
            raise ResearchError("MMT rational model projection differs from estimated parameters")
        result = {
            **fit, "model": model, "model_ref": model_ref, "model_files": files,
            "affine_model": affine_model, "affine_model_ref": affine_ref,
            "affine_model_files": affine_files,
            "parameter_origin": "estimated", "parameter_uncertainty": "asymptotic_covariance",
            "training_observation_ids": [row["id"] for row in development],
            "training_material_sha256": [spec["dataset"]["sha256"]],
            "prediction_interval_claimed": False,
        }
        record["checks"].extend([
            {"role": "native_model_correspondence", "assessment": "supported",
             "basis_type": "method_support", "model_ref": model_ref, "parameters": exact_values},
            {"role": "development_fit", "assessment": "supported", "basis_type": "method_support",
             "observation_ids": result["training_observation_ids"],
             "residual_sum_squares": fit["residual_sum_squares"],
             "covariance_method": fit["covariance_method"]},
            {"role": "affine_diagnostic_candidate", "assessment": "supported",
             "basis_type": "method_support", "model_ref": affine_ref,
             "model_form": "affine", "target_model_form": "NIST exponential saturation"},
        ])
        return "supported", "development_nonlinear_fit_completed", result

    def _fit_reference(self, rows, record, deadline):
        if len(rows) != 14:
            raise ResearchError("NIST full-data reference requires all fourteen observations")
        fit = _fit(rows, deadline)
        comparison = _check_nist_reference(fit)
        record["checks"].append(comparison)
        return comparison["assessment"], "nist_certified_reference_reproduced", {
            **fit, "reference_check": comparison}

    def _evaluate(self, request, rows, record):
        candidate = request.contents["fit"]["value"]
        selected = [row for row in rows if row["id"] in EVALUATION_IDS]
        if [row["id"] for row in selected] != list(EVALUATION_IDS):
            raise ResearchError("Misra1a evaluation partition is incomplete")
        if set(candidate["training_observation_ids"]) & {row["id"] for row in selected}:
            raise ResearchError("Misra1a development and evaluation row identities overlap")
        params = candidate["parameters"]
        predictions = _predict((params["capacity"], params["rate"]),
                               np.asarray([_as_float(row["x"]) for row in selected]))
        residuals = [_as_float(row["y"]) - float(prediction)
                     for row, prediction in zip(selected, predictions)]
        result = {
            "assessment": "supported", "basis_type": "method_support",
            "claim": "finite_residual_diagnostic_on_predeclared_Misra1a_evaluation_rows",
            "dataset": "NIST/Misra1a",
            "rows": [{"id": row["id"], "x": row["x"], "y": row["y"],
                      "prediction": float(prediction), "residual": residual}
                     for row, prediction, residual in zip(selected, predictions, residuals)],
            "max_absolute_residual": max(abs(value) for value in residuals),
            "mean_squared_residual": float(np.mean(np.square(residuals))),
            "development_observation_ids": list(candidate["training_observation_ids"]),
            "evaluation_observation_ids": [row["id"] for row in selected],
            "source_sha256": request.contents["spec"]["dataset"]["sha256"],
            "statistical_independence": "not_claimed", "generalization": "not_claimed",
            "measurement_uncertainty": "not_provided_by_source", "application_tolerance": None,
            "candidate_agreement_claimed": False,
        }
        record["checks"].append({key: value for key, value in result.items() if key in {
            "assessment", "basis_type", "claim", "dataset", "max_absolute_residual",
            "mean_squared_residual", "evaluation_observation_ids", "statistical_independence",
            "generalization"}})
        return "supported", "finite_partition_evaluated_without_application_threshold", result

    def _revise_model_family(self, request, rows, record):
        fitted = request.contents["fit"]["value"]
        evaluation = request.contents["evaluation"]["value"]
        if evaluation.get("assessment") != "supported":
            raise ResearchError("model-family revision requires a completed finite evaluation")
        selected = [row for row in rows if row["id"] in EVALUATION_IDS]
        if [row["id"] for row in selected] != list(EVALUATION_IDS):
            raise ResearchError("model-family revision needs the frozen evaluation partition")
        x = np.asarray([_as_float(row["x"]) for row in selected])
        y = np.asarray([_as_float(row["y"]) for row in selected])
        affine = fitted["affine_model"]
        affine_residuals = (y - (float(Fraction(affine["slope"])) * x
                                 + float(Fraction(affine["intercept"]))))
        parameters = fitted["parameters"]
        exponential_residuals = y - _predict((parameters["capacity"], parameters["rate"]), x)
        result = {
            "assessment": "supported", "basis_type": "method_support",
            "claim": "target_constrained_replacement_of_affine_candidate_by_NIST_model_family",
            "previous_candidate_ref": fitted["affine_model_ref"],
            "replacement_candidate_ref": fitted["model_ref"],
            "revision_basis": "The submitted target names NIST Misra1a, whose published model is exponential saturation.",
            "model_family_selected_from_evaluation_rows": False,
            "evaluation_observation_ids": [row["id"] for row in selected],
            "finite_comparison": {
                "affine_max_absolute_residual": float(np.max(np.abs(affine_residuals))),
                "affine_residual_sum_squares": float(affine_residuals @ affine_residuals),
                "exponential_max_absolute_residual": float(np.max(np.abs(exponential_residuals))),
                "exponential_residual_sum_squares": float(exponential_residuals @ exponential_residuals),
                "statistical_independence": "not_claimed",
                "comparison_selects_model_family": False,
            },
            "evaluation_task_ref": request.refs["evaluation"].json(),
        }
        record["checks"].append({key: result[key] for key in (
            "assessment", "basis_type", "claim", "previous_candidate_ref",
            "replacement_candidate_ref", "revision_basis",
            "model_family_selected_from_evaluation_rows")})
        return "supported", "target_constrained_model_family_revision_recorded", result

    def _reuse(self, request, rows, record):
        candidate = request.contents["fit"]["value"]
        low, high = map(float, REUSE_DOMAIN)
        selected = [row for row in rows if low <= _as_float(row["x"]) <= high]
        if not selected:
            raise ResearchError("Misra1a reuse subdomain contains no published rows")
        params = candidate["parameters"]
        predictions = _predict((params["capacity"], params["rate"]),
                               np.asarray([_as_float(row["x"]) for row in selected]))
        residuals = [_as_float(row["y"]) - float(prediction)
                     for row, prediction in zip(selected, predictions)]
        result = {
            "assessment": "supported", "basis_type": "empirical_support",
            "claim": "new_finite_subdomain_use_of_saved_nonlinear_model",
            "model_ref": candidate["model_ref"],
            "model_parameters": candidate["model"]["estimated_parameters"],
            "domain": list(REUSE_DOMAIN), "observation_ids": [row["id"] for row in selected],
            "max_absolute_residual": max(abs(value) for value in residuals),
            "mean_squared_residual": float(np.mean(np.square(residuals))),
            "same_dataset_source_sha256": request.contents["spec"]["dataset"]["sha256"],
            "new_acquisition_claimed": False, "statistical_independence": "not_claimed",
            "generalization": "not_claimed",
        }
        record["checks"].append({key: value for key, value in result.items() if key in {
            "assessment", "basis_type", "claim", "domain", "observation_ids",
            "max_absolute_residual", "same_dataset_source_sha256", "new_acquisition_claimed"}})
        return "supported", "saved_model_reassessed_for_subdomain", result


class NonlinearResearchMethod:
    method_id = "nonlinear-quantity-research"

    def describe(self):
        return MethodCapability(
            self.method_id, "1+" + implementation_key(), FAMILY,
            "NIST Misra1a two-parameter exponential saturation model",
            ("coordinate",), ("frozen NIST data and explicit MMT quantity context",),
            ("task_proposed", "answered", "inconclusive"),
            ("method_support", "empirical_support"),
            ("one specified model family", "no prediction coverage or physical traceability claim"),
        )

    def ready(self, request):
        return request.family == FAMILY

    def handle(self, request):
        spec, research = request.contents["spec"], request.contents["research"]
        tasks = research["tasks"]
        generation = research.get("generation", 1)
        record = {"role": "StudyRecord", "schema": 1, "family": FAMILY,
                  "root_problem_ref": request.problem_ref.json(), "generation": generation,
                  "input_refs": {key: ref.json() for key, ref in request.refs.items()},
                  "target": deepcopy(spec["quantity"]), "dataset": deepcopy(spec["dataset"]),
                  "checks": [], "open_obligations": [], "task_refs": {},
                  "interpretation_scope": "published Misra1a regression task; no deployment claim"}
        completed = {}
        for task in tasks:
            if task.get("generation") == generation:
                result = task_result(task)
                if result:
                    completed[task["operation"]] = (task, result)

        def propose(operation, dependencies, reason):
            existing = next((task for task in tasks if task.get("operation") == operation
                             and task.get("generation") == generation), None)
            if existing:
                result = task_result(existing)
                return result if result else None
            refs = {"spec": request.refs["spec"], "dataset": request.refs["dataset"]}
            for name, ref in dependencies:
                refs[name] = ref
            config = {}
            key = digest({"operation": operation, "refs": {k: v.json() for k, v in refs.items()},
                          "config": config, "generation": generation})
            declarations = [
                {"local_id": "stage9_task_input", "kind": "knowledge",
                 "content": {"role": "ResearchTaskInput", "schema": 1,
                             "operation": operation, "config": config}},
                {"local_id": "stage9_task", "kind": "problem",
                 "content": {"role": "ResearchTask", "schema": 1,
                             "root_problem_ref": request.problem_ref.json(),
                             "operation": operation, "key": key, "generation": generation,
                             "reason": reason},
                 "method_input": {"family": TASK_FAMILY,
                                  "refs": {**{k: v.json() for k, v in refs.items()},
                                           "input": {"local_id": "stage9_task_input"},
                                           "interpretation": {"local_id": "stage9_task_interpretation"}},
                                  "assumption_refs": []}},
                {"local_id": "stage9_task_interpretation", "kind": "semantic_relation",
                 "relation_type": "operational_definition",
                 "explanation": "This bounded task contributes to the unchanged Misra1a target.",
                 "participants": [{"role": "problem", "ref": {"local_id": "stage9_task"}},
                                  {"role": "spec", "ref": request.refs["spec"].json()}]},
                {"local_id": "stage9_task_dependency", "kind": "process_link",
                 "relation_type": "research_task_for", "explanation": reason,
                 "content": {"operation": operation, "generation": generation},
                 "basis_refs": [{"local_id": "stage9_record"}],
                 "participants": [{"role": "root", "ref": request.problem_ref.json()},
                                  {"role": "task", "ref": {"local_id": "stage9_task"}}]
                              + [{"role": name, "ref": ref.json()} for name, ref in refs.items()]},
            ]
            record["task_refs"][operation] = {"status": "proposed"}
            record["open_obligations"] = [{"kind": operation, "assessment": "unknown"}]
            record["outcome"] = {"operation_status": "incomplete", "contribution": "inconclusive",
                                 "reason": "stage_nine_task_proposed"}
            return MethodOutcome("incomplete", "inconclusive", reason,
                                 tuple([{"local_id": "stage9_record", "kind": "evidence", "content": record},
                                        *declarations]), evidence_names=("stage9_record",),
                                 reason="stage_nine_task_proposed")

        stages = (
            ("fit_misra1a", (), "Fit the NIST-specified exponential model on the frozen development partition."),
            ("nist_reference_fit", (), "Reproduce the certified NIST full-dataset numerical references."),
            ("evaluate_partition", (("fit", "fit_misra1a"),),
             "Evaluate the frozen candidate on the predeclared row partition."),
            ("revise_model_family", (("fit", "fit_misra1a"), ("evaluation", "evaluate_partition")),
             "Record target-constrained replacement of the affine diagnostic by the NIST model family."),
            ("reuse_subdomain", (("fit", "fit_misra1a"),),
             "Reassess the saved model on the fixed pressure-coordinate subdomain."),
        )
        for operation, dependency_bindings, reason in stages:
            dependencies = []
            for binding, dependency in dependency_bindings:
                previous = completed.get(dependency)
                if previous is None:
                    record["open_obligations"] = [{"kind": operation, "assessment": "unknown",
                                                   "reason": "required_stage_nine_result_not_supported"}]
                    return MethodOutcome("incomplete", "inconclusive", "A prerequisite result is unavailable.",
                                         ({"local_id": "stage9_record", "kind": "evidence", "content": record},),
                                         evidence_names=("stage9_record",), reason="stage_nine_result_open")
                previous_content = previous[1]["content"]
                if previous_content["assessment"] != "supported":
                    return MethodOutcome("incomplete", "inconclusive", "A prerequisite scientific check is open.",
                                         ({"local_id": "stage9_record", "kind": "evidence", "content": record},),
                                         evidence_names=("stage9_record",), reason="stage_nine_result_open")
                dependencies.append((binding, Ref(**previous[1]["ref"])))
            result = propose(operation, dependencies, reason)
            if isinstance(result, MethodOutcome):
                return result
            if result is None:
                return self._wait(record, operation, reason)
            if operation not in completed:
                completed[operation] = (None, result)

        fit = completed["fit_misra1a"][1]["content"]["value"]
        reference = completed["nist_reference_fit"][1]["content"]["value"]
        evaluation = completed["evaluate_partition"][1]["content"]["value"]
        revision = completed["revise_model_family"][1]["content"]["value"]
        reuse = completed["reuse_subdomain"][1]["content"]["value"]
        candidate = {
            "role": "NonlinearQuantityModel", "schema": 1,
            "model": fit["model"], "native_model_ref": fit["model_ref"],
            "parameter_origin": "estimated",
            "parameter_covariance": fit["parameter_covariance"],
            "parameter_uncertainty": {"kind": "asymptotic_covariance",
                                      "matrix": fit["parameter_covariance"],
                                      "method": fit["covariance_method"]},
            "parameter_standard_deviations": fit["parameter_standard_deviations"],
            "parameter_correlation": fit["parameter_correlation"],
            "covariance_assumptions": fit["covariance_assumptions"],
            "fit_provenance": {"solver": fit["solver"],
                               "residual_sum_squares": fit["residual_sum_squares"],
                               "degrees_of_freedom": fit["degrees_of_freedom"],
                               "observation_count": fit["observation_count"],
                               "training_observation_ids": fit["training_observation_ids"]},
            "revision_evidence": revision,
            "interval_or_coverage_claimed": False,
            "source_dataset": spec["dataset"],
            "training_observation_ids": fit["training_observation_ids"],
            "training_material_sha256": [spec["dataset"]["sha256"]],
            "support_scope": {"claim": "finite_NIST_dataset_regression", "domain": spec["quantity"]["domain"],
                              "statistical_independence": "not_claimed", "generalization": "not_claimed"},
            "reuse_contract": {"files": fit["model_files"], "model_ref": fit["model_ref"],
                               "parameter_origin": "estimated",
                               "training_observation_ids": fit["training_observation_ids"],
                               "training_material_sha256": [spec["dataset"]["sha256"]]},
        }
        record["task_refs"] = {operation: {"task_ref": task["ref"], "result_ref": result["ref"],
                                          "assessment": result["content"]["assessment"]}
                               for operation, (task, result) in completed.items() if task}
        record["checks"] = [
            {"role": "native_model_correspondence", "assessment": "supported", "basis_type": "method_support",
             "model_ref": fit["model_ref"]},
            {"role": "NIST_full_data_reference", **reference["reference_check"]},
            {"role": "evaluation_partition", **{key: evaluation[key] for key in (
                "assessment", "basis_type", "claim", "max_absolute_residual", "mean_squared_residual",
                "evaluation_observation_ids", "statistical_independence", "generalization")}},
            {"role": "model_family_revision", **{key: revision[key] for key in (
                "assessment", "basis_type", "claim", "previous_candidate_ref",
                "replacement_candidate_ref", "revision_basis",
                "model_family_selected_from_evaluation_rows")}},
            {"role": "subdomain_reuse", **{key: reuse[key] for key in (
                "assessment", "basis_type", "claim", "domain", "observation_ids",
                "max_absolute_residual", "same_dataset_source_sha256", "new_acquisition_claimed")}},
        ]
        acceptable = set(spec["goal"].get("acceptable_evidence", ["method_support", "empirical_support"]))
        evidence_ok = all(check["basis_type"] in acceptable for check in record["checks"])
        checks_ok = all(check["assessment"] == "supported" for check in record["checks"])
        record["acceptance"] = {"target_interpretation": True, "development_fit": True,
                                 "nist_reference": reference["reference_check"]["assessment"] == "supported",
                                 "finite_evaluation": evaluation["assessment"] == "supported",
                                 "model_revision": revision["assessment"] == "supported",
                                 "subdomain_reuse": reuse["assessment"] == "supported",
                                 "evidence_categories": evidence_ok, "native_model": True}
        record["open_obligations"] = [{"kind": key, "assessment": "unknown"}
                                      for key, value in record["acceptance"].items() if not value]
        record["outcome"] = {"operation_status": "completed" if checks_ok and evidence_ok else "incomplete",
                             "contribution": "answered" if checks_ok and evidence_ok else "inconclusive",
                             "reason": "stage_nine_target_accepted" if checks_ok and evidence_ok
                             else "stage_nine_scientific_checks_open"}
        if not checks_ok or not evidence_ok:
            return MethodOutcome("incomplete", "inconclusive", "Stage-nine acceptance requirements remain open.",
                                 ({"local_id": "stage9_record", "kind": "evidence", "content": record},),
                                 evidence_names=("stage9_record",), reason="stage_nine_scientific_checks_open")
        claims = (
            "The MMT-typed nonlinear model records estimated nominal parameters and does not assert exact truth.",
            "The fitted model has finite support on the recorded NIST Misra1a rows and subdomain use.",
        )
        judgments = tuple({"local_id": f"stage9_judgment_{index}", "kind": "judgment",
                           "target_ref": {"local_id": "stage9_model"}, "assessment": "supported",
                           "claim": claim, "basis_refs": [{"local_id": "stage9_record"}]}
                          for index, claim in enumerate(claims))
        return MethodOutcome("completed", "answered", "NIST Misra1a nonlinear regression chain completed.",
                             ({"local_id": "stage9_model", "kind": "knowledge", "content": candidate},
                              {"local_id": "stage9_record", "kind": "evidence", "content": record},
                              *judgments), result_names=("stage9_model",), evidence_names=("stage9_record",),
                             judgment_names=tuple(item["local_id"] for item in judgments))

    @staticmethod
    def _wait(record, operation, reason):
        record["open_obligations"] = [{"kind": operation, "assessment": "unknown"}]
        record["outcome"] = {"operation_status": "incomplete", "contribution": "inconclusive",
                             "reason": "stage_nine_task_proposed"}
        return MethodOutcome("incomplete", "inconclusive", reason,
                             ({"local_id": "stage9_record", "kind": "evidence", "content": record},),
                             evidence_names=("stage9_record",), reason="stage_nine_task_proposed")


def validate_outcome(core, request, capability, outcome):
    if request.family != FAMILY:
        return
    if capability.method_id != NonlinearResearchMethod.method_id:
        raise ResearchError("nonlinear root result came from an unregistered coordinator")
    spec = request.contents["spec"]
    if spec != core._content(request.refs["spec"]):
        raise ResearchError("nonlinear target changed after submission")
    records = [item["content"] for item in outcome.declarations
               if item.get("content", {}).get("role") == "StudyRecord"]
    if len(records) != 1 or records[0].get("family") != FAMILY:
        raise ResearchError("nonlinear root contribution needs one scoped StudyRecord")
    record = records[0]
    if record.get("input_refs") != {key: ref.json() for key, ref in request.refs.items()}:
        raise ResearchError("nonlinear evidence does not identify actual frozen inputs")
    if outcome.contribution != "answered":
        return
    required = {"target_interpretation", "development_fit", "nist_reference", "finite_evaluation",
                "model_revision", "subdomain_reuse", "evidence_categories", "native_model"}
    if (set(record.get("acceptance", {})) != required
            or not all(record["acceptance"].values()) or record.get("open_obligations")
            or any(check.get("assessment") != "supported" for check in record.get("checks", []))):
        raise ResearchError("nonlinear root cannot be answered with open checks or obligations")
    result = next((item["content"] for item in outcome.declarations
                   if item.get("local_id") in outcome.result_names), None)
    if not isinstance(result, dict) or result.get("role") != "NonlinearQuantityModel":
        raise ResearchError("nonlinear answer requires an estimated native model")
    if result.get("parameter_origin") != "estimated" or result.get("interval_or_coverage_claimed") is not False:
        raise ResearchError("nonlinear result overstates parameter or coverage semantics")
    if result.get("source_dataset", {}).get("sha256") != spec["dataset"]["sha256"]:
        raise ResearchError("nonlinear result uses different dataset bytes")
