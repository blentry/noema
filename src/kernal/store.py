"""Immutable bytes, versioned definitions and local library indexes."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from .database import SCHEMA
from tempfile import NamedTemporaryFile


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def digest(value):
    return "sha256:" + sha256(encode(value)).hexdigest()


def publication_target(component, realization):
    fields = {k: v for k, v in component.items() if k not in ("status", "realizations")}
    fields["realization"] = {k: v for k, v in realization.items() if k != "checked_by"}
    return digest(fields)


class Problem(ValueError):
    def __init__(self, code, message, path=""):
        super().__init__(message)
        self.code = code
        self.path = path


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.objects = self.directory / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.directory / "library.sqlite3", timeout=60, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @contextmanager
    def writer(self):
        # A local process may be restarted between calls to the CLI or MCP server.
        with (self.directory / "writer.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @contextmanager
    def transaction(self):
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def blob(self, data):
        key = sha256(data).hexdigest()
        path = self.objects / key
        if not path.exists():
            with NamedTemporaryFile(dir=self.objects, delete=False) as out:
                try:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                    os.replace(out.name, path)
                finally:
                    Path(out.name).unlink(missing_ok=True)
            fd = os.open(self.objects, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return "sha256:" + key

    def read(self, ref):
        if not isinstance(ref, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", ref):
            raise Problem("reference_unavailable", f"Invalid reference {ref!r}")
        try:
            data = (self.objects / ref[7:]).read_bytes()
        except FileNotFoundError:
            raise Problem("reference_unavailable", f"Unavailable reference {ref}") from None
        if sha256(data).hexdigest() != ref[7:]:
            raise Problem("reference_unavailable", f"Digest mismatch for {ref}")
        return data

    def put(self, value):
        return self.blob(encode(value))

    def get(self, ref):
        return json.loads(self.read(ref))

    def material(self, blob_ref, port, media_type, vocabulary_refs=None, *, origin=None):
        from . import semantics
        from .contracts import validate

        validate("port", port)
        if port["direction"] != "out":
            raise ValueError("Material must describe a source port")
        raw = self.read(blob_ref)
        if semantics.current() is None:
            raise ValueError("A fixed semantic scope is required to create a material")
        refs = semantics.pin_ports([port], vocabulary_refs, material=True)
        semantics.validate_bytes(raw, port, semantics.current().author(refs).encoding(port["type"]))
        return self.put(
            {
                "kind": "material",
                "blob_ref": blob_ref,
                "port": port,
                "media_type": media_type,
                "vocabulary_refs": refs,
                "size": len(raw),
                **(origin or {}),
            }
        )

    def recent(self, kind, ref):
        self.db.execute("INSERT OR REPLACE INTO recent(kind,ref) VALUES(?,?)", (kind, ref))

    def governance_seq(self):
        return self.db.execute("SELECT COALESCE(MAX(seq),0) FROM governance_events").fetchone()[0]

    def snapshot(self):
        # A single SQL read transaction fixes lifecycle, package and method rows together.
        with self.read_transaction():
            rows = self.db.execute(
                "SELECT id,version,ref,status FROM components ORDER BY id,version"
            )

            manifest = {
                "kind": "snapshot",
                "governance_seq": self.governance_seq(),
                "components": [dict(r) for r in rows],
                "packages": [
                    r[0] for r in self.db.execute("SELECT ref FROM packages ORDER BY ref")
                ],
                "methods": [r[0] for r in self.db.execute("SELECT ref FROM methods ORDER BY id")],
                "vocabularies": [
                    r[0] for r in self.db.execute("SELECT ref FROM vocabularies ORDER BY ref")
                ],
            }
        return self.put(manifest)

    @contextmanager
    def read_transaction(self):
        if self.db.in_transaction:
            yield
            return
        self.db.execute("BEGIN")
        try:
            yield
        finally:
            self.db.rollback()

    def catalog(self, snapshot=None):
        snapshot_doc = self.get(snapshot or self.snapshot())
        if not isinstance(snapshot_doc, dict) or snapshot_doc.get("kind") != "snapshot":
            raise ValueError("Expected a library snapshot")
        return {
            (r["id"], r["version"]): dict(self.get(r["ref"]), status=r["status"])
            for r in snapshot_doc["components"]
        }

    def status(self, component_id, version):
        row = self.db.execute(
            "SELECT status FROM components WHERE id=? AND version=?", (component_id, version)
        ).fetchone()
        return row[0] if row else None

    def component_ref(self, component_id, version):
        row = self.db.execute(
            "SELECT ref FROM components WHERE id=? AND version=?", (component_id, version)
        ).fetchone()
        if not row:
            raise Problem("reference_unavailable", f"Unknown component {component_id}@{version}")
        return row[0]

    def active_goal(self, goal_ref):
        row = self.db.execute("SELECT successor FROM goals WHERE ref=?", (goal_ref,)).fetchone()
        return row is None or row[0] is None

    def record_goal(self, goal):
        ref = self.put(goal)
        self.db.execute("INSERT OR IGNORE INTO goals(ref) VALUES(?)", (ref,))
        return ref
