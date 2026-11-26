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


TABLES = """
CREATE TABLE IF NOT EXISTS components(
  id TEXT NOT NULL, version TEXT NOT NULL, ref TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL, category TEXT NOT NULL, PRIMARY KEY(id, version));
CREATE VIRTUAL TABLE IF NOT EXISTS component_words USING fts5(ref UNINDEXED, words);
CREATE TABLE IF NOT EXISTS component_index(
  ref TEXT PRIMARY KEY, version TEXT NOT NULL, category TEXT NOT NULL, composite INTEGER NOT NULL,
  inputs TEXT NOT NULL, outputs TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS output_index(type TEXT NOT NULL, ref TEXT NOT NULL, PRIMARY KEY(type, ref));
CREATE TABLE IF NOT EXISTS packages(ref TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS vocabularies(ref TEXT PRIMARY KEY, vocabulary_id TEXT NOT NULL, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS methods(id TEXT PRIMARY KEY, ref TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS planning(ref TEXT PRIMARY KEY, request TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(key TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS goals(ref TEXT PRIMARY KEY, successor TEXT);
CREATE TABLE IF NOT EXISTS recent(seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.objects = self.directory / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.directory / "library.sqlite3", timeout=60, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.executescript(TABLES)
        from .vocabulary import initialize

        initialize(self)
        from .vocabulary import initialize

        initialize(self)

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

    def material(self, blob_ref, port, media_type, vocabulary_refs=None):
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
            }
        )

    def snapshot(self):
        # A single SQL read transaction fixes lifecycle, package and method rows together.
        with self.read_transaction():
            rows = self.db.execute(
                "SELECT id,version,ref,status FROM components ORDER BY id,version"
            )
            manifest = {
                "kind": "snapshot",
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

    def check_sources(self, component):
        self.read(component["provenance"]["ref"])
        for pred in (*component["contract"]["pre"], *component["contract"]["post"]):
            check_ref = pred["check_ref"]
            if check_ref.startswith("urn:noema:check:sha256:"):
                self.read("sha256:" + check_ref.removeprefix("urn:noema:check:sha256:"))
        for realization in component["realizations"]:
            if realization["kind"] == "data":
                self.read(realization["blob_ref"])
            if realization["kind"] == "bound":
                self.read(realization["executor_digest"])
                binding = realization["binding"]
                if binding.get("type") != "python" and "builtin" not in binding:
                    raise Problem("environment", "Bound realization must identify a local executor")

    def prepare_publication(self, draft):
        from copy import deepcopy
        from .planner import validate_component

        if draft["status"] != "draft":
            raise ValueError("Expected a project draft")
        validate_component(draft, self.catalog())
        self.check_sources(draft)
        component = deepcopy(draft)
        component["status"] = "published"
        for realization in component["realizations"]:
            realization["checked_by"] = [
                self.put(
                    {
                        "kind": "publication_check",
                        "definition_ref": publication_target(component, realization),
                        "verdict": "pass",
                        "scope": "typed interface, contract composition and source availability",
                    }
                )
            ]
        return component

    def publish(self, component):
        from .planner import validate_component

        validate_component(component, self.catalog())
        if component["status"] != "published":
            raise ValueError("New library definitions must have status published")
        ref = self.put(component)
        component_id, version = component["id"], component["version"]
        with self.transaction():
            prior = self.status(component_id, version)
            if prior:
                if self.component_ref(component_id, version) != ref or prior != "published":
                    raise Problem("version_conflict", f"{component_id}@{version} already exists")
                return ref
            self.check_sources(component)
            for realization in component["realizations"]:
                target = publication_target(component, realization)
                for ref_check in realization["checked_by"]:
                    check = self.get(ref_check)
                    if not isinstance(check, dict) or (
                        check.get("kind"),
                        check.get("verdict"),
                        check.get("definition_ref"),
                    ) != ("publication_check", "pass", target):
                        raise Problem(
                            "guarantee_shortfall",
                            "Publication record does not cover this realization",
                        )
            category = component_id.split("/")[-2]
            self.db.execute(
                "INSERT INTO components VALUES(?,?,?,?,?)",
                (component_id, version, ref, "published", category),
            )
            text = " ".join(
                [
                    component["title"],
                    component["summary"],
                    component_id,
                    category,
                    *component.get("aliases", []),
                    *(p["type"] for p in component["interface"]["outputs"]),
                ]
            )
            self.db.execute("INSERT INTO component_words(ref,words) VALUES(?,?)", (ref, text))
            interface = component["interface"]
            self.db.execute(
                "INSERT INTO component_index VALUES(?,?,?,?,?,?)",
                (
                    ref,
                    version,
                    category,
                    any(r["kind"] == "composite" for r in component["realizations"]),
                    encode(interface["inputs"]).decode(),
                    encode(interface["outputs"]).decode(),
                ),
            )
            self.db.executemany(
                "INSERT INTO output_index VALUES(?,?)",
                ((t, ref) for t in {p["type"] for p in interface["outputs"]}),
            )
        return ref

    def lifecycle(self, ref, status):
        row = self.db.execute("SELECT status FROM components WHERE ref=?", (ref,)).fetchone()
        if not row:
            raise Problem("reference_unavailable", f"Unknown component {ref}")
        if row[0] == "withdrawn" and status != "withdrawn":
            raise ValueError("A withdrawn version cannot be restored")
        self.db.execute("UPDATE components SET status=? WHERE ref=?", (status, ref))

    def active_goal(self, goal_ref):
        row = self.db.execute("SELECT successor FROM goals WHERE ref=?", (goal_ref,)).fetchone()
        return row is None or row[0] is None

    def record_goal(self, goal):
        ref = self.put(goal)
        self.db.execute("INSERT OR IGNORE INTO goals(ref) VALUES(?)", (ref,))
        return ref
