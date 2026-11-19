"""Freeze a structured quantity goal; mathematics remains native MMT content."""

from copy import deepcopy
from pathlib import Path

from .knowledge_query import author_snapshot
from .native_input import freeze_sources
from .semantic_session import merge_files
from .state import ResearchError

FAMILY = "quantity_research_v1"


def _uri(value, name):
    if not isinstance(value, str) or value.count("?") != 2 or any(c.isspace() for c in value):
        raise ResearchError(f"{name} must be a full MMT declaration URI")
    return value


def _exact(value):
    from .quantity_math import exact, parse_exact
    if not isinstance(value, str):
        raise ResearchError("quantity values must be exact numeric strings")
    return exact(parse_exact(value))


def _interval(value, name):
    from .quantity_math import parse_exact
    if not isinstance(value, list) or len(value) != 2:
        raise ResearchError(f"{name} requires two finite endpoints")
    result = [_exact(x) for x in value]
    if parse_exact(result[0]) > parse_exact(result[1]):
        raise ResearchError(f"{name} is empty")
    return result


def prepare_submission(request, base_dir, knowledge_dir):
    if any(k in request for k in ("query", "autonomous", "root_input", "formal_input",
                                   "declarations", "condition_claims", "initial_materials", "initial_refs")):
        raise ResearchError("quantity goals cannot supply internal bindings or another mathematical input")
    goal, world, q = request.get("goal"), request.get("context"), request.get("quantity")
    if not isinstance(goal, dict) or not isinstance(goal.get("question"), str) or not goal["question"].strip():
        raise ResearchError("goal.question is required")
    if not isinstance(world, dict) or not world or not isinstance(q, dict):
        raise ResearchError("context and quantity must be nonempty objects")
    allowed = {"input_port", "output_port", "subject", "environment", "domain",
               "claim", "reference", "observations", "uncertainty", "output_range", "archives"}
    if set(q) - allowed:
        raise ResearchError("quantity accepts target requirements, not providers, routes or formula ASTs")
    value = deepcopy(q)
    for k in ("input_port", "output_port", "subject", "environment"):
        _uri(value.get(k), k)
    value["domain"] = _interval(value.get("domain"), "domain")
    if value.get("claim") not in {"model_analysis", "sample_agreement", "real_world_prediction",
                                   "global_empirical_bound", "coverage_probability"}:
        raise ResearchError("quantity.claim must identify the requested scientific claim")
    evidence = goal.get("acceptable_evidence", ["method_support", "empirical_support"])
    if not isinstance(evidence, list) or not evidence or any(
        x not in {"method_support", "empirical_support", "formal_proof"} for x in evidence
    ):
        raise ResearchError("unsupported evidence requirement")
    if "output_range" in value:
        value["output_range"] = _interval(value["output_range"], "output_range")
    if "reference" in value:
        ref = value["reference"]
        if not isinstance(ref, dict) or set(ref) != {"ref", "max_error"}:
            raise ResearchError("reference requires an MMT ref and max_error")
        _uri(ref["ref"], "reference.ref")
        ref["max_error"] = _exact(ref["max_error"])
        from .quantity_math import parse_exact
        if parse_exact(ref["max_error"]) < 0:
            raise ResearchError("max_error must be nonnegative")
    if "uncertainty" in value:
        u = value["uncertainty"]
        if (not isinstance(u, dict) or not {"means", "covariance", "source"} <= set(u)
                or set(u) - {"means", "covariance", "source", "input_support", "support_basis", "coefficient_treatment"}):
            raise ResearchError("uncertainty requires X/E means, complete covariance and source")
        if not isinstance(u["source"], str) or not u["source"].strip():
            raise ResearchError("uncertainty.source must explain the supplied moments")
        if "coefficient_treatment" in u and u["coefficient_treatment"] not in {"fixed_estimates", "total_measurement"}:
            raise ResearchError("coefficient_treatment must identify fixed_estimates or total_measurement")
        if not isinstance(u["means"], list) or len(u["means"]) != 2:
            raise ResearchError("uncertainty requires means of X and additive output error E")
        u["means"] = [_exact(x) for x in u["means"]]
        if not isinstance(u["covariance"], list) or len(u["covariance"]) != 2 or any(
            not isinstance(row, list) or len(row) != 2 for row in u["covariance"]
        ):
            raise ResearchError("uncertainty requires a complete 2x2 covariance matrix")
        u["covariance"] = [[_exact(x) for x in row] for row in u["covariance"]]
        if "input_support" in u:
            u["input_support"] = _interval(u["input_support"], "uncertainty.input_support")
        if "support_basis" in u and (not isinstance(u["support_basis"], str) or not u["support_basis"].strip()):
            raise ResearchError("uncertainty.support_basis must explain the input support")
    materials = []
    if "observations" in value:
        o = value["observations"]
        fields = {"path", "input_port", "output_port", "subject", "environment", "origin",
                  "purpose", "source", "used_for_model_building", "training_observation_ids",
                  "reference_uncertainty", "reference_uncertainty_basis", "tolerance",
                  "require_measured", "require_holdout"}
        if not isinstance(o, dict) or set(o) - fields:
            raise ResearchError("invalid observations metadata")
        for k in ("input_port", "output_port", "subject", "environment"):
            _uri(o.get(k), "observations." + k)
        if o.get("origin") not in {"measured", "simulation", "synthetic"}:
            raise ResearchError("observations must declare their actual origin")
        if o.get("purpose") not in {"validation", "illustration", "calibration"}:
            raise ResearchError("observations must declare their use")
        if type(o.get("used_for_model_building")) is not bool:
            raise ResearchError("observations must declare model-building use")
        for k in ("require_measured", "require_holdout"):
            if k in o and type(o[k]) is not bool:
                raise ResearchError(f"observations.{k} must be boolean")
        for k in ("source", "path"):
            if not isinstance(o.get(k), str) or not o[k].strip():
                raise ResearchError(f"observations.{k} is required")
        ids = o.get("training_observation_ids", [])
        if not isinstance(ids, list) or any(not isinstance(x, str) or not x for x in ids):
            raise ResearchError("training_observation_ids must be observation identities")
        o["training_observation_ids"] = ids
        o["tolerance"] = _exact(o.get("tolerance"))
        from .quantity_math import parse_exact
        if parse_exact(o["tolerance"]) < 0:
            raise ResearchError("observation tolerance must be nonnegative")
        path = (Path(base_dir) / o.pop("path")).resolve()
        # Validate the actual bytes; Core subsequently freezes the material.
        from .empirical import read_observations
        read_observations(path.read_bytes())
        materials.append({"local_id": "observations", "path": str(path), "format": "text/csv"})
    if value["claim"] == "sample_agreement" and not materials:
        raise ResearchError("sample_agreement requires observations")
    files, archives = freeze_sources(value.get("archives", []), base_dir, additional_core=("quantities.mmt",))
    author = author_snapshot(knowledge_dir, files)
    if author:
        files = merge_files(files, author["files"])
    local = lambda name: {"local_id": name}
    spec = {"family": FAMILY, "schema": 1, "role": "QuantityGoal", "goal": deepcopy(goal),
            "problem_world": deepcopy(world), "quantity": value, "files": files, "archives": archives}
    refs = {"spec": local("spec"), "interpretation": local("interpretation")}
    if materials:
        refs["observations"] = local("observations")
    return {k: v for k, v in request.items() if k != "quantity"} | {
        "initial_materials": materials,
        "declarations": [
            {"local_id": "spec", "kind": "knowledge", "content": spec},
            {"local_id": "interpretation", "kind": "semantic_relation",
             "relation_type": "operational_definition",
             "explanation": "Structured quantity requirements are a candidate interpretation; acceptance requires an explicit interpretation basis.",
             "participants": [{"role": "goal", "ref": local("$goal")},
                              {"role": "spec", "ref": local("spec")}]},
        ],
        "root_input": {"family": FAMILY, "refs": refs, "assumption_refs": []},
    }
