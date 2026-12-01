"""Store immutable trial facts separately from the mutable recovery cursor."""

import json

from .store import Problem, encode


COLLECTIONS = ("frontier", "candidates", "attempts", "cache", "assessment_cache", "effects")


def _parts(kind, values):
    if isinstance(values, dict):
        return values.items()
    if kind == "candidates":
        return ((v["route_ref"], v) for v in values)
    return ((str(i), v) for i, v in enumerate(values))


def read(store, project):
    row = store.db.execute("SELECT state FROM projects WHERE ref=?", (project,)).fetchone()
    if row is None:
        raise Problem("reference_unavailable", "Unknown project execution")
    state = json.loads(row[0])
    rows = store.db.execute(
        "SELECT kind,slot,ref FROM project_records WHERE project=? ORDER BY CAST(slot AS INTEGER)",
        (project,),
    )
    for kind in COLLECTIONS:
        state[kind] = {} if kind in {"cache", "assessment_cache", "effects"} else []
    previous = {}
    for kind, slot, ref in rows:
        value = store.get(ref)
        previous[kind, slot] = value
        if isinstance(state[kind], dict):
            state[kind][slot] = value
        else:
            state[kind].append(value)
    state["_persisted"] = previous
    return state


def save(store, state):
    """Persist a changed candidate, outcome or attempt just once per logical row."""
    project = state["project_ref"]
    header = {k: v for k, v in state.items() if k not in COLLECTIONS and k != "_persisted"}
    previous = state.get("_persisted", {})
    current = {
        (kind, slot): value for kind in COLLECTIONS for slot, value in _parts(kind, state[kind])
    }
    changed = (
        (project, kind, slot, store.put(value))
        for (kind, slot), value in current.items()
        if previous.get((kind, slot)) is not value
    )
    with store.transaction():
        store.db.execute(
            """INSERT INTO projects VALUES(?,?,?,?) ON CONFLICT(ref) DO UPDATE
               SET state=excluded.state,status=excluded.status,target=excluded.target""",
            (project, encode(header), state["status"], state["target"]),
        )
        store.db.executemany(
            """INSERT INTO project_records VALUES(?,?,?,?) ON CONFLICT(project,kind,slot)
               DO UPDATE SET ref=excluded.ref""",
            changed,
        )
        store.db.executemany(
            "DELETE FROM project_records WHERE project=? AND kind=? AND slot=?",
            ((project, kind, slot) for kind, slot in previous.keys() - current.keys()),
        )
    state["_persisted"] = current
