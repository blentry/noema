"""Stable project identity and ordinary task notes in the user's engineering directory."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4


def shared_workspace():
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = Path.home() / ".local" / "share"
    return data / "noema" / "workspace"


def project_root(value):
    root = Path(value)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError(
            "project_root must be the absolute path of an existing engineering directory"
        )
    return root.resolve()


def project_workspace(workspace, project_id):
    return Path(workspace) / "projects" / str(UUID(project_id))


def project_id(root):
    directory = root / ".noema"
    directory.mkdir(exist_ok=True)
    marker = directory / "project.json"
    if not marker.exists():
        # Link a complete file into place. Concurrent sessions see the same winner.
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory) as draft:
            json.dump({"id": uuid4().urn}, draft)
            draft.write("\n")
            draft.flush()
            os.fsync(draft.fileno())
            try:
                os.link(draft.name, marker)
            except FileExistsError:
                pass
    identity = json.loads(marker.read_bytes())
    if not isinstance(identity, dict) or not isinstance(identity.get("id"), str):
        raise ValueError(f"Expected a project UUID in {marker}")
    identifier = UUID(identity["id"])
    if identifier.urn != identity["id"]:
        raise ValueError(f"Invalid project UUID in {marker}")
    return identifier.urn


def open_project(root):
    identifier = project_id(root)
    notes = root / ".noema" / "tasks"
    notes.mkdir(exist_ok=True)
    return {
        "project_id": identifier,
        "project_root": str(root),
        "tasks_dir": str(notes),
        "tasks": sorted(path.name for path in notes.glob("*.md") if path.is_file()),
    }
