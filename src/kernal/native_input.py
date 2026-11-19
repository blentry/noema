"""Freeze MMT source inputs and construct explicit research records for the core."""

from __future__ import annotations

import base64
import hashlib
from copy import deepcopy
from pathlib import Path, PurePosixPath

from .mmt_runtime import load_runtime
from .state import ResearchError

FAMILY = "mmt_research_v1"


def prepare_submission(request, base_dir):
    if "query" not in request:
        return request
    if any(
        k in request
        for k in ("formal_input", "root_input", "declarations", "condition_claims")
    ):
        raise ResearchError(
            "native query cannot be combined with internal method bindings"
        )
    goal = request.get("goal")
    world = request.get("context")
    query = request["query"]
    if (
        not isinstance(goal, dict)
        or not isinstance(goal.get("question"), str)
        or not goal["question"].strip()
    ):
        raise ResearchError("goal.question is required")
    if not isinstance(world, dict) or not world:
        raise ResearchError("context must identify the problem world")
    if not isinstance(query, dict) or not isinstance(query.get("theory"), str):
        raise ResearchError("query.theory must identify an MMT theory")
    if query.get("operation") not in {"construct", "check", "equation", "organize", "adopt"}:
        raise ResearchError("unsupported research operation")
    if query["operation"] == "adopt" and any(k in query for k in (
        "function_ref", "bindings", "source_precondition_ref",
        "source_postcondition_ref", "solution_parameter", "equation_ref",
    )):
        raise ResearchError("adopt accepts only the target contract, not provider references or bindings")
    for name in ("conditions", "assumptions"):
        values = query.get(name, [])
        if (
            not isinstance(values, list)
            or any(not isinstance(x, str) or "?" not in x for x in values)
            or len(values) != len(set(values))
        ):
            raise ResearchError(
                f"query.{name} must contain unique MMT declaration URIs"
            )
    required = (
        ("equation_ref",)
        if query["operation"] == "equation"
        else ("precondition_ref", "postcondition_ref")
    )
    if query["operation"] == "organize":
        required += (
            "equation_ref",
            "function_ref",
            "source_precondition_ref",
            "source_postcondition_ref",
            "solution_parameter",
        )
    if query["operation"] == "check":
        required += ("function_ref",)
    for name in required:
        if not isinstance(query.get(name), str) or not query[name].strip():
            raise ResearchError(f"query.{name} is required")
    evidence = goal.get("acceptable_evidence", ["method_support"])
    if (
        not isinstance(evidence, list)
        or not evidence
        or any(x not in ("method_support", "formal_proof") for x in evidence)
    ):
        raise ResearchError(
            "goal.acceptable_evidence must list supported evidence categories"
        )
    if "condition_checks" in query:
        raise ResearchError(
            "condition checks are submitted only for an existing candidate"
        )
    files, archives = freeze_sources(query.get("archives", []), base_dir)
    spec = {
        "family": FAMILY,
        "query": deepcopy(query),
        "goal": deepcopy(goal),
        "problem_world": deepcopy(world),
        "archives": archives,
        "files": files,
        "obligations": {
            k: "unknown" for k in ("coverage", "consistency", "non_augmentation")
        },
    }
    local = lambda n: {"local_id": n}
    declarations = [
        {"local_id": "spec", "kind": "knowledge", "content": spec},
        {
            "local_id": "interpretation",
            "kind": "semantic_relation",
            "relation_type": "operational_definition",
            "explanation": "Candidate operationalization of the unchanged goal; the three obligations remain explicit.",
            "participants": [
                {"role": "goal", "ref": local("$goal")},
                {"role": "spec", "ref": local("spec")},
            ],
        },
        {
            "local_id": "goal_candidate",
            "kind": "knowledge",
            "content": {
                "role": "GoalCandidate",
                "goal": deepcopy(goal),
                "problem_world": deepcopy(world),
                "obligations": spec["obligations"],
            },
        },
        {
            "local_id": "composition",
            "kind": "knowledge",
            "content": {
                "role": "CompositionCandidate",
                "theory": query["theory"],
                "operation": query["operation"],
                "hypotheses": query.get("assumptions", []),
            },
        },
    ]
    declarations.append(
        {
            "local_id": "hypothesis_context",
            "kind": "knowledge",
            "content": {
                "role": "HypothesisContext",
                "scope": "this goal candidate",
                "adopted": query.get("assumptions", []),
                "obligations": query.get("conditions", []),
                "status": "unestablished" if query.get("assumptions") else "empty",
            },
        }
    )
    return {k: v for k, v in request.items() if k != "query"} | {
        "declarations": declarations,
        "root_input": {
            "family": FAMILY,
            "refs": {
                n: local(n)
                for n in (
                    "spec",
                    "interpretation",
                    "goal_candidate",
                    "composition",
                    "hypothesis_context",
                )
            },
            "assumption_refs": [],
        },
    }


def freeze_sources(supplied, base_dir, *, additional_core=()):
    """Capture explicit native inputs; both public goal formats share this boundary."""
    runtime = load_runtime()
    files = []

    def capture(path, archive, relative):
        rel = PurePosixPath(relative)
        if rel.is_absolute() or ".." in rel.parts:
            raise ResearchError("source path must be archive relative")
        data = path.read_bytes()
        data.decode("utf-8")
        files.append(
            {
                "archive": archive,
                "path": rel.as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes_base64": base64.b64encode(data).decode("ascii"),
            }
        )

    for key, archive in [
        ("lf_archive", "MMT/urtheories"),
        ("core_archive", "Noema/core"),
    ]:
        root = Path(runtime[key])
        capture(root / "META-INF/MANIFEST.MF", archive, "META-INF/MANIFEST.MF")
        selected = (
            ("meta.mmt", "module-expressions.mmt", "lf.mmt")
            if key == "lf_archive"
            else ("qf_syntax.mmt", "ints_core.mmt", "contracts.mmt", *additional_core)
        )
        for name in selected:
            capture(root / "source" / name, archive, "source/" + name)
    archives = [
        {"id": "MMT/urtheories", "path": "archives/MMT/urtheories"},
        {"id": "Noema/core", "path": "archives/Noema/core"},
    ]
    if not isinstance(supplied, list):
        raise ResearchError("query.archives must be an array")
    ids = {a["id"] for a in archives}
    for entry in supplied:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("sources"), list)
            or not entry["sources"]
        ):
            raise ResearchError("each archive requires explicit nonempty source inputs")
        root = (Path(base_dir) / entry["path"]).resolve()
        text = (root / "META-INF/MANIFEST.MF").read_text(encoding="utf-8")
        props = dict(
            line.split(":", 1)
            for line in text.splitlines()
            if ":" in line and not line.lstrip().startswith("//")
        )
        archive = props.get("id", "").strip()
        if (
            not archive
            or archive in ids
            or any(p in ("..", ".") for p in archive.split("/"))
            or archive.startswith("/")
        ):
            raise ResearchError("invalid or duplicate archive id")
        ids.add(archive)
        archives.append({"id": archive, "path": "archives/" + archive})
        capture(root / "META-INF/MANIFEST.MF", archive, "META-INF/MANIFEST.MF")
        for source in entry.get("sources", []):
            rel = PurePosixPath(source)
            if rel.is_absolute() or ".." in rel.parts or rel.parts[0] != "source":
                raise ResearchError("expected a source/ path")
            path = (root / source).resolve()
            if not path.is_relative_to(root):
                raise ResearchError("source escapes archive")
            capture(path, archive, source)
    if len({(f["archive"], f["path"]) for f in files}) != len(files):
        raise ResearchError("duplicate source input")
    return files, archives
