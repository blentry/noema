"""Core-owned, read-only discovery inputs; no scientific judgment is inferred here."""

import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from .semantic_session import digest
from .state import Ref, ResearchError


def author_snapshot(root, base_files):
    root = Path(root)
    if not root.exists():
        return None
    manifest = root / "META-INF/MANIFEST.MF"
    if not manifest.is_file():
        raise ResearchError("author archive manifest is missing")
    props = dict(line.split(":", 1) for line in manifest.read_text().splitlines()
                 if ":" in line and not line.lstrip().startswith("//"))
    if props.get("id", "").strip() != "Noema/knowledge":
        raise ResearchError("author archive id must be Noema/knowledge")
    files = [deepcopy(f) for f in base_files if f["archive"] in ("MMT/urtheories", "Noema/core")]
    for path in [manifest, *sorted((root / "source").rglob("*.mmt"))]:
        if not path.resolve().is_relative_to(root.resolve()):
            raise ResearchError("author source escapes archive")
        raw = path.read_bytes()
        raw.decode("utf-8")
        files.append({"archive": "Noema/knowledge", "path": path.relative_to(root).as_posix(),
                      "sha256": hashlib.sha256(raw).hexdigest(),
                      "bytes_base64": base64.b64encode(raw).decode("ascii")})
    return {"files": files, "origin_path": str(root), "identity": digest(files)}


def historical_functions(core, study):
    """Read exact method results and their own recorded specs, never global truth."""
    found = {}
    rows = core.db.execute("""SELECT DISTINCT v.id, v.revision, v.content_json
        FROM object_versions v JOIN objects o ON o.id=v.id
        JOIN state_members m ON m.object_id=v.id AND m.object_revision=v.revision
        JOIN studies s ON s.state_id=m.state_id
        WHERE o.kind='knowledge' AND v.origin LIKE 'method:%' AND s.study_id != ?
        ORDER BY v.id, v.revision""", (study.id,)).fetchall()
    for row in rows:
        value = json.loads(row["content_json"])
        if value.get("role") != "python_function":
            continue
        ref = Ref(row["id"], row["revision"])
        if value.get("adoption_contract"):
            item = deepcopy(value["adoption_contract"])
            js = core.db.execute("SELECT id,revision FROM judgments WHERE target_id=? AND target_revision=? ORDER BY rowid LIMIT 1",
                                 (ref.id,ref.revision)).fetchall()
            judgment_refs = [{"id": j[0], "revision": j[1]} for j in js]
            evidence_refs = []
            for j in judgment_refs:
                for b in core.inspect({"ref": j})["evidence_refs"]:
                    if b not in evidence_refs: evidence_refs.append(b)
            item.update(candidate=value, source_ref=ref.json(), origin="research",
                        judgment_refs=judgment_refs, evidence_refs=evidence_refs)
            found[(ref.id, ref.revision, digest(item["query"]))] = item
            continue
        judgments = core.db.execute("""SELECT j.id,j.revision,v.content_json FROM judgments j
            JOIN object_versions v ON v.id=j.id AND v.revision=j.revision
            WHERE j.target_id=? AND j.target_revision=? AND v.origin LIKE 'method:%'""",
            (ref.id, ref.revision)).fetchall()
        for j in judgments:
            payload = json.loads(j["content_json"])
            if "spec_ref" not in payload:
                continue
            spec_ref = Ref(**payload["spec_ref"])
            spec = core._content(spec_ref)
            if spec.get("family") != "mmt_research_v1":
                continue
            q = spec["query"]
            if q["operation"] not in ("construct", "check", "organize"):
                continue
            item = {"origin": "research", "source_ref": ref.json(), "spec_ref": spec_ref.json(),
                    "candidate": value, "query": q, "files": spec["files"],
                    "evidence_refs": [], "judgment_refs": []}
            key = ref.id, ref.revision, digest(q)
            existing = found.setdefault(key, item)
            existing["judgment_refs"].append({"id": j["id"], "revision": j["revision"]})
            for b in core.inspect({"ref": existing["judgment_refs"][-1]})["evidence_refs"]:
                if b not in existing["evidence_refs"]:
                    existing["evidence_refs"].append(b)
    return list(found.values())


def prepare_adoption(core, state, request):
    study = core.db.execute("SELECT study_id FROM studies WHERE state_id=?", (state.id,)).fetchone()[0]
    providers = historical_functions(core, Ref(study, 1))
    diagnostics = []
    try:
        author = author_snapshot(core.knowledge_dir, request.contents["spec"]["files"])
    except (OSError, ValueError) as exc:
        author = None
        diagnostics.append({"category": "author_archive", "message": str(exc)})
    previous = None
    _, contribution = core._progress(state).get(request.problem_ref, ("open", None))
    if contribution:
        for ref in core.inspect({"ref": contribution.json()})["evidence_refs"]:
            record = core._content(Ref(**ref))
            if record.get("role") == "StudyRecord" and record.get("adoption_progress"):
                previous = {"record_ref": ref, "progress": record["adoption_progress"]}
    existing = {}
    for ref, kind in core._members(state).values():
        if kind == "knowledge":
            content = core._content(ref)
            if isinstance(content, dict) and content.get("adoption_key"):
                existing[content["adoption_key"]] = ref.json()
    return {"providers": providers, "author": author, "previous": previous, "existing_candidates": existing,
            "diagnostics": diagnostics, "corpus_key": digest({
                "providers": providers, "author": author, "diagnostics": diagnostics})}
