"""Freeze the bounded NIST Misra1a nonlinear-regression research target."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import Path

from .native_input import freeze_sources
from .semantic_session import digest as stable_digest
from .state import ResearchError

FAMILY = "nonlinear_quantity_v1"
DATASET_ID = "NIST/Misra1a"
DATASET_CSV_SHA256 = "cb56a24eb59ecdbb2061cd320d3425c97f810f8c3765a0048242418ff5286e15"
NIST_RAW_SHA256 = "9d3194d537d9a6bbf92eb819504070923a1885d0191f40b6b3aaeedd130b98e2"
NIST_TEXT_COPY_SHA256 = "8679e2dd54906496437605a047f5de81677ab056bdc73cfa56374a230be72974"
OBSERVATION_IDS = tuple(f"misra1a-{index:02d}" for index in range(1, 15))
DEVELOPMENT_IDS = (
    "misra1a-01", "misra1a-03", "misra1a-05", "misra1a-07",
    "misra1a-09", "misra1a-11", "misra1a-14",
)
EVALUATION_IDS = tuple(item for item in OBSERVATION_IDS if item not in DEVELOPMENT_IDS)
REUSE_DOMAIN = ("114.9", "593.1")


def _uri(value, name):
    if not isinstance(value, str) or value.count("?") != 2 or any(c.isspace() for c in value):
        raise ResearchError(f"{name} must be a full MMT declaration URI")
    return value


def prepare_submission(request, base_dir):
    if any(key in request for key in (
        "study_ref", "supplement", "query", "quantity", "autonomous", "root_input",
        "formal_input", "declarations", "condition_claims", "initial_materials", "initial_refs",
    )):
        raise ResearchError("nonlinear_quantity accepts a new structured target only")
    goal = request.get("goal")
    context = request.get("context")
    target = request.get("nonlinear_quantity")
    if not isinstance(goal, dict) or not isinstance(goal.get("question"), str) or not goal["question"].strip():
        raise ResearchError("goal.question is required")
    if not isinstance(goal.get("interpretation_basis"), str) or not goal["interpretation_basis"].strip():
        raise ResearchError("goal.interpretation_basis must explain the structured target interpretation")
    if not isinstance(context, dict) or not context:
        raise ResearchError("context must identify the study scope")
    if not isinstance(target, dict):
        raise ResearchError("nonlinear_quantity must be an object")
    allowed = {"dataset", "data_path", "input_port", "output_port", "subject", "environment", "domain", "archives"}
    if set(target) - allowed:
        raise ResearchError("nonlinear_quantity contains unsupported fields")
    if target.get("dataset") != DATASET_ID:
        raise ResearchError("stage nine currently supports the NIST Misra1a dataset")
    for field in ("input_port", "output_port", "subject", "environment"):
        _uri(target.get(field), "nonlinear_quantity." + field)
    domain = target.get("domain")
    if domain != ["77.6", "760"]:
        raise ResearchError("Misra1a domain must preserve the published predictor range [77.6, 760]")
    acceptable = goal.get("acceptable_evidence", ["method_support", "empirical_support"])
    if not isinstance(acceptable, list) or not acceptable or any(
        category not in {"method_support", "empirical_support"} for category in acceptable
    ):
        raise ResearchError("stage nine accepts method_support and empirical_support only")

    dataset_path = (Path(base_dir).resolve() / target.get("data_path", "nonlinear/Misra1a.csv")).resolve()
    if not dataset_path.is_file():
        dataset_path = Path(__file__).resolve().parent / "datasets/Misra1a.csv"
    raw = dataset_path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != DATASET_CSV_SHA256:
        raise ResearchError("frozen Misra1a table differs from the reviewed NIST-derived fixture")
    source_path = (Path(base_dir).resolve() / "Misra1a.dat").resolve()
    if not source_path.is_file():
        source_path = Path(__file__).resolve().parent / "datasets/Misra1a.dat"
    source_raw = source_path.read_bytes()
    source_digest = hashlib.sha256(source_raw).hexdigest()
    if source_digest != NIST_TEXT_COPY_SHA256:
        raise ResearchError("archived NIST Misra1a source copy failed its SHA-256 check")

    files, archives = freeze_sources(
        target.get("archives", []), base_dir, additional_core=("quantities.mmt",)
    )
    spec = {
        "family": FAMILY,
        "schema": 1,
        "role": "NonlinearQuantityGoal",
        "goal": deepcopy(goal),
        "problem_world": deepcopy(context),
        "quantity": {
            "dataset": DATASET_ID,
            "model": "Misra1a exponential saturation",
            "input_port": target["input_port"],
            "output_port": target["output_port"],
            "subject": target["subject"],
            "environment": target["environment"],
            "domain": list(domain),
            "claim": "published_dataset_regression",
        },
        "dataset": {
            "format": "csv",
            "sha256": digest,
            "nist_raw_sha256": NIST_RAW_SHA256,
            "archived_source_copy_sha256": source_digest,
            "nist_raw_url": "https://www.itl.nist.gov/div898/strd/nls/data/LINKS/DATA/Misra1a.dat",
            "metadata_url": "https://www.itl.nist.gov/div898/strd/nls/data/misra1a.shtml",
            "certified_values_url": "https://www.itl.nist.gov/div898/strd/nls/data/LINKS/v-misra1a.shtml",
            "certification_method_url": "https://www.itl.nist.gov/div898/strd/nls/data/LINKS/c-misra1a.shtml",
            "observation_ids": list(OBSERVATION_IDS),
            "development_ids": list(DEVELOPMENT_IDS),
            "evaluation_ids": list(EVALUATION_IDS),
            "split_policy": "fixed_interleaved_row_partition_v1",
            "evaluation_independence": "not_claimed",
            "source_provenance_limit": "NIST labels these observed data but publishes no units, acquisition record, reference uncertainty, or calibration chain.",
        },
        "files": files,
        "archives": archives,
    }
    local = lambda name: {"local_id": name}
    return {key: value for key, value in request.items() if key != "nonlinear_quantity"} | {
        "declarations": [
            {"local_id": "spec", "kind": "knowledge", "content": spec},
            {"local_id": "interpretation", "kind": "semantic_relation",
             "relation_type": "operational_definition",
             "explanation": "The goal is the scoped NIST Misra1a nonlinear regression task; it does not assert a real deployment use.",
             "participants": [{"role": "goal", "ref": local("$goal")},
                              {"role": "spec", "ref": local("spec")}]},
            {"local_id": "dataset_use", "kind": "semantic_relation",
             "relation_type": "research_material_use",
             "explanation": "NIST's published observed-data table is frozen as a finite dataset; origin does not certify traceability.",
             "content": {"batch_id": DATASET_ID, "use": "development_and_evaluation",
                         "metadata": {"origin": "measured", "purpose": "calibration",
                                      "source": "NIST StRD Misra1a; published as Observed Data.",
                                      "used_for_model_building": True,
                                      "reference_uncertainty": "unknown",
                                      "statistical_independence": "not_claimed"},
                         "sha256": digest, "observation_ids": list(OBSERVATION_IDS),
                         "identity": stable_digest({"dataset": DATASET_ID, "sha256": digest,
                                                    "observation_ids": list(OBSERVATION_IDS)})},
             "participants": [{"role": "root", "ref": local("$initial_problem")},
                              {"role": "material", "ref": local("dataset")}]},
            {"local_id": "source_use", "kind": "semantic_relation",
             "relation_type": "research_material_use",
             "explanation": "Normalized-text archival copy of the NIST Misra1a ASCII source with the upstream byte digest recorded separately.",
             "content": {"batch_id": DATASET_ID + "/source", "use": "primary_source_copy",
                         "metadata": {"origin": "published_source_copy", "source": spec["dataset"]["nist_raw_url"],
                                      "upstream_sha256": NIST_RAW_SHA256,
                                      "line_ending_normalization": "CRLF-to-LF",
                                      "statistical_independence": "not_applicable"},
                         "sha256": source_digest, "observation_ids": list(OBSERVATION_IDS),
                         "identity": stable_digest({"dataset": DATASET_ID + "/source",
                                                    "sha256": source_digest})},
             "participants": [{"role": "root", "ref": local("$initial_problem")},
                              {"role": "material", "ref": local("nist_source")}]},
        ],
        "initial_materials" : [{"local_id": "dataset", "path": str(dataset_path),
                                "format": "text/csv", "expected_sha256": digest},
                               {"local_id": "nist_source", "path": str(source_path),
                                "format": "text/plain", "expected_sha256": source_digest}],
        "root_input": {"family": FAMILY,
                       "refs": {"spec": local("spec"), "interpretation": local("interpretation"),
                                "dataset": local("dataset"), "nist_source": local("nist_source")},
                       "assumption_refs": []},
    }
