"""Core-owned quantity search views, acceptance defense, and read-only summaries."""

import json
import hashlib
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from .quantity_input import FAMILY
from .semantic_session import digest
from .state import Ref, ResearchError
from .quantity_provenance import merge_provenance


def definition_key(model):
    return digest({k: model[k] for k in ("ref", "input", "output", "subject", "environment",
                                        "slope", "intercept", "domain")})


def prepare(core, state, request):
    study = core.db.execute("SELECT study_id FROM studies WHERE state_id=?", (state.id,)).fetchone()[0]
    sources = [{"files": request.contents["spec"]["files"], "origin": "submission"}]
    training = {}
    for row in core.db.execute(
        """SELECT DISTINCT v.id,v.revision,v.content_json FROM object_versions v
        JOIN objects o ON o.id=v.id JOIN state_members m ON m.object_id=v.id AND m.object_revision=v.revision
        JOIN studies s ON s.state_id=m.state_id
        WHERE o.kind='knowledge' AND (v.origin LIKE 'method:quantity-research@%'
          OR v.origin LIKE 'method:model-revision@%') AND s.study_id!=?
        ORDER BY v.id,v.revision""", (study,)
    ):
        value = json.loads(row["content_json"])
        if value.get("role") != "QuantityModel" or not value.get("reuse_contract"):
            continue
        for key in (value.get("source_definition_key"), definition_key(value["model"]),
                    *value["reuse_contract"].get("provenance_keys", [])):
            if key:
                training[key] = merge_provenance(training.get(key), value["reuse_contract"])
        ref = {"id": row["id"], "revision": row["revision"]}
        js = core.db.execute("SELECT id,revision FROM judgments WHERE target_id=? AND target_revision=?",
                             (ref["id"], ref["revision"])).fetchall()
        judgments = [{"id": j[0], "revision": j[1]} for j in js]
        evidence = []
        for judgment in judgments:
            for basis in core.inspect({"ref": judgment})["evidence_refs"]:
                if basis not in evidence:
                    evidence.append(basis)
        sources.append({"origin": "research", **deepcopy(value["reuse_contract"]),
                        "source_ref": ref, "judgment_refs": judgments, "evidence_refs": evidence})
    previous = None
    _, contribution = core._progress(state).get(request.problem_ref, ("open", None))
    if contribution:
        for ref in core.inspect({"ref": contribution.json()})["evidence_refs"]:
            value = core._content(Ref(**ref))
            if value.get("role") == "StudyRecord" and value.get("family") == FAMILY:
                previous = {"ref": ref, "record": value}
                break
    implementation = sorted(Path(__file__).parent.glob("*.py")) + sorted(
        Path(__file__).parent.glob("worker/src/main/scala/noema/*.scala"))
    corpus_key = digest({"sources": sources, "implementation": [
        {"path": str(p.relative_to(Path(__file__).parent)), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in implementation]})
    return replace(request, contents={**request.contents, "quantity_search": {
        "sources": sources, "previous": previous, "corpus_key": corpus_key, "training": training}},
        search_context={"corpus_key": corpus_key, "progress": previous["ref"] if previous and not
                        previous["record"].get("progress", {}).get("done") else None})


def eligible(request):
    search = request.contents["quantity_search"]
    previous = search["previous"]
    if previous is None:
        return True
    p = previous["record"]["progress"]
    return (p.get("corpus_key") != search["corpus_key"] or not p.get("done")
            or p.get("retryable") and request.timeout_ms > p.get("budget", 0))


def validate_result(core, request, capability, outcome):
    if request.family != FAMILY:
        return
    if capability.method_id != "quantity-research" or request.contents["spec"] != core._content(request.refs["spec"]):
        raise ResearchError("quantity outcome does not match its immutable input/method")
    records = [d["content"] for d in outcome.declarations
               if d.get("content", {}).get("role") == "StudyRecord"]
    if len(records) != 1 or records[0].get("family") != FAMILY:
        raise ResearchError("quantity outcome requires one scoped StudyRecord")
    record = records[0]
    if record.get("input_refs") != {k: r.json() for k, r in request.refs.items()}:
        raise ResearchError("quantity evidence does not identify its actual inputs")
    allowed = {Ref(**s["source_ref"]) for s in request.contents["quantity_search"]["sources"] if s.get("source_ref")}
    for source in request.contents["quantity_search"]["sources"]:
        allowed.update(Ref(**r) for r in source.get("judgment_refs", []) + source.get("evidence_refs", []))
    if request.contents["quantity_search"]["previous"]:
        allowed.add(Ref(**request.contents["quantity_search"]["previous"]["ref"]))
    if not set(outcome.imported_refs) <= allowed:
        raise ResearchError("quantity source references are outside the frozen research view")
    if outcome.contribution == "answered":
        required = {"interpretation", "context", "domain", "mathematics", "requirements",
                    "evidence", "final_native"}
        if set(record.get("acceptance", {})) != required or any(
            value is not True for value in record["acceptance"].values()
        ) or record.get("open_obligations"):
            raise ResearchError("quantity answer has unestablished acceptance obligations")
        if not record.get("checks") or any(x.get("assessment") != "supported" for x in record["checks"]):
            raise ResearchError("quantity answer lacks supported checks")
        accepted = request.contents["spec"]["goal"].get("acceptable_evidence", ["method_support", "empirical_support"])
        if any(x.get("basis_type") not in accepted for x in record["checks"]):
            raise ResearchError("quantity evidence is not accepted by the target")
        q = request.contents["spec"]["quantity"]
        roles = {"exact_quantity_adaptation", "final_native_correspondence"}
        for field, role in (("reference", "deterministic_model_approximation"),
                            ("output_range", "output_range"),
                            ("uncertainty", "affine_uncertainty_propagation"),
                            ("observations", "finite_observation_agreement")):
            if field in q:
                roles.add(role)
        if q["claim"] not in {"model_analysis", "sample_agreement"} or not roles <= {c.get("role") for c in record["checks"]}:
            raise ResearchError("quantity answer omits a required target check")


def overview(core, state, members):
    result = []
    progress = core._progress(state)
    for ref, kind in members.values():
        if kind != "problem" or core._content(ref).get("method_input", {}).get("family") != FAMILY:
            continue
        status, contribution = progress[ref]
        item = {"problem_ref": ref.json(), "status": status, "checks": [], "open_obligations": []}
        if contribution:
            for basis in core.inspect({"ref": contribution.json()})["evidence_refs"]:
                record = core._content(Ref(**basis))
                if record.get("family") == FAMILY:
                    item.update({k: record.get(k) for k in ("checks", "open_obligations", "progress", "outcome")})
                    item["record_ref"] = basis
        result.append(item)
    return result
