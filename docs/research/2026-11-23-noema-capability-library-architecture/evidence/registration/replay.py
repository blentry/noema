"""SQLite and immutable-file publishing acceptance experiment for one board fixture."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


FIXTURE = Path(__file__).resolve().parents[2] / "examples/entry/board-artifact.valid.json"


def encode(value):
    # The fixture uses ASCII keys, strings and integers only.
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return "sha256:" + sha256(data).hexdigest()


def install_blob(directory, data):
    key = digest(data)
    temporary = directory / "pending"
    with temporary.open("wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, directory / key.removeprefix("sha256:"))
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return key


SETUP = """
CREATE TABLE entry(id TEXT, version TEXT, digest TEXT UNIQUE, PRIMARY KEY(id,version));
CREATE TABLE publication(snapshot TEXT PRIMARY KEY, entry_digest TEXT, blob TEXT, owner TEXT);
CREATE TABLE requests(key TEXT PRIMARY KEY, body TEXT, snapshot TEXT);
CREATE TABLE grants(project TEXT, owner TEXT, PRIMARY KEY(project,owner));
CREATE TABLE gap_link(snapshot TEXT PRIMARY KEY, gap TEXT);
CREATE TABLE judgment(snapshot TEXT, project TEXT, gap TEXT, volts INTEGER, verdict TEXT);
CREATE TABLE closed(snapshot TEXT, project TEXT, gap TEXT, PRIMARY KEY(snapshot,project,gap));
"""
EMPTY = digest(encode([]))


def publish(db, objects, entry, raw, key, interrupt=None):
    owner, gap = "demo", "driver_layout"
    request = digest(encode([entry, owner, gap]))
    entry_digest = digest(b"noema.entry.v1" + encode(entry))
    blob = install_blob(objects, raw)
    assert blob == entry["payload"]["blob_ref"]
    if interrupt == "after_blob":
        raise InterruptedError(interrupt)
    with db:
        saved = db.execute("SELECT body,snapshot FROM requests WHERE key=?", (key,)).fetchone()
        if saved:
            if saved[0] != request:
                raise ValueError("key_conflict")
            return saved[1]
        version = entry["id"], entry["version"]
        existing = db.execute("SELECT digest FROM entry WHERE id=? AND version=?", version).fetchone()
        if existing and existing[0] != entry_digest:
            raise ValueError("version_conflict")
        snapshot = digest(encode([EMPTY, owner, "personal", entry_digest]))
        db.execute("INSERT OR IGNORE INTO entry VALUES(?,?,?)", (*version, entry_digest))
        db.execute("INSERT OR IGNORE INTO publication VALUES(?,?,?,?)", (snapshot, entry_digest, blob, owner))
        db.execute("INSERT OR IGNORE INTO gap_link VALUES(?,?)", (snapshot, gap))
        if interrupt == "before_commit":
            raise InterruptedError(interrupt)
        db.execute("INSERT INTO requests VALUES(?,?,?)", (key, request, snapshot))
        return snapshot


def find(db, project, snapshot, blob=None):
    # Discovery and retrieval of a known hash share the same visibility constraint.
    return db.execute("""
        SELECT p.blob FROM publication p JOIN grants g ON g.owner=p.owner
        WHERE g.project=? AND p.snapshot=? AND (p.blob=? OR ? IS NULL)
    """, (project, snapshot, blob, blob)).fetchall()


def check_use(db, objects, project, snapshot, requested_voltage):
    rows = find(db, project, snapshot)
    if not rows:
        raise ValueError("reference_unavailable")
    raw = (objects / rows[0][0].removeprefix("sha256:")).read_bytes()
    passed = json.loads(raw)["supported_voltage_V"] == requested_voltage
    with db:
        db.execute("INSERT INTO judgment VALUES(?,?,?,?,?)",
                   (snapshot, project, "driver_layout", requested_voltage, "pass" if passed else "fail"))
        if passed:
            db.execute("INSERT INTO closed VALUES(?,?,?)", (snapshot, project, "driver_layout"))
    return passed


def expect_error(exception, reason, operation, *args):
    try:
        operation(*args)
    except exception as err:
        assert str(err) == reason, err
    else:
        raise AssertionError(f"Missing {reason}")


def run(root):
    db_path = root / "registration.db"
    objects = root / "blobs"
    objects.mkdir()
    # Bind a real blob reference to inspectable synthetic test bytes.
    raw = encode({"source_revision": "B", "supported_voltage_V": 12})
    blob = digest(raw)
    entry = json.loads(FIXTURE.read_text())
    entry["payload"].update(blob_ref=blob, media_type="application/json")
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript(SETUP)
        with db:
            db.executemany("INSERT INTO grants VALUES(?,?)",
                           [(project, "demo") for project in ("cartpole", "line12", "line24")])
        for interrupt in ("after_blob", "before_commit"):
            expect_error(InterruptedError, interrupt, publish,
                         db, objects, entry, raw, "request-a", interrupt)
            assert (objects / blob.removeprefix("sha256:")).read_bytes() == raw
            with closing(sqlite3.connect(db_path)) as reader:
                for table in ("entry", "publication", "gap_link", "requests"):
                    assert reader.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        snapshot = publish(db, objects, entry, raw, "request-a")
        assert publish(db, objects, entry, raw, "request-a") == snapshot
        changed = deepcopy(entry)
        changed["title"] += " revised"
        expect_error(ValueError, "key_conflict", publish, db, objects, changed, raw, "request-a")
        expect_error(ValueError, "version_conflict", publish, db, objects, changed, raw, "request-b")
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT count(*) FROM requests").fetchone() == (1,)
        assert not find(db, "line12", EMPTY)
        assert find(db, "line12", snapshot) == [(blob,)]
        assert find(db, "visitor", snapshot) == find(db, "visitor", snapshot, blob) == []
        expect_error(ValueError, "reference_unavailable", check_use,
                     db, objects, "visitor", snapshot, 12)
        assert db.execute("SELECT count(*) FROM closed").fetchone() == (0,)
        assert not check_use(db, objects, "line24", snapshot, 24)
        assert check_use(db, objects, "line12", snapshot, 12)
        assert db.execute("SELECT project,volts,verdict FROM judgment ORDER BY project").fetchall() == [
            ("line12", 12, "pass"), ("line24", 24, "fail")]
        assert db.execute("SELECT * FROM closed").fetchall() == [(snapshot, "line12", "driver_layout")]
    print(json.dumps({"sqlite": sqlite3.sqlite_version, "snapshot": snapshot,
                      "source": FIXTURE.name, "result": "pass"}, indent=2))


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        run(Path(directory))
