"""Freeze revision goals and append-only material uses without reframing roots."""

from copy import deepcopy
import hashlib
from pathlib import Path

from .empirical import read_observations
from .quantity_input import _exact, _uri
from .semantic_session import digest
from .state import ResearchError

FAMILY = "quantity_revision_v1"
ROLES = ("development", "final_validation")


def is_revision(quantity):
    return isinstance(quantity, dict) and any(k in quantity for k in (*ROLES, "validation"))


def normalize_batch(value, role, base_dir):
    if not isinstance(value, dict):
        raise ResearchError("material batch must be an object")
    allowed = {"batch_id", "path", "input_port", "output_port", "subject", "environment",
               "origin", "purpose", "source", "used_for_model_building", "training_observation_ids",
               "reference_uncertainty", "reference_uncertainty_basis", "precision"}
    if set(value) - allowed:
        raise ResearchError("material batches describe data and use, not model or method hints")
    data = deepcopy(value)
    for key in ("batch_id", "path", "source"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ResearchError(f"batch.{key} is required")
    for key in ("input_port", "output_port", "subject", "environment"):
        _uri(data.get(key), "batch." + key)
    if data.get("origin") not in {"measured", "simulation", "synthetic"}:
        raise ResearchError("batch.origin must state the actual material origin")
    data.setdefault("purpose", "validation" if role == "final_validation" else "calibration")
    if data["purpose"] not in {"validation", "calibration", "illustration"}:
        raise ResearchError("invalid material purpose")
    if type(data.get("used_for_model_building")) is not bool:
        raise ResearchError("batch must declare known prior model-building use")
    ids = data.setdefault("training_observation_ids", [])
    if not isinstance(ids, list) or any(not isinstance(x, str) or not x.strip() for x in ids):
        raise ResearchError("training_observation_ids must be explicit observation identities")
    for key in ("reference_uncertainty", "reference_uncertainty_basis"):
        if key in data and not isinstance(data[key], str):
            raise ResearchError(f"batch.{key} must be text")
    if "precision" in data:
        p = data["precision"]
        if role != "development" or not isinstance(p, dict) or set(p) - {"relative_variance", "scale", "basis"}:
            raise ResearchError("precision describes development response-error variances")
        if not isinstance(p.get("relative_variance", {}), dict):
            raise ResearchError("relative_variance maps observation IDs to exact values")
        if any(not isinstance(k, str) or not k for k in p.get("relative_variance", {})):
            raise ResearchError("precision requires observation identity keys")
        if any(k in p and not isinstance(p[k], str) for k in ("scale", "basis")):
            raise ResearchError("precision scale and basis must be text")
        p["relative_variance"] = {k: _exact(v) for k, v in p.get("relative_variance", {}).items()}
    path = (Path(base_dir) / data.pop("path")).resolve()
    raw = path.read_bytes()
    rows = read_observations(raw)
    descriptor = {"batch_id": data.pop("batch_id"), "use": role, "metadata": data,
                  "sha256": hashlib.sha256(raw).hexdigest(),
                  "observation_ids": [r["id"] for r in rows]}
    descriptor["identity"] = digest(descriptor)
    return descriptor, path


def batch_declarations(groups, base_dir, root, existing=None):
    materials, declarations, seen = [], [], dict(existing or {})
    for role in ROLES:
        values = groups.get(role, [])
        if not isinstance(values, list):
            raise ResearchError(f"{role} must be a list (empty means material is pending)")
        for value in values:
            batch, path = normalize_batch(value, role, base_dir)
            key = batch["batch_id"]
            if key in seen:
                if seen[key] != batch["identity"]:
                    raise ResearchError("batch_id already identifies different content or use")
                continue
            seen[key] = batch["identity"]
            name = "batch_" + str(len(materials))
            materials.append({"local_id": name, "path": str(path), "format": "text/csv",
                              "expected_sha256": batch["sha256"]})
            declarations.append({"local_id": name + "_use", "kind": "semantic_relation",
                "relation_type": "research_material_use", "content": batch,
                "explanation": "Immutable material assigned to a declared research use; this is not scientific support.",
                "participants": [{"role": "root", "ref": root},
                                 {"role": "material", "ref": {"local_id": name}}]})
    return materials, declarations


def prepare_submission(request, base_dir, knowledge_dir):
    from .quantity_input import prepare_submission as prepare_quantity

    if "study_ref" in request or "supplement" in request:
        raise ResearchError("start a revision goal once; use supplement to continue its materials")
    q = request.get("quantity")
    if not isinstance(q, dict) or "observations" in q:
        raise ResearchError("revision material roles cannot be combined with legacy observations")
    if q.get("claim") != "sample_agreement":
        raise ResearchError("revision supports the finite sample_agreement claim")
    validation = q.get("validation")
    if not isinstance(validation, dict) or set(validation) - {"tolerance", "require_measured"}:
        raise ResearchError("validation requires fixed tolerance and optional require_measured")
    validation = deepcopy(validation)
    validation["tolerance"] = _exact(validation.get("tolerance"))
    from .quantity_math import parse_exact
    if parse_exact(validation["tolerance"]) < 0:
        raise ResearchError("validation tolerance must be nonnegative")
    validation.setdefault("require_measured", False)
    if type(validation["require_measured"]) is not bool:
        raise ResearchError("validation.require_measured must be boolean")
    # Reuse the established quantity parser for the exact target and native
    # closure. No observations or material contents enter the scientific spec.
    native = deepcopy(request)
    native["quantity"] = {k: v for k, v in q.items() if k not in (*ROLES, "validation")}
    native["quantity"]["claim"] = "model_analysis"
    result = prepare_quantity(native, base_dir, knowledge_dir)
    spec = next(x["content"] for x in result["declarations"] if x["local_id"] == "spec")
    spec.update(family=FAMILY, role="QuantityRevisionGoal")
    spec["quantity"].update(claim="sample_agreement", validation=validation)
    spec["revision_contract"] = "forward_affine_finite_materials_v1"
    result["root_input"]["family"] = FAMILY
    materials, uses = batch_declarations(q, base_dir, {"local_id": "$initial_problem"})
    result["initial_materials"] = materials
    result["declarations"].extend(uses)
    return result


def supplement(core, request, base_dir):
    from .research_tasks import root_problem, material_batches

    if set(request) != {"study_ref", "supplement"}:
        raise ResearchError("supplement may only append material uses to an existing goal")
    values = request["supplement"]
    if not isinstance(values, dict) or not values or set(values) - set(ROLES):
        raise ResearchError("supplement accepts development and final_validation batches")
    study, state, members = core._study(request["study_ref"])
    root = root_problem(core, state, members)
    if root is None or core._progress(state)[root][0] != "open":
        raise ResearchError("material supplementation requires an open revision root")
    batches = material_batches(core, state, root)
    materials, declarations = batch_declarations(values, base_dir, root.json(),
                                                {b["batch_id"]: b["identity"] for b in batches})
    return core._publish({"study_ref": study.json(), "initial_materials": materials,
                          "declarations": declarations}, base_dir=base_dir)
