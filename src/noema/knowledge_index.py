"""Opt-in workspace leads with a rebuildable SQLite metadata index.

The caller supplies the project's enabled flag. Metadata descriptors make the
index disposable. Original run files remain in their projects and are read only
when a selected lead is stored or inspected in detail.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Iterable

from .components import _aliases, _match, _page, _page_bounds, _search_fields, _search_query, _search_rank
from .model import ContractError, canonical, digest


_SCHEMA = """
CREATE TABLE records (
    id TEXT PRIMARY KEY, project TEXT NOT NULL, revision TEXT NOT NULL, metadata TEXT NOT NULL
);
CREATE INDEX records_project ON records(project);
CREATE TABLE tags (
    kind TEXT NOT NULL, value TEXT NOT NULL,
    record_id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    PRIMARY KEY(kind, value, record_id)
);
CREATE TABLE search_terms (
    token TEXT NOT NULL, record_id TEXT NOT NULL REFERENCES records(id) ON DELETE CASCADE,
    PRIMARY KEY(token, record_id)
);
"""


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".lead-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(canonical(value))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"A knowledge lead requires a nonempty {field}")
    return value


def _metadata(record: dict) -> dict:
    if not isinstance(record, dict):
        raise ContractError("A knowledge lead must be an object")
    value = deepcopy(record)
    for field in ("id", "project", "kind", "path", "title"):
        _text(value.get(field), field)
    for field in ("project", "path"):
        path = Path(value[field]).expanduser()
        if not path.is_absolute():
            raise ContractError(f"Knowledge lead {field} must be an absolute path")
        value[field] = str(path.resolve())
    for field in ("concepts", "relations"):
        values = value.setdefault(field, [])
        if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
            raise ContractError(f"Knowledge lead {field} must be an array of names")
        value[field] = sorted(set(values))
    _aliases(value.get("metadata", {}))
    _aliases({"aliases": value.get("aliases", [])})
    if "revision" in value:
        _text(value["revision"], "revision")
    # Material values and full evidence belong to the selected source record.
    for field in ("inputs", "outputs", "evidence", "materials", "values", "events",
                  "schema", "assets", "process", "cases", "definition"):
        value.pop(field, None)
    return value


def _insert(db: sqlite3.Connection, metadata: dict) -> None:
    identity = metadata["id"]
    existing = db.execute("SELECT project FROM records WHERE id = ?", (identity,)).fetchone()
    if existing is not None and existing[0] != metadata["project"]:
        raise ContractError("A knowledge lead id is already used by another project")
    db.execute("DELETE FROM records WHERE id = ?", (identity,))
    db.execute("INSERT INTO records VALUES (?, ?, ?, ?)",
               (identity, metadata["project"], metadata.get("revision", ""),
                canonical(metadata).decode()))
    tags = [(kind, value, identity) for kind, field in (("concept", "concepts"), ("relation", "relations"))
            for value in metadata[field]]
    db.executemany("INSERT INTO tags VALUES (?, ?, ?)", tags)
    tokens = sorted({token for field in _search_fields(metadata) for token in field})
    db.executemany("INSERT INTO search_terms VALUES (?, ?)",
                   [(token, identity) for token in tokens])


class Index:
    """Derived workspace metadata. Search never opens material or run files."""

    def __init__(self, workspace: Path | str):
        self.directory = Path(workspace).expanduser().resolve() / ".noema"
        self.path = self.directory / "catalog.sqlite"
        self.sources = self.directory / "catalog-records"
        self.metrics = {"metadata_reads": 0, "source_reads": 0, "source_bytes": 0}

    @contextmanager
    def _database(self):
        if not self.path.exists():
            self.rebuild()
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def store(self, record: dict, *, enabled: bool = False) -> dict:
        """Index one enabled-project update, or remove that disabled project's leads."""
        if type(enabled) is not bool:
            raise ContractError("The caller must supply a boolean enabled flag")
        project = str(Path(_text(record.get("project"), "project")).expanduser().resolve())
        if not enabled:
            return self.forget(project)
        metadata = _metadata(record)
        raw = Path(metadata["path"]).read_bytes()
        self.metrics["source_reads"] += 1
        self.metrics["source_bytes"] += len(raw)
        actual = digest(raw)
        if "digest" in metadata and metadata["digest"] != actual:
            raise ContractError("Knowledge lead source fingerprint mismatch")
        metadata["digest"] = actual
        descriptor = self.sources / (digest(metadata["id"])[7:] + ".json")
        if descriptor.exists():
            existing = json.loads(descriptor.read_bytes())
            if existing.get("project") != metadata["project"]:
                raise ContractError("A knowledge lead id is already used by another project")
        with self._database() as db:
            _insert(db, metadata)
            _write(descriptor, metadata)
        return {"indexed": True, "id": metadata["id"], "project": project}

    def forget(self, project: Path | str) -> dict:
        """Remove derived descriptors and index rows while preserving original records."""
        project = str(Path(project).expanduser().resolve())
        if not self.path.exists() and not self.sources.exists():
            return {"indexed": False, "project": project, "removed": 0}
        with self._database() as db:
            identities = [row[0] for row in db.execute("SELECT id FROM records WHERE project = ?", (project,))]
            for identity in identities:
                (self.sources / (digest(identity)[7:] + ".json")).unlink(missing_ok=True)
            db.execute("DELETE FROM records WHERE project = ?", (project,))
        return {"indexed": False, "project": project, "removed": len(identities)}

    def search(self, query: str | None = None, concept: str | None = None,
               relation: str | None = None, *, offset: int = 0, limit: int = 20) -> dict:
        _page_bounds(offset, limit)
        normalized = _search_query(query)
        conditions, parameters = [], []
        for kind, value in (("concept", concept), ("relation", relation)):
            if value is not None:
                conditions.append("r.id IN (SELECT record_id FROM tags WHERE kind = ? AND value = ?)")
                parameters.extend((kind, _text(value, kind)))
        if normalized is not None:
            tokens = sorted(set(normalized))
            placeholders = ", ".join("?" for _ in tokens)
            conditions.append("r.id IN (SELECT record_id FROM search_terms WHERE token IN ("
                              + placeholders + ") GROUP BY record_id HAVING count(*) = ?)")
            parameters.extend([*tokens, len(tokens)])
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        if not self.path.exists() and not self.sources.exists():
            return _page([], offset, limit, 0)
        with self._database() as db:
            db.create_function("discovery_rank", 1, lambda raw:
                               _search_rank(_search_fields(json.loads(raw)), normalized),
                               deterministic=True)
            total = db.execute("SELECT count(*) FROM records r" + where, parameters).fetchone()[0]
            order = "discovery_rank(r.metadata), " if normalized is not None else ""
            rows = db.execute("SELECT r.metadata FROM records r" + where
                              + " ORDER BY " + order + "r.id, r.revision LIMIT ? OFFSET ?",
                              (*parameters, min(limit, total), min(offset, total))).fetchall()
        self.metrics["metadata_reads"] += len(rows)
        items = []
        for row in rows:
            metadata = json.loads(row[0])
            items.append({**metadata, "match": _match(metadata, normalized, concept=concept,
                                                      relation=relation)})
        return _page(items, offset, limit, total)

    def detail(self, identity: str) -> dict:
        """Read and verify only the explicitly selected lead's original JSON record."""
        if not self.path.exists() and not self.sources.exists():
            raise KeyError(identity)
        with self._database() as db:
            row = db.execute("SELECT metadata FROM records WHERE id = ?", (identity,)).fetchone()
        if row is None:
            raise KeyError(identity)
        metadata = json.loads(row[0])
        self.metrics["metadata_reads"] += 1
        raw = Path(metadata["path"]).read_bytes()
        self.metrics["source_reads"] += 1
        self.metrics["source_bytes"] += len(raw)
        if digest(raw) != metadata["digest"]:
            raise ContractError("Knowledge lead source changed since it was indexed")
        return {"metadata": metadata, "record": json.loads(raw)}

    def rebuild(self, records: Iterable[dict] | None = None) -> dict:
        """Rebuild SQLite from enabled-project metadata descriptors without reading sources."""
        self.directory.mkdir(parents=True, exist_ok=True)
        if records is None:
            records = [json.loads(path.read_bytes()) for path in sorted(self.sources.glob("*.json"))]
        values = [_metadata(record) for record in records]
        descriptor, temporary = tempfile.mkstemp(prefix=".catalog-", dir=self.directory)
        os.close(descriptor)
        db = sqlite3.connect(temporary)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.executescript(_SCHEMA)
            with db:
                for metadata in values:
                    _insert(db, metadata)
            db.close()
            os.replace(temporary, self.path)
        finally:
            db.close()
            Path(temporary).unlink(missing_ok=True)
        return {"indexed_records": len(values), "path": str(self.path)}


def store(workspace: Path | str, record: dict, *, enabled: bool = False) -> dict:
    return Index(workspace).store(record, enabled=enabled)


def search(workspace: Path | str, query: str | None = None, concept: str | None = None,
           relation: str | None = None, *, offset: int = 0, limit: int = 20) -> dict:
    return Index(workspace).search(query=query, concept=concept, relation=relation,
                                   offset=offset, limit=limit)


def detail(workspace: Path | str, identity: str) -> dict:
    return Index(workspace).detail(identity)


def rebuild(workspace: Path | str) -> dict:
    return Index(workspace).rebuild()
