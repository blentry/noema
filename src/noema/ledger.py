"""Durable local execution records and workspace physical state."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import local
from uuid import uuid4

from .model import Component, Program, canonical, digest


def _now():
    return datetime.now(timezone.utc).isoformat()


def _json(value):
    return canonical(value).decode("utf-8")


def _rows(cursor, values):
    return dict(zip((column[0] for column in cursor.description), values))


def _owner(pid):
    """Include the boot and start ticks so a reused PID cannot own a run."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] in {"Z", "X"}:
            return None
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{fields[19]}"
    except (OSError, IndexError):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return f"pid:{pid}"


def _text(value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _workspace_text(value, label):
    _text(value, label)
    if not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, component TEXT NOT NULL, revision TEXT NOT NULL,
    fingerprint TEXT, inputs TEXT NOT NULL, base TEXT, simulation INTEGER NOT NULL,
    status TEXT NOT NULL, detail TEXT, owner_pid INTEGER NOT NULL, owner_start TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), sequence INTEGER NOT NULL,
    kind TEXT NOT NULL, detail TEXT NOT NULL, recorded_at TEXT NOT NULL,
    UNIQUE(run_id, sequence)
);
CREATE TABLE IF NOT EXISTS requests (
    key TEXT PRIMARY KEY, payload_digest TEXT NOT NULL, payload TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS request_runs (
    key TEXT PRIMARY KEY, payload_digest TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES runs(id)
);
CREATE TABLE IF NOT EXISTS blobs (
    ref TEXT NOT NULL, media_type TEXT NOT NULL, size INTEGER NOT NULL,
    PRIMARY KEY(ref, media_type)
);
CREATE TABLE IF NOT EXISTS frames (
    run_id TEXT NOT NULL REFERENCES runs(id), path TEXT NOT NULL, frame TEXT NOT NULL,
    PRIMARY KEY(run_id, path)
);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS artifacts (
    run_id TEXT NOT NULL REFERENCES runs(id), role TEXT NOT NULL, name TEXT NOT NULL,
    ref TEXT NOT NULL, PRIMARY KEY(run_id, role, name)
);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), key TEXT NOT NULL,
    detail TEXT NOT NULL, answer TEXT, UNIQUE(run_id, key)
);
CREATE TABLE IF NOT EXISTS findings (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS physical.objects (
    simulation INTEGER NOT NULL, object_id TEXT NOT NULL, state TEXT NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(simulation, object_id)
);
CREATE TABLE IF NOT EXISTS physical.states (
    simulation INTEGER NOT NULL, object_id TEXT NOT NULL, state TEXT NOT NULL,
    PRIMARY KEY(simulation, object_id, state)
);
CREATE TABLE IF NOT EXISTS physical.reservations (
    simulation INTEGER NOT NULL, run_id TEXT NOT NULL, event TEXT NOT NULL,
    project TEXT NOT NULL, object_id TEXT NOT NULL, state TEXT NOT NULL, mode TEXT NOT NULL,
    released INTEGER NOT NULL DEFAULT 0, successor_state TEXT, consumed INTEGER,
    PRIMARY KEY(simulation, run_id, event, object_id)
);
CREATE TABLE IF NOT EXISTS workspace.projects (
    project TEXT PRIMARY KEY, database TEXT NOT NULL, registered_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace.withdrawals (
    id TEXT PRIMARY KEY, identity TEXT NOT NULL, reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('active', 'restored')),
    created_at TEXT NOT NULL, restored_at TEXT, restore_reason TEXT,
    project TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS workspace.active_withdrawal_identity
    ON withdrawals(identity) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS workspace.withdrawal_events (
    id TEXT PRIMARY KEY, withdrawal_id TEXT NOT NULL REFERENCES withdrawals(id),
    action TEXT NOT NULL CHECK(action IN ('withdraw', 'restore')),
    reason TEXT NOT NULL, recorded_at TEXT NOT NULL, project TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS workspace.withdrawal_event_no_update
    BEFORE UPDATE ON withdrawal_events
    BEGIN SELECT RAISE(ABORT, 'Withdrawal audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS workspace.withdrawal_event_no_delete
    BEFORE DELETE ON withdrawal_events
    BEGIN SELECT RAISE(ABORT, 'Withdrawal audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS workspace.withdrawal_identity_immutable
    BEFORE UPDATE ON withdrawals
    WHEN NEW.id != OLD.id OR NEW.identity != OLD.identity OR NEW.reason != OLD.reason
         OR NEW.created_at != OLD.created_at OR NEW.project != OLD.project
         OR OLD.status != 'active' OR NEW.status != 'restored'
         OR NEW.restored_at IS NULL OR NEW.restore_reason IS NULL
    BEGIN SELECT RAISE(ABORT, 'Invalid withdrawal state transition'); END;
CREATE TRIGGER IF NOT EXISTS workspace.withdrawal_no_delete
    BEFORE DELETE ON withdrawals
    BEGIN SELECT RAISE(ABORT, 'Withdrawal records are retained'); END;
"""


class Ledger:
    """Short-lived SQLite connections, with reentrant transactions per thread.

    Objects live under ``project/.noema/objects``. Physical state is shared through
    ``workspace/.noema/physical.sqlite3`` when a workspace is supplied. Open
    reservations survive an interrupted owner until explicitly released.
    """

    def __init__(self, project_root, workspace=None):
        self.root = Path(project_root).resolve() / ".noema"
        self.project = self.root.parent
        self.objects = self.root / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "ledger.sqlite3"
        self.workspace_root = Path(workspace).expanduser().resolve() if workspace is not None else self.project
        shared = self.workspace_root / ".noema" if workspace is not None else self.root
        shared.mkdir(parents=True, exist_ok=True)
        self.workspace_database = shared / "workspace.sqlite3"
        self._physical = shared / "physical.sqlite3"
        self._local = local()
        db = self._connect()
        try:
            db.executescript(_SCHEMA)
        finally:
            db.close()
        self.register_workspace_project()
        with self.atomic() as db:
            for run in db.execute("SELECT * FROM runs WHERE status = 'running'").fetchall():
                if _owner(run["owner_pid"]) != run["owner_start"]:
                    db.execute(
                        "UPDATE runs SET status = 'interrupted', detail = ?, updated_at = ? "
                        "WHERE id = ?",
                        (
                            _json(
                                {
                                    "reason": "owner_interrupted",
                                    "previous": json.loads(run["detail"])
                                    if run["detail"]
                                    else None,
                                }
                            ),
                            _now(),
                            run["id"],
                        ),
                    )

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=30, isolation_level=None)
        try:
            db.row_factory = _rows
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = FULL")
            db.execute("ATTACH DATABASE ? AS physical", (str(self._physical),))
            db.execute("PRAGMA physical.synchronous = FULL")
            db.execute("ATTACH DATABASE ? AS workspace", (str(self.workspace_database),))
            db.execute("PRAGMA workspace.synchronous = FULL")
            return db
        except BaseException:
            db.close()
            raise

    @contextmanager
    def connection(self):
        """Yield a connection with dictionary rows and commit on a clean exit."""
        if db := getattr(self._local, "db", None):
            yield db
            return
        db = self._connect()
        self._local.db = db
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            self._local.db = None
            db.close()

    @contextmanager
    def atomic(self):
        """Commit events and checkpoints together, including nested operations."""
        nested = getattr(self._local, "db", None) is not None
        with self.connection() as db:
            savepoint = "save_" + uuid4().hex
            if nested:
                db.execute(f"SAVEPOINT {savepoint}")
            try:
                yield db
            except BaseException:
                if nested:
                    db.execute(f"ROLLBACK TO {savepoint}")
                    db.execute(f"RELEASE {savepoint}")
                raise
            else:
                if nested:
                    db.execute(f"RELEASE {savepoint}")

    def put(self, data: bytes, media_type="application/octet-stream"):
        if not isinstance(data, bytes):
            raise TypeError("Object data must be bytes")
        _text(media_type, "Media type")
        ref = digest(data)
        target = self.objects / ref.removeprefix("sha256:")
        if target.exists():
            self.get(ref)
        else:
            temporary = self.objects / ("." + uuid4().hex)
            try:
                with temporary.open("xb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
                descriptor = os.open(self.objects, os.O_RDONLY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
            finally:
                temporary.unlink(missing_ok=True)
        with self.atomic() as db:
            db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?, ?)", (ref, media_type, len(data)))
        return ref

    def get(self, ref):
        if not isinstance(ref, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", ref):
            raise ValueError("An object reference must be sha256 followed by its hex digest")
        value = (self.objects / ref.removeprefix("sha256:")).read_bytes()
        if digest(value) != ref:
            raise ValueError(f"Object checksum mismatch for {ref}")
        return value

    def request(self, key, payload):
        _text(key, "Request key")
        with self.connection() as db:
            row = db.execute("SELECT * FROM requests WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        if row["payload_digest"] != digest(payload):
            raise ValueError(f"Request key {key} has a different payload")
        return json.loads(row["result"])

    def request_run(self, key, payload, run_id=None):
        """Read or immutably bind a request to its run before execution starts."""
        _text(key, "Request key")
        payload_digest = digest(payload)
        if run_id is not None:
            _text(run_id, "Run ID")
        with self.atomic() as db:
            row = db.execute("SELECT * FROM request_runs WHERE key = ?", (key,)).fetchone()
            if row:
                if row["payload_digest"] != payload_digest:
                    raise ValueError(f"Request key {key} has a different payload")
                if run_id is not None and row["run_id"] != run_id:
                    raise ValueError(f"Run binding for request {key} is immutable")
                self._run(db, row["run_id"])
                return row["run_id"]
            if run_id is None:
                return None
            self._run(db, run_id)
            db.execute("INSERT INTO request_runs VALUES (?, ?, ?)", (key, payload_digest, run_id))
            return run_id

    def receipt(self, key, payload, result):
        _text(key, "Request key")
        if not isinstance(result, dict):
            raise TypeError("A receipt result must be a dictionary")
        encoded = _json(result)
        with self.atomic() as db:
            row = db.execute("SELECT * FROM requests WHERE key = ?", (key,)).fetchone()
            if row:
                if row["payload_digest"] != digest(payload):
                    raise ValueError(f"Request key {key} has a different payload")
                if row["result"] != encoded:
                    raise ValueError(f"Receipt {key} is immutable")
            else:
                db.execute(
                    "INSERT INTO requests VALUES (?, ?, ?, ?)",
                    (key, digest(payload), _json(payload), encoded),
                )
        return json.loads(encoded)

    def start(self, component, inputs, base=None, simulation=False):
        if isinstance(component, Program):
            root, fingerprint = component.root, component.fingerprint
            description = {"id": root.id, "revision": root.revision, "program": fingerprint}
        elif isinstance(component, Component):
            root, fingerprint = component, None
            description = {"id": root.id, "revision": root.revision}
        elif isinstance(component, dict):
            description = component
            fingerprint = component.get("program")
            if not isinstance(fingerprint, str):
                fingerprint = digest(fingerprint) if fingerprint is not None else None
        else:
            raise TypeError("A run requires a component description, Component or Program")
        _text(description.get("id"), "Component ID")
        _text(description.get("revision"), "Component revision")
        if not isinstance(inputs, dict) or not isinstance(simulation, bool):
            raise TypeError("A run requires dictionary inputs and a boolean simulation flag")
        run_id = "urn:noema:run:" + uuid4().hex
        now = _now()
        with self.atomic() as db:
            if base is not None:
                self._run(db, base)
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    _json(description),
                    description["revision"],
                    fingerprint,
                    _json(inputs),
                    base,
                    int(simulation),
                    "running",
                    None,
                    os.getpid(),
                    _owner(os.getpid()),
                    now,
                    now,
                ),
            )
            return self._run(db, run_id)

    @staticmethod
    def _run(db, run_id):
        row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"Unknown run {run_id}")
        row["component"] = json.loads(row["component"])
        row["inputs"] = json.loads(row["inputs"])
        row["detail"] = json.loads(row["detail"]) if row["detail"] is not None else None
        row["simulation"] = bool(row["simulation"])
        return row

    def run(self, run_id):
        with self.connection() as db:
            return self._run(db, run_id)

    def update_run(self, run_id, status, detail=None):
        _text(status, "Run status")
        with self.atomic() as db:
            self._run(db, run_id)
            db.execute(
                "UPDATE runs SET status = ?, detail = ?, updated_at = ?, "
                "owner_pid = ?, owner_start = ? WHERE id = ?",
                (status, _json(detail), _now(), os.getpid(), _owner(os.getpid()), run_id),
            )
            return self._run(db, run_id)

    def event(self, run_id, kind, detail):
        _text(kind, "Event kind")
        with self.atomic() as db:
            self._run(db, run_id)
            row = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 AS next FROM events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            record = {
                "id": "urn:noema:event:" + uuid4().hex,
                "run_id": run_id,
                "sequence": row["next"],
                "kind": kind,
                "detail": detail,
                "recorded_at": _now(),
            }
            db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    run_id,
                    record["sequence"],
                    kind,
                    _json(detail),
                    record["recorded_at"],
                ),
            )
            return json.loads(_json(record))

    def events(self, run_id):
        with self.connection() as db:
            self._run(db, run_id)
            rows = db.execute(
                "SELECT * FROM events WHERE run_id = ? ORDER BY sequence", (run_id,)
            ).fetchall()
        return [{**row, "detail": json.loads(row["detail"])} for row in rows]

    def method_choices(self, bindings, origins):
        """Load each selected answer by its original event, independent of revision depth."""
        choices = {}
        if not origins:
            return choices
        with self.connection() as db:
            for edge, origin in origins.items():
                row = db.execute(
                    "SELECT detail FROM events WHERE id=? AND run_id=? AND kind='method_selected'",
                    (origin["event"], origin["run"]),
                ).fetchone()
                if not row:
                    raise ValueError("Missing method selection event")
                detail = json.loads(row["detail"])
                question = db.execute(
                    "SELECT answer FROM questions WHERE run_id=? AND key=?",
                    (origin["run"], detail["path"]),
                ).fetchone()
                if (detail["edge"] != edge or detail["component"] != bindings.get(edge)
                        or not question or question["answer"] != _json(detail["answer"])):
                    raise ValueError("Method selection differs from its recorded answer or binding")
                choices[edge] = detail["answer"]
        return choices

    def save_frame(self, run_id, path, frame):
        _text(path, "Frame path")
        with self.atomic() as db:
            db.execute(
                "INSERT INTO frames VALUES (?, ?, ?) ON CONFLICT(run_id, path) "
                "DO UPDATE SET frame = excluded.frame",
                (run_id, path, _json(frame)),
            )

    def frames(self, run_id):
        with self.connection() as db:
            self._run(db, run_id)
            return {
                row["path"]: json.loads(row["frame"])
                for row in db.execute(
                    "SELECT path, frame FROM frames WHERE run_id = ? ORDER BY path", (run_id,)
                )
            }

    def cache_get(self, key):
        with self.connection() as db:
            row = db.execute("SELECT record FROM cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row["record"]) if row is not None else None

    def cache_put(self, key, record):
        _text(key, "Cache key")
        if not isinstance(record, dict):
            raise TypeError("A cache record must be a dictionary")
        encoded = _json(record)
        with self.atomic() as db:
            db.execute(
                "INSERT INTO cache VALUES (?, ?) ON CONFLICT(key) "
                "DO UPDATE SET record = excluded.record",
                (key, encoded),
            )

    def record_artifact(self, run_id, role, name, ref):
        _text(role, "Artifact role")
        _text(name, "Artifact name")
        self.get(ref)
        with self.atomic() as db:
            row = db.execute(
                "SELECT ref FROM artifacts WHERE run_id = ? AND role = ? AND name = ?",
                (run_id, role, name),
            ).fetchone()
            if row and row["ref"] != ref:
                raise ValueError(f"Artifact {name} is immutable")
            db.execute(
                "INSERT OR IGNORE INTO artifacts VALUES (?, ?, ?, ?)", (run_id, role, name, ref)
            )

    def artifacts(self, run_id):
        with self.connection() as db:
            self._run(db, run_id)
            return db.execute(
                "SELECT role, name, ref FROM artifacts WHERE run_id = ? ORDER BY role, name",
                (run_id,),
            ).fetchall()

    @staticmethod
    def _question(row):
        return {
            **row,
            "detail": json.loads(row["detail"]),
            "answer": json.loads(row["answer"]) if row["answer"] is not None else None,
            "status": "answered" if row["answer"] is not None else "pending",
        }

    def question(self, run_id, key, detail):
        _text(key, "Question key")
        encoded = _json(detail)
        question_id = "urn:noema:question:" + digest([run_id, key]).removeprefix("sha256:")
        with self.atomic() as db:
            row = db.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
            if row and row["detail"] != encoded:
                raise ValueError(f"Question {key} is immutable")
            db.execute(
                "INSERT OR IGNORE INTO questions VALUES (?, ?, ?, ?, NULL)",
                (question_id, run_id, key, encoded),
            )
            return self._question(
                db.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
            )

    def questions(self, run_id, pending_only=True):
        with self.connection() as db:
            self._run(db, run_id)
            suffix = " AND answer IS NULL" if pending_only else ""
            return [
                self._question(row)
                for row in db.execute(
                    "SELECT * FROM questions WHERE run_id = ?" + suffix + " ORDER BY rowid",
                    (run_id,),
                )
            ]

    def answer(self, question_id, answer):
        encoded = _json(answer)
        with self.atomic() as db:
            row = db.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown question {question_id}")
            if row["answer"] is not None and row["answer"] != encoded:
                raise ValueError(f"Answer to {question_id} is immutable")
            db.execute("UPDATE questions SET answer = ? WHERE id = ?", (encoded, question_id))
            row["answer"] = encoded
            return self._question(row)

    def finding(self, run_id, value):
        if not isinstance(value, dict):
            raise TypeError("A finding must be a dictionary")
        finding_id = "urn:noema:finding:" + digest([run_id, value]).removeprefix("sha256:")
        with self.atomic() as db:
            db.execute(
                "INSERT OR IGNORE INTO findings VALUES (?, ?, ?)",
                (finding_id, run_id, _json(value)),
            )
        return json.loads(_json(value))

    def findings(self, run_id):
        with self.connection() as db:
            self._run(db, run_id)
            return [
                json.loads(row["value"])
                for row in db.execute(
                    "SELECT value FROM findings WHERE run_id = ? ORDER BY rowid", (run_id,)
                )
            ]

    def register_workspace_project(self):
        """Register this explicitly opened project for workspace-local queries."""
        project, database = str(self.project), str(self.database)
        with self.atomic() as db:
            row = db.execute(
                "SELECT database FROM workspace.projects WHERE project = ?", (project,)
            ).fetchone()
            if row is not None and row["database"] != database:
                raise ValueError(f"Workspace project {project} has a different ledger path")
            db.execute(
                "INSERT OR IGNORE INTO workspace.projects VALUES (?, ?, ?)",
                (project, database, _now()),
            )

    @contextmanager
    def _workspace_read(self):
        nested = getattr(self._local, "db", None)
        if nested is not None:
            yield nested, "workspace."
            return
        db = sqlite3.connect(self.workspace_database.as_uri() + "?mode=ro", uri=True)
        db.row_factory = _rows
        try:
            db.execute("BEGIN")
            yield db, ""
        finally:
            db.close()

    def workspace_projects(self):
        """Return only project paths explicitly registered through this workspace."""
        with self._workspace_read() as (db, schema):
            records = db.execute(
                f"SELECT project, database, registered_at FROM {schema}projects ORDER BY project"
            ).fetchall()
        result = []
        for record in records:
            project = Path(record["project"]).resolve()
            expected = project / ".noema" / "ledger.sqlite3"
            database = Path(record["database"]).resolve()
            if database != expected:
                raise ValueError(f"Invalid registered ledger path for {project}")
            config_path = project / ".noema" / "project.json"
            if config_path.is_file():
                config = json.loads(config_path.read_bytes())
                if not isinstance(config, dict) or config.get("format") != "noema.project/1":
                    raise ValueError(f"Invalid project configuration for {project}")
                workspace = config.get("workspace")
                if not isinstance(workspace, str) or not workspace:
                    raise ValueError(f"Missing configured workspace for {project}")
                if Path(workspace).expanduser().resolve() != self.workspace_root:
                    continue
            result.append({**record, "project": str(project), "database": str(database),
                           "available": database.is_file()})
        return result

    def workspace_runs(self, projects=None):
        """Yield raw run records from explicitly registered projects using read-only DBs."""
        connected = self.workspace_projects()
        if projects is not None:
            if isinstance(projects, (str, bytes)) or not isinstance(projects, (list, tuple, set)):
                raise TypeError("projects must be a collection of connected project paths")
            selected = {str(Path(item).expanduser().resolve()) for item in projects}
            known = {record["project"] for record in connected}
            unknown = selected - known
            if unknown:
                raise ValueError(f"Projects are not connected to this workspace: {sorted(unknown)}")
            connected = [record for record in connected if record["project"] in selected]
        for project in connected:
            path = Path(project["database"])
            if not project["available"]:
                continue
            db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            db.row_factory = _rows
            try:
                db.execute("BEGIN")
                runs = db.execute("SELECT * FROM runs ORDER BY created_at, id").fetchall()
                for raw_run in runs:
                    run = dict(raw_run)
                    run["component"] = json.loads(run["component"])
                    run["inputs"] = json.loads(run["inputs"])
                    run["detail"] = json.loads(run["detail"]) if run["detail"] is not None else None
                    run["simulation"] = bool(run["simulation"])
                    run_id = run["id"]
                    events = [
                        {**item, "detail": json.loads(item["detail"])}
                        for item in db.execute(
                            "SELECT * FROM events WHERE run_id = ? ORDER BY sequence", (run_id,)
                        )
                    ]
                    frames = {
                        item["path"]: json.loads(item["frame"])
                        for item in db.execute(
                            "SELECT path, frame FROM frames WHERE run_id = ? ORDER BY path", (run_id,)
                        )
                    }
                    findings = [
                        json.loads(item["value"])
                        for item in db.execute(
                            "SELECT value FROM findings WHERE run_id = ? ORDER BY rowid", (run_id,)
                        )
                    ]
                    questions = [
                        {**item, "detail": json.loads(item["detail"]),
                         "answer": json.loads(item["answer"]) if item["answer"] is not None else None}
                        for item in db.execute(
                            "SELECT id, key, detail, answer FROM questions WHERE run_id = ? ORDER BY rowid",
                            (run_id,),
                        )
                    ]
                    artifacts = db.execute(
                        "SELECT role, name, ref FROM artifacts WHERE run_id = ? ORDER BY role, name",
                        (run_id,),
                    ).fetchall()
                    yield {"project": project["project"], "run": run, "events": events,
                           "frames": frames, "findings": findings, "questions": questions,
                           "artifacts": artifacts}
            finally:
                db.close()

    def workspace_delivery_records(self, projects=None):
        """Yield delivery receipts from connected project ledgers without writes."""
        connected = self.workspace_projects()
        if projects is not None:
            if isinstance(projects, (str, bytes)) or not isinstance(projects, (list, tuple, set)):
                raise TypeError("projects must be a collection of connected project paths")
            selected = {str(Path(item).expanduser().resolve()) for item in projects}
            known = {record["project"] for record in connected}
            unknown = selected - known
            if unknown:
                raise ValueError(f"Projects are not connected to this workspace: {sorted(unknown)}")
            connected = [record for record in connected if record["project"] in selected]
        for project in connected:
            if not project["available"]:
                continue
            path = Path(project["database"])
            db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            db.row_factory = _rows
            try:
                db.execute("BEGIN")
                exists = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'delivery_records'"
                ).fetchone()
                if exists is None:
                    continue
                rows = db.execute(
                    "SELECT result, recorded_at FROM delivery_records "
                    "ORDER BY recorded_at, operation_key"
                )
                for row in rows:
                    yield {
                        "project": project["project"],
                        "delivery": {**json.loads(row["result"]),
                                     "recorded_at": row["recorded_at"]},
                    }
            finally:
                db.close()

    @staticmethod
    def _workspace_withdrawal(row):
        return dict(row) if row is not None else None

    def withdraw_source(self, identity, reason):
        """Record a workspace-wide source withdrawal, idempotently by identity/reason."""
        _workspace_text(identity, "Withdrawal identity")
        _workspace_text(reason, "Withdrawal reason")
        with self.atomic() as db:
            row = db.execute(
                "SELECT * FROM workspace.withdrawals WHERE identity = ? AND status = 'active'",
                (identity,),
            ).fetchone()
            if row is not None:
                if row["reason"] != reason:
                    raise ValueError("An active withdrawal cannot change its reason")
                return self._workspace_withdrawal(row)
            identity_id = "urn:noema:withdrawal:" + uuid4().hex
            now = _now()
            db.execute(
                "INSERT INTO workspace.withdrawals "
                "(id, identity, reason, status, created_at, project) VALUES (?, ?, ?, 'active', ?, ?)",
                (identity_id, identity, reason, now, str(self.project)),
            )
            db.execute(
                "INSERT INTO workspace.withdrawal_events VALUES (?, ?, 'withdraw', ?, ?, ?)",
                ("urn:noema:withdrawal-event:" + uuid4().hex, identity_id, reason, now,
                 str(self.project)),
            )
            return self._workspace_withdrawal(
                db.execute("SELECT * FROM workspace.withdrawals WHERE id = ?", (identity_id,)).fetchone()
            )

    def restore_source(self, withdrawal_id, reason):
        """Restore one withdrawal without deleting its workspace audit history."""
        _workspace_text(withdrawal_id, "Withdrawal ID")
        _workspace_text(reason, "Restoration reason")
        with self.atomic() as db:
            row = db.execute(
                "SELECT * FROM workspace.withdrawals WHERE id = ?", (withdrawal_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown withdrawal {withdrawal_id}")
            if row["status"] == "restored":
                if row["restore_reason"] != reason:
                    raise ValueError("A restoration cannot change its reason")
                return self._workspace_withdrawal(row)
            now = _now()
            db.execute(
                "UPDATE workspace.withdrawals SET status = 'restored', restored_at = ?, "
                "restore_reason = ? WHERE id = ?",
                (now, reason, withdrawal_id),
            )
            db.execute(
                "INSERT INTO workspace.withdrawal_events VALUES (?, ?, 'restore', ?, ?, ?)",
                ("urn:noema:withdrawal-event:" + uuid4().hex, withdrawal_id, reason, now,
                 str(self.project)),
            )
            return self._workspace_withdrawal(
                db.execute("SELECT * FROM workspace.withdrawals WHERE id = ?", (withdrawal_id,)).fetchone()
            )

    def workspace_withdrawals(self, active_only=False):
        """Read withdrawal state and its ordered audit events without writing a run."""
        if not isinstance(active_only, bool):
            raise TypeError("active_only must be boolean")
        where = " WHERE status = 'active'" if active_only else ""
        with self._workspace_read() as (db, schema):
            rows = db.execute(
                f"SELECT * FROM {schema}withdrawals" + where + " ORDER BY rowid"
            ).fetchall()
            records = []
            for row in rows:
                record = self._workspace_withdrawal(row)
                record["events"] = db.execute(
                    "SELECT id, action, reason, recorded_at, project "
                    f"FROM {schema}withdrawal_events WHERE withdrawal_id = ? ORDER BY rowid",
                    (row["id"],),
                ).fetchall()
                records.append(record)
        return records

    def resource_state(self, object_id, *, simulation=False):
        """Read the current physical state without establishing or reserving it."""
        _text(object_id, "Object")
        if not isinstance(simulation, bool):
            raise TypeError("Simulation must be boolean")
        with self.connection() as db:
            row = db.execute(
                "SELECT simulation, object_id, state, consumed FROM physical.objects "
                "WHERE simulation = ? AND object_id = ?",
                (int(simulation), object_id),
            ).fetchone()
        if row is not None:
            row.update(simulation=bool(row["simulation"]), consumed=bool(row["consumed"]))
        return row

    def reserve(self, run_id, event, object_id, state, mode):
        for value, label in ((event, "Event"), (object_id, "Object"), (state, "State")):
            _text(value, label)
        if mode not in {"exclusive", "consumable", "read"}:
            raise ValueError(f"Unknown physical resource mode {mode}")
        with self.atomic() as db:
            simulation = int(self._run(db, run_id)["simulation"])
            key = (simulation, run_id, event, object_id)
            row = db.execute(
                "SELECT * FROM physical.reservations WHERE simulation = ? "
                "AND run_id = ? AND event = ? AND object_id = ?",
                key,
            ).fetchone()
            if row:
                if (row["state"], row["mode"]) != (state, mode):
                    raise ValueError("A physical reservation cannot change on retry")
                return row
            current = db.execute(
                "SELECT * FROM physical.objects WHERE simulation = ? AND object_id = ?",
                (simulation, object_id),
            ).fetchone()
            if current and (current["consumed"] or current["state"] != state):
                raise ValueError(f"Unavailable physical state {object_id} at {state}")
            active = db.execute(
                "SELECT mode FROM physical.reservations WHERE simulation = ? "
                "AND object_id = ? AND released = 0",
                (simulation, object_id),
            ).fetchall()
            if active and (mode != "read" or any(item["mode"] != "read" for item in active)):
                raise ValueError(f"Physical object {object_id} is reserved")
            db.execute(
                "INSERT OR IGNORE INTO physical.objects VALUES (?, ?, ?, 0)",
                (simulation, object_id, state),
            )
            db.execute(
                "INSERT OR IGNORE INTO physical.states VALUES (?, ?, ?)",
                (simulation, object_id, state),
            )
            db.execute(
                "INSERT INTO physical.reservations "
                "(simulation, run_id, event, object_id, project, state, mode) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (*key, str(self.root), state, mode),
            )
            return db.execute(
                "SELECT * FROM physical.reservations WHERE simulation = ? "
                "AND run_id = ? AND event = ? AND object_id = ?",
                key,
            ).fetchone()

    def release(self, run_id, event, object_id, successor_state=None, consumed=False):
        if not isinstance(consumed, bool):
            raise TypeError("Consumed must be boolean")
        if successor_state is not None:
            _text(successor_state, "Successor state")
        if consumed and successor_state is not None:
            raise ValueError("A consumed object cannot have a successor state")
        with self.atomic() as db:
            simulation = int(self._run(db, run_id)["simulation"])
            key = (simulation, run_id, event, object_id)
            row = db.execute(
                "SELECT * FROM physical.reservations WHERE simulation = ? "
                "AND run_id = ? AND event = ? AND object_id = ?",
                key,
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown reservation for {object_id}")
            terminal = consumed or (row["mode"] == "consumable" and successor_state is None)
            if row["released"]:
                if (row["successor_state"], bool(row["consumed"])) != (successor_state, terminal):
                    raise ValueError("A physical release cannot change on retry")
                return row
            if row["mode"] == "read" and (terminal or successor_state not in {None, row["state"]}):
                raise ValueError("A read reservation cannot change physical state")
            if row["mode"] == "consumable" and successor_state == row["state"]:
                raise ValueError("A consumable state must end")
            next_state = successor_state if successor_state is not None else row["state"]
            if next_state != row["state"]:
                known = db.execute(
                    "SELECT 1 FROM physical.states WHERE simulation = ? "
                    "AND object_id = ? AND state = ?",
                    (simulation, object_id, next_state),
                ).fetchone()
                if known:
                    raise ValueError("An ended physical state cannot be reissued")
                db.execute(
                    "INSERT INTO physical.states VALUES (?, ?, ?)",
                    (simulation, object_id, next_state),
                )
            db.execute(
                "UPDATE physical.objects SET state = ?, consumed = ? "
                "WHERE simulation = ? AND object_id = ?",
                (next_state, int(terminal), simulation, object_id),
            )
            db.execute(
                "UPDATE physical.reservations SET released = 1, successor_state = ?, "
                "consumed = ? WHERE simulation = ? AND run_id = ? AND event = ? "
                "AND object_id = ?",
                (successor_state, int(terminal), *key),
            )
            return db.execute(
                "SELECT * FROM physical.reservations WHERE simulation = ? "
                "AND run_id = ? AND event = ? AND object_id = ?",
                key,
            ).fetchone()
