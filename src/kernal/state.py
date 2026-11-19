"""The local, versioned research-state boundary."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import uuid
import fcntl
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from pathlib import PurePosixPath
from typing import Any, Iterator, Sequence, TYPE_CHECKING
from urllib.parse import quote

from .migrations import MIGRATIONS

if TYPE_CHECKING:
    from .methods import ReassessmentInput, ResearchMethod
    from .orchestration import FirstApplicableStrategy


class ResearchError(ValueError):
    """A request cannot be represented in the current research state."""


@dataclass(frozen=True)
class Ref:
    id: str
    revision: int

    def json(self) -> dict[str, str | int]:
        return {"id": self.id, "revision": self.revision}


def _record(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ResearchError(f"{name} must be an object")
    return value


def _items(value: Any, name: str) -> list[Any]:
    if not isinstance(value, list):
        raise ResearchError(f"{name} must be an array")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResearchError(f"{name} must be nonempty text")
    return value


def _ref(value: Any, name: str) -> Ref:
    item = _record(value, name)
    if not isinstance(item.get("id"), str) or not item["id"]:
        raise ResearchError(f"{name}.id must be nonempty text")
    revision = item.get("revision")
    if type(revision) is not int or revision < 1:
        raise ResearchError(f"{name}.revision must be a positive integer")
    return Ref(item["id"], revision)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _new_ref() -> Ref:
    return Ref(str(uuid.uuid4()), 1)


DECLARATION_KINDS = {
    "problem", "knowledge", "assumption", "evidence",
    "semantic_relation", "process_link", "judgment", "method_attempt",
}
RELATION_KINDS = {"semantic_relation", "process_link"}
SHAREABLE_KINDS = {
    "knowledge", "assumption", "evidence", "material",
    "semantic_relation", "process_link", "judgment", "problem",
}


class ResearchCore:
    """Owns all changes to a local study and its immutable objects."""

    def __init__(
        self, root: str | Path, *, method: ResearchMethod | None = None,
        methods: Sequence[ResearchMethod] = (),
        strategy: FirstApplicableStrategy | None = None,
        readonly: bool = False,
        knowledge_dir: str | Path | None = None,
    ):
        from .orchestration import FirstApplicableStrategy

        self.method = method
        self.methods = tuple(methods)
        self.strategy = strategy or FirstApplicableStrategy()
        self.root = Path(root).resolve()
        self._lock_file = None
        self.readonly = readonly
        self.knowledge_dir = Path(knowledge_dir or Path.cwd() / ".kernal/knowledge").resolve()
        db_path = self.root / "research.sqlite3"
        if readonly:
            if not db_path.is_file():
                raise ResearchError("research workspace does not exist")
            self._check_existing_workspace(db_path)
            self.material_root = self.root / "materials"
            self.staging_root = self.root / ".staging"
            self.db = sqlite3.connect(f"file:{quote(db_path.as_posix(), safe='/')}?mode=ro", uri=True, isolation_level=None)
            self.db.row_factory = sqlite3.Row
            return
        self.root.mkdir(parents=True, exist_ok=True)
        db_path = self.root / "research.sqlite3"
        if db_path.exists():
            self._check_existing_workspace(db_path)
        self._lock_file = (self.root / ".writer.lock").open("a+b")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self._lock_file.close()
            raise ResearchError("research workspace already has an active writer") from exc
        self.material_root = self.root / "materials"
        self.staging_root = self.root / ".staging"
        self.material_root.mkdir(exist_ok=True)
        self.staging_root.mkdir(exist_ok=True)
        self.db = sqlite3.connect(db_path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        try:
            self._migrate()
            self._cleanup_orphans()
        except BaseException:
            self.db.close()
            self._lock_file.close()
            raise

    @staticmethod
    def _check_existing_workspace(db_path: Path) -> None:
        uri = f"file:{quote(db_path.as_posix(), safe='/')}?mode=ro"
        db = sqlite3.connect(uri, uri=True)
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version in {1, 2}:
                raise ResearchError(
                    f"legacy SQLite schema version {version} is read-only; choose a new workspace"
                )
            tables = db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if version == 3:
                try:
                    format_row = db.execute("SELECT value FROM workspace_metadata WHERE key = 'format'").fetchone()
                except sqlite3.Error as exc:
                    raise ResearchError("unrecognized v3 research workspace") from exc
                if format_row != ("mmt-research-v1",):
                    raise ResearchError("unrecognized v3 research workspace")
        finally:
            db.close()
        if version == 0 and tables:
            raise ResearchError("unrecognized SQLite workspace; choose a new workspace")
        if version > max(MIGRATIONS):
            raise ResearchError(f"database schema version {version} is newer than this program")

    def close(self) -> None:
        self.db.close()
        if self._lock_file is not None:
            self._lock_file.close()

    def __enter__(self) -> ResearchCore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        if self.readonly:
            raise ResearchError("workspace was opened for inspection only")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _migrate(self) -> None:
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > max(MIGRATIONS):
            raise ResearchError(f"database schema version {version} is newer than this program")
        for target in sorted(MIGRATIONS):
            if target <= version:
                continue
            if target != version + 1:
                raise ResearchError(f"missing schema migration after version {version}")
            with self._transaction():
                for statement in MIGRATIONS[target]:
                    self.db.execute(statement)
                self.db.execute(f"PRAGMA user_version = {target}")
            version = target

    def _cleanup_orphans(self) -> None:
        with self._transaction():
            known = {
                row[0] for row in self.db.execute(
                    "SELECT relative_path FROM material_files"
                )
            }
            for path in self.material_root.glob("*/*/content"):
                if path.relative_to(self.root).as_posix() not in known:
                    path.unlink()
            for path in self.staging_root.iterdir():
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()

    def _kind(self, ref: Ref) -> str:
        row = self.db.execute(
            """SELECT o.kind FROM objects o JOIN object_versions v ON v.id = o.id
               WHERE v.id = ? AND v.revision = ?""",
            (ref.id, ref.revision),
        ).fetchone()
        if row is None:
            raise ResearchError(f"unknown reference {ref.id}@{ref.revision}")
        return row[0]

    def _require_kind(self, ref: Ref, kinds: set[str], name: str) -> None:
        kind = self._kind(ref)
        if kind not in kinds:
            raise ResearchError(f"{name} must refer to {', '.join(sorted(kinds))}; got {kind}")

    def _put_version(
        self, ref: Ref, kind: str, content: Any, origin: str = "caller"
    ) -> None:
        if ref.revision == 1:
            self.db.execute("INSERT INTO objects(id, kind) VALUES (?, ?)", (ref.id, kind))
        else:
            self._require_kind(Ref(ref.id, ref.revision - 1), {kind}, "revision")
            latest = self.db.execute(
                "SELECT MAX(revision) FROM object_versions WHERE id = ?", (ref.id,)
            ).fetchone()[0]
            if latest != ref.revision - 1:
                raise ResearchError("revision must follow the latest object version")
        self.db.execute(
            """INSERT INTO object_versions(id, revision, content_json, origin)
               VALUES (?, ?, ?, ?)""",
            (ref.id, ref.revision, _json(content), origin),
        )

    def _members(self, state: Ref) -> dict[str, tuple[Ref, str]]:
        return {
            row[0]: (Ref(row[0], row[1]), row[2])
            for row in self.db.execute(
                """SELECT object_id, object_revision, role FROM state_members
                   WHERE state_id = ? AND state_revision = ? ORDER BY rowid""",
                (state.id, state.revision),
            )
        }

    def _study(self, value: Any) -> tuple[Ref, Ref, dict[str, tuple[Ref, str]]]:
        study = _ref(value, "study_ref")
        self._require_kind(study, {"study"}, "study_ref")
        row = self.db.execute(
            "SELECT state_id, current_revision FROM studies WHERE study_id = ?",
            (study.id,),
        ).fetchone()
        if row is None:
            raise ResearchError("study has no current state")
        state = Ref(row[0], row[1])
        return study, state, self._members(state)

    def _resolve(self, value: Any, aliases: dict[str, Ref], name: str) -> Ref:
        item = _record(value, name)
        if "local_id" in item:
            local_id = _text(item["local_id"], f"{name}.local_id")
            if local_id not in aliases:
                raise ResearchError(f"unknown local reference {local_id}")
            return aliases[local_id]
        return _ref(item, name)

    def _resolve_existing_or_batch(
        self, value: Any, aliases: dict[str, Ref], name: str
    ) -> Ref:
        ref = self._resolve(value, aliases, name)
        self._kind(ref)
        return ref

    def _local_id(self, item: dict[str, Any], aliases: dict[str, Ref], name: str) -> str:
        local_id = _text(item.get("local_id"), f"{name}.local_id")
        if local_id.startswith("$") or local_id in aliases:
            raise ResearchError(f"duplicate or reserved local_id {local_id}")
        return local_id

    def _material(
        self, item: dict[str, Any], ref: Ref, base_dir: Path,
        created_paths: list[Path],
    ) -> None:
        source = Path(_text(item.get("path"), "material.path"))
        source = (base_dir / source).resolve() if not source.is_absolute() else source
        if not source.is_file():
            raise ResearchError(f"material file not found: {source}")
        file_format = _text(item.get("format"), "material.format")
        staging = self.staging_root / str(uuid.uuid4())
        staging.mkdir()
        staged_file = staging / "content"
        with source.open("rb") as reader, staged_file.open("wb") as writer:
            shutil.copyfileobj(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        if "expected_sha256" in item:
            import hashlib
            if hashlib.sha256(staged_file.read_bytes()).hexdigest() != item["expected_sha256"]:
                shutil.rmtree(staging)
                raise ResearchError("material changed while freezing its declared content")
        relative_path = Path("materials") / ref.id / str(ref.revision) / "content"
        final_path = self.root / relative_path
        final_path.parent.mkdir(parents=True, exist_ok=True)
        if final_path.exists():
            raise ResearchError("material version already exists")
        os.replace(staged_file, final_path)
        created_paths.append(final_path)
        staging.rmdir()
        self.db.execute(
            """INSERT INTO material_files(id, revision, format, relative_path)
               VALUES (?, ?, ?, ?)""",
            (ref.id, ref.revision, file_format, relative_path.as_posix()),
        )

    def _content(self, ref: Ref) -> Any:
        row = self.db.execute(
            "SELECT content_json FROM object_versions WHERE id = ? AND revision = ?",
            (ref.id, ref.revision),
        ).fetchone()
        if row is None:
            raise ResearchError(f"unknown reference {ref.id}@{ref.revision}")
        return json.loads(row[0])

    def _material_path(self, ref: Ref) -> Path:
        self._require_kind(ref, {"material"}, "material_ref")
        row = self.db.execute(
            "SELECT relative_path FROM material_files WHERE id = ? AND revision = ?",
            (ref.id, ref.revision),
        ).fetchone()
        if row is None:
            raise ResearchError("material has no stored file")
        path = (self.root / row[0]).resolve()
        if not path.is_relative_to(self.material_root.resolve()) or not path.is_file():
            raise ResearchError("stored material path is invalid")
        return path

    def _member(self, members: dict[str, tuple[Ref, str]], kind: str) -> Ref:
        matches = [ref for ref, role in members.values() if role == kind]
        if len(matches) != 1:
            raise ResearchError(f"study must have exactly one {kind}")
        return matches[0]

    def _reference_list(
        self, values: Any, aliases: dict[str, Ref], name: str
    ) -> list[Ref]:
        resolved = [
            self._resolve_existing_or_batch(value, aliases, f"{name}[{index}]")
            for index, value in enumerate(_items(values, name))
        ]
        if len(resolved) != len(set(resolved)):
            raise ResearchError(f"{name} contains a duplicate reference")
        return resolved

    def _progress(self, state: Ref) -> dict[Ref, tuple[str, Ref | None]]:
        return {
            Ref(row[0], row[1]): (row[2], Ref(row[3], row[4]) if row[3] else None)
            for row in self.db.execute(
                """SELECT problem_id, problem_revision, status,
                          contribution_id, contribution_revision
                   FROM problem_progress WHERE state_id = ? AND state_revision = ?""",
                (state.id, state.revision),
            )
        }

    def _continuation(self, state: Ref, problem: Ref) -> Ref | None:
        """Return this state view's single method-owned route for an exact problem."""
        if self._members(state).get(problem.id) != (problem, "problem"):
            return None
        rows = self.db.execute(
            """SELECT DISTINCT r.id, r.revision FROM state_members m
               JOIN relations r ON r.id = m.object_id AND r.revision = m.object_revision
               JOIN object_versions v ON v.id = r.id AND v.revision = r.revision
               JOIN relation_participants p
                 ON p.relation_id = r.id AND p.relation_revision = r.revision
               WHERE m.state_id = ? AND m.state_revision = ? AND m.role = 'process_link'
                 AND r.family = 'process_link' AND r.relation_type = 'method_continuation'
                 AND v.origin LIKE 'method:%' AND p.role = 'problem'
                 AND p.object_id = ? AND p.object_revision = ?""",
            (state.id, state.revision, problem.id, problem.revision),
        ).fetchall()
        if len(rows) > 1:
            raise ResearchError("a problem cannot have more than one continuation")
        return Ref(rows[0][0], rows[0][1]) if rows else None

    def _binding_conditions(self, binding: dict[str, Any]) -> set[Ref]:
        conditions = {_ref(value, "assumption_ref")
                      for value in binding.get("assumption_refs", [])}
        for value in binding["refs"].values():
            ref = _ref(value, "method_input reference")
            if self._kind(ref) in RELATION_KINDS:
                conditions.update(
                    Ref(row[0], row[1]) for row in self.db.execute(
                        """SELECT condition_id, condition_revision FROM relation_conditions
                           WHERE relation_id = ? AND relation_revision = ?""",
                        (ref.id, ref.revision),
                    )
                )
        return conditions

    def _check_continuation(
        self, continuation: Ref, problem: Ref, previous_state: Ref,
        members: dict[str, tuple[Ref, str]], required_conditions: tuple[Ref, ...],
    ) -> None:
        if members.get(problem.id) != (problem, "problem"):
            raise ResearchError("a continuation must preserve the current problem revision")
        if self._continuation(previous_state, problem) is not None:
            raise ResearchError("a problem cannot receive a second continuation")
        details = self.inspect({"ref": continuation.json()})
        participants = details["content"]["participants"]
        if (len(participants) != 2
                or [item["ref"] for item in participants if item["role"] == "problem"]
                != [problem.json()]):
            raise ResearchError("continuation must identify its exact problem once")
        decompositions = [item["ref"] for item in participants
                          if item["role"] == "decomposition"]
        if len(decompositions) != 1:
            raise ResearchError("continuation needs exactly one decomposition")
        decomposition = _ref(decompositions[0], "decomposition")
        self._require_kind(decomposition, {"process_link"}, "decomposition")
        if members.get(decomposition.id) != (decomposition, "process_link"):
            raise ResearchError("continuation decomposition must belong to the current study")
        decomposition_details = self.inspect({"ref": decomposition.json()})["content"]
        if (decomposition_details["relation_type"] != "problem_decomposition"
                or [item["ref"] for item in decomposition_details["participants"]
                    if item["role"] == "parent"] != [problem.json()]):
            raise ResearchError("decomposition must identify the exact unchanged parent")
        children = {_ref(item["ref"], "child problem")
                    for item in decomposition_details["participants"]
                    if item["role"] != "parent"}
        if not children or problem in children:
            raise ResearchError("decomposition needs distinct child problems")
        for child in children:
            if members.get(child.id) != (child, "problem"):
                raise ResearchError("decomposition children must belong to the current study")

        original = _record(self._content(problem), "root problem")
        goal = _ref(original["goal_ref"], "root goal_ref") if "goal_ref" in original else None
        if goal is None:
            root = _ref(original.get("root_problem_ref"), "route root")
            if members.get(root.id) != (root, "problem") or "goal_ref" not in self._content(root):
                raise ResearchError("route must identify its current root problem")
        if "method_input" in original:
            original_binding = original["method_input"]
        elif "formal_input" in original:
            formal = original["formal_input"]
            original_binding = {
                "refs": {name: formal[name + "_ref"]
                         for name in ("spec", "primitives", "interpretation")},
                "assumption_refs": formal.get("assumption_refs", []),
            }
        else:
            raise ResearchError("continuation requires an explicit original problem binding")
        binding = details["content"]["payload"]["method_input"]
        self._check_method_binding(binding, problem, goal)
        for name in ("spec", "interpretation"):
            if binding["refs"][name] != original_binding["refs"][name]:
                raise ResearchError(f"continuation cannot change the root {name}")
        if ({_ref(value, "assumption_ref") for value in binding["assumption_refs"]}
                != {_ref(value, "assumption_ref")
                    for value in original_binding.get("assumption_refs", [])}):
            raise ResearchError("continuation cannot change the root assumptions")
        needed = self._binding_conditions(original_binding) | set(required_conditions)
        retained = {_ref(value, "continuation condition") for value in details["conditions"]}
        if not needed <= retained:
            raise ResearchError("continuation cannot discard the root conditions")
        if binding["refs"].get("decomposition") != decomposition.json():
            raise ResearchError("continuation input must identify its declared decomposition")
        bound_children = set()
        for value in (*binding["refs"].values(), *binding["assumption_refs"]):
            ref = _ref(value, "continuation input")
            kind = self._kind(ref)
            if ref.id in members and members[ref.id] != (ref, kind):
                raise ResearchError("continuation input conflicts with current object revision")
            members[ref.id] = (ref, kind)
            if kind == "problem":
                bound_children.add(ref)
        if bound_children != children:
            raise ResearchError("continuation inputs must match the decomposition children")

    def _check_formal_binding(self, binding: dict[str, Any], goal: Ref) -> None:
        spec = _ref(binding["spec_ref"], "formal_input.spec_ref")
        primitives = _ref(binding["primitives_ref"], "formal_input.primitives_ref")
        interpretation = _ref(binding["interpretation_ref"], "formal_input.interpretation_ref")
        self._require_kind(spec, {"knowledge"}, "spec_ref")
        self._require_kind(primitives, {"knowledge"}, "primitives_ref")
        self._require_kind(interpretation, {"semantic_relation"}, "interpretation_ref")
        for value in binding["assumption_refs"]:
            self._require_kind(_ref(value, "assumption_ref"), {"assumption"},
                               "assumption_ref")
        self._check_interpretation(interpretation, spec, goal, "goal")

    def _check_interpretation(
        self, interpretation: Ref, spec: Ref, target: Ref, target_role: str,
    ) -> None:
        row = self.db.execute(
            "SELECT relation_type FROM relations WHERE id = ? AND revision = ?",
            (interpretation.id, interpretation.revision),
        ).fetchone()
        if row is None or row[0] != "operational_definition":
            raise ResearchError("interpretation_ref must be an operational_definition")
        participants = [
            (row[0], Ref(row[1], row[2]))
            for row in self.db.execute(
                """SELECT role, object_id, object_revision FROM relation_participants
                   WHERE relation_id = ? AND relation_revision = ?""",
                (interpretation.id, interpretation.revision),
            )
        ]
        if (sum(role == target_role for role, _ in participants) != 1
                or sum(role == "spec" for role, _ in participants) != 1
                or (target_role, target) not in participants
                or ("spec", spec) not in participants):
            raise ResearchError(
                f"interpretation must connect the current {target_role} and spec"
            )

    def _check_method_binding(
        self, binding: dict[str, Any], problem: Ref, goal: Ref | None,
    ) -> None:
        references = _record(binding.get("refs"), "method_input.refs")
        spec = _ref(references.get("spec"), "method_input.refs.spec")
        interpretation = _ref(references.get("interpretation"),
                              "method_input.refs.interpretation")
        self._require_kind(spec, {"knowledge"}, "method_input.refs.spec")
        self._require_kind(interpretation, {"semantic_relation"},
                           "method_input.refs.interpretation")
        assumptions = [_ref(value, "assumption_ref")
                       for value in binding["assumption_refs"]]
        if len(set(assumptions)) != len(assumptions):
            raise ResearchError("method_input.assumption_refs contains a duplicate reference")
        for assumption in assumptions:
            self._require_kind(assumption, {"assumption"}, "assumption_ref")
        self._check_interpretation(interpretation, spec, goal or problem,
                                   "goal" if goal else "problem")

    def _normalize_method_input(
        self, value: Any, aliases: dict[str, Ref]
    ) -> dict[str, Any]:
        binding = _record(value, "method_input")
        family = _text(binding.get("family"), "method_input.family")
        references = _record(binding.get("refs"), "method_input.refs")
        if not references:
            raise ResearchError("method_input.refs must not be empty")
        return {
            "family": family,
            "refs": {name: self._resolve(ref, aliases, name).json()
                     for name, ref in references.items()},
            "assumption_refs": [self._resolve(ref, aliases, "assumption_ref").json()
                                for ref in _items(binding.get("assumption_refs", []),
                                                  "method_input.assumption_refs")],
        }

    def submit(
        self, request: dict[str, Any], *, base_dir: str | Path = "."
    ) -> dict[str, Any]:
        """Publish a complete new study view or return the unchanged view."""
        if "nonlinear_quantity" in request:
            from .nonlinear_input import prepare_submission
            request = prepare_submission(request, base_dir)
        if "supplement" in request:
            from .revision_input import supplement
            return supplement(self, request, base_dir)
        if "quantity" in request:
            from .revision_input import is_revision
            if is_revision(request["quantity"]):
                from .revision_input import prepare_submission
            else:
                from .quantity_input import prepare_submission
            request = prepare_submission(request, base_dir, self.knowledge_dir)
        elif "autonomous" in request:
            from .autonomous_input import prepare_submission
            request = prepare_submission(request, base_dir, self.knowledge_dir)
        elif "query" in request:
            from .native_input import prepare_submission
            request = prepare_submission(request, base_dir)
        return self._publish(request, base_dir=base_dir)

    def _publish(
        self, request: dict[str, Any], *, base_dir: str | Path = ".",
        origin: str = "caller", attempt_key: str | None = None,
        problem_effect: tuple[Ref, str, str] | None = None,
        continuation_name: str | None = None,
        expected_continuation: Ref | None = None,
        required_conditions: tuple[Ref, ...] = (),
        expected_reassessment: ReassessmentInput | None = None,
    ) -> dict[str, Any]:
        """Commit one complete input or method outcome to the shared state."""
        request = _record(request, "request")
        base_dir = Path(base_dir).resolve()
        initial_refs = _items(request.get("initial_refs", []), "initial_refs")
        materials = _items(request.get("initial_materials", []), "initial_materials")
        declarations = _items(request.get("declarations", []), "declarations")
        claims = _items(request.get("condition_claims", []), "condition_claims")
        if claims and (origin != "caller" or "study_ref" not in request
                       or {"goal", "context", "root_input", "formal_input"} & request.keys()
                       or any(isinstance(item, dict) and "revises" in item for item in declarations)):
            raise ResearchError("condition claims cannot create or revise a root or its scientific inputs")
        claim_results: list[Ref | str] = []
        generated_claim_names: set[str] = set()
        created_paths: list[Path] = []
        try:
            with self._transaction():
                is_new = "study_ref" not in request
                if is_new:
                    goal_content = _record(request.get("goal"), "goal")
                    context_content = _record(request.get("context"), "context")
                    study = _new_ref()
                    state = _new_ref()
                    goal = _new_ref()
                    context = _new_ref()
                    problem = _new_ref()
                    self._put_version(study, "study", {}, "core")
                    self._put_version(goal, "goal", goal_content)
                    self._put_version(context, "context", context_content)
                    members: dict[str, tuple[Ref, str]] = {
                        goal.id: (goal, "goal"),
                        context.id: (context, "context"),
                        problem.id: (problem, "problem"),
                    }
                    state = Ref(state.id, 1)
                else:
                    study, state, members = self._study(request["study_ref"])
                    goal = self._member(members, "goal")
                    context = self._member(members, "context")
                    problem = None

                if problem_effect is not None:
                    target = problem_effect[0]
                    if (is_new or members.get(target.id) != (target, "problem")
                            or self._progress(state).get(target, ("open", None))[0] != "open"):
                        raise ResearchError("method problem is no longer open in the current state")
                    if self._continuation(state, target) != expected_continuation:
                        raise ResearchError("method continuation changed before publication")
                    if expected_reassessment is not None and (
                        expected_reassessment.scope["context_ref"] != context.json()
                        or self._content(target).get("goal_ref") != goal.json()
                    ):
                        raise ResearchError("reassessment must stay in the original root's study context")
                    from .reassessment_state import assert_current_request

                    assert_current_request(self, state, target, expected_reassessment)
                if continuation_name is not None and (
                    not origin.startswith("method:") or problem_effect is None or attempt_key is None
                ):
                    raise ResearchError("only a research method can publish a continuation")

                if claims:
                    from .reassessment_state import prepare_claims

                    generated_claims, claim_results = prepare_claims(self, state, claims)
                    generated_claim_names = {item["local_id"] for item in generated_claims}
                    declarations = [*declarations, *generated_claims]

                aliases: dict[str, Ref] = {"$goal": goal, "$context": context}
                if problem is not None:
                    aliases["$initial_problem"] = problem
                changed = is_new
                reframed = not is_new and (
                    "formal_input" in request or "root_input" in request
                )
                prior_root = None
                if not is_new:
                    roots = [ref for ref, role in members.values()
                             if role == "problem" and
                             isinstance(self._content(ref), dict) and
                             "goal_ref" in self._content(ref)]
                    prior_root = roots[-1] if roots else None

                if not is_new and "context" in request:
                    content = _record(request["context"], "context")
                    if content != self._content(context):
                        context = Ref(context.id, context.revision + 1)
                        self._put_version(context, "context", content)
                        members[context.id] = (context, "context")
                        aliases["$context"] = context
                        changed = True
                        reframed = True

                if not is_new and "goal" in request:
                    content = _record(request["goal"], "goal")
                    if content != self._content(goal):
                        goal = Ref(goal.id, goal.revision + 1)
                        self._put_version(goal, "goal", content)
                        members[goal.id] = (goal, "goal")
                        aliases["$goal"] = goal
                        changed = True
                        reframed = True

                if reframed:
                    problem = _new_ref()
                    members[problem.id] = (problem, "problem")
                    aliases["$initial_problem"] = problem
                    changed = True

                for index, value in enumerate(initial_refs):
                    ref = _ref(value, f"initial_refs[{index}]")
                    kind = self._kind(ref)
                    if kind not in SHAREABLE_KINDS:
                        raise ResearchError(f"cannot import {kind} as an initial reference")
                    if kind == "process_link" and members.get(ref.id) != (ref, kind):
                        relation = self.db.execute(
                            "SELECT relation_type FROM relations WHERE id = ? AND revision = ?",
                            (ref.id, ref.revision),
                        ).fetchone()
                        if relation is not None and relation[0] == "condition_check_request":
                            raise ResearchError("condition check requests cannot be imported into another study")
                    if ref.id in members and members[ref.id] != (ref, kind):
                        raise ResearchError(
                            "initial reference conflicts with the current object revision"
                        )
                    if members.get(ref.id) != (ref, kind):
                        members[ref.id] = (ref, kind)
                        changed = True

                pending_materials: list[tuple[dict[str, Any], Ref]] = []
                for index, value in enumerate(materials):
                    item = _record(value, f"initial_materials[{index}]")
                    local_id = self._local_id(item, aliases, "material")
                    ref = _new_ref()
                    aliases[local_id] = ref
                    pending_materials.append((item, ref))
                    members[ref.id] = (ref, "material")
                    material_content = {
                        "name": Path(_text(item.get("path"), "material.path")).name
                    }
                    if "archive_id" in item or "archive_path" in item:
                        archive_id = _text(item.get("archive_id"), "material.archive_id")
                        archive_path = PurePosixPath(
                            _text(item.get("archive_path"), "material.archive_path")
                        )
                        if (archive_path.is_absolute() or ".." in archive_path.parts
                                or not archive_path.parts):
                            raise ResearchError("material.archive_path must stay inside its archive")
                        material_content.update({
                            "archive_id": archive_id,
                            "archive_path": archive_path.as_posix(),
                        })
                    self._put_version(
                        ref, "material", material_content,
                    )
                    changed = True

                pending: list[tuple[dict[str, Any], Ref, str]] = []
                revised_ids: set[str] = set()
                for index, value in enumerate(declarations):
                    item = _record(value, f"declarations[{index}]")
                    kind = _text(item.get("kind"), "declaration.kind")
                    if kind not in DECLARATION_KINDS:
                        raise ResearchError(f"unsupported declaration kind {kind}")
                    if kind == "method_attempt" and origin == "caller":
                        raise ResearchError("method_attempt is created by a research method")
                    local_id = self._local_id(item, aliases, "declaration")
                    if item.get("relation_type") == "condition_check_request" and (
                        kind != "process_link" or origin != "caller" or local_id not in generated_claim_names
                    ):
                        raise ResearchError("condition_check_request is reserved for condition_claims")
                    if item.get("relation_type") == "method_continuation" and (
                        kind != "process_link" or not origin.startswith("method:")
                        or local_id != continuation_name
                    ):
                        raise ResearchError("method_continuation is reserved for a named method outcome")
                    if "revises" in item:
                        if kind == "judgment":
                            raise ResearchError("a new scientific judgment needs a new identity")
                        prior = _ref(item["revises"], "revises")
                        self._require_kind(prior, {kind}, "revises")
                        relation = self.db.execute(
                            "SELECT relation_type FROM relations WHERE id = ? AND revision = ?",
                            (prior.id, prior.revision),
                        ).fetchone()
                        if relation is not None and relation[0] == "method_continuation":
                            raise ResearchError("a continuation cannot be revised or replaced")
                        if relation is not None and relation[0] == "condition_check_request":
                            raise ResearchError("a condition check request cannot be revised or replaced")
                        if members.get(prior.id) != (prior, kind):
                            raise ResearchError("revised object must be in the current study view")
                        if prior.id in revised_ids:
                            raise ResearchError("one object cannot be revised twice in a batch")
                        revised_ids.add(prior.id)
                        ref = Ref(prior.id, prior.revision + 1)
                    else:
                        ref = _new_ref()
                    aliases[local_id] = ref
                    members[ref.id] = (ref, kind)
                    pending.append((item, ref, kind))
                    changed = True

                for item, ref, kind in pending:
                    if kind not in RELATION_KINDS | {"judgment"} and "content" not in item:
                        raise ResearchError(f"{kind} declaration needs content")
                    content = item.get("content", {})
                    if kind == "problem" and "method_input" in item:
                        content = dict(_record(content, "problem.content"))
                        content["method_input"] = self._normalize_method_input(
                            item["method_input"], aliases
                        )
                    if item.get("relation_type") == "method_continuation":
                        content = dict(_record(content, "continuation.content"))
                        content["method_input"] = self._normalize_method_input(
                            content.get("method_input"), aliases
                        )
                    self._put_version(ref, kind, content, origin)

                if problem is not None:
                    problem_content: dict[str, Any] = {"goal_ref": goal.json()}
                    if "root_input" in request:
                        problem_content["method_input"] = self._normalize_method_input(
                            request["root_input"], aliases
                        )
                    if "formal_input" in request:
                        binding = _record(request["formal_input"], "formal_input")
                        problem_content["formal_input"] = {
                            name: self._resolve(binding.get(name), aliases, name).json()
                            for name in ("spec_ref", "primitives_ref", "interpretation_ref")
                        }
                        problem_content["formal_input"]["assumption_refs"] = [
                            self._resolve(value, aliases, "assumption_refs").json()
                            for value in _items(binding.get("assumption_refs", []),
                                                "assumption_refs")
                        ]
                    self._put_version(problem, "problem", problem_content, "core")
                    self.db.execute(
                        "INSERT INTO problem_contexts VALUES (?, ?, ?, ?)",
                        (problem.id, problem.revision, context.id, context.revision),
                    )

                for item, ref in pending_materials:
                    self._material(item, ref, base_dir, created_paths)

                for item, ref, kind in pending:
                    if kind == "problem":
                        context_value = item.get("context_ref", aliases["$context"].json())
                        problem_context = self._resolve_existing_or_batch(
                            context_value, aliases, "problem.context_ref"
                        )
                        self._require_kind(problem_context, {"context"}, "problem.context_ref")
                        self.db.execute(
                            "INSERT INTO problem_contexts VALUES (?, ?, ?, ?)",
                            (ref.id, ref.revision, problem_context.id, problem_context.revision),
                        )
                    elif kind in RELATION_KINDS:
                        self._put_relation(item, ref, kind, aliases)
                    elif kind == "judgment":
                        self._put_judgment(item, ref, aliases)

                if problem is not None and "formal_input" in request:
                    self._check_formal_binding(problem_content["formal_input"], goal)
                    binding = problem_content["formal_input"]
                    for name in ("spec_ref", "primitives_ref", "interpretation_ref"):
                        bound = _ref(binding[name], name)
                        bound_kind = self._kind(bound)
                        if bound.id in members and members[bound.id] != (bound, bound_kind):
                            raise ResearchError("formal input conflicts with the current object revision")
                        members[bound.id] = (bound, bound_kind)

                    for value in binding["assumption_refs"]:
                        bound = _ref(value, "assumption_ref")
                        if bound.id in members and members[bound.id] != (bound, "assumption"):
                            raise ResearchError("formal input conflicts with the current assumption")
                        members[bound.id] = (bound, "assumption")

                # Validate newly published bindings, without retargeting old
                # problems when their knowledge receives a later revision.
                bound_problems = [ref for _, ref, kind in pending if kind == "problem"]
                if problem is not None:
                    bound_problems.append(problem)
                for ref in bound_problems:
                    content = self._content(ref)
                    if not isinstance(content, dict) or "method_input" not in content:
                        continue
                    binding = content["method_input"]
                    self._check_method_binding(binding, ref,
                                               goal if ref == problem else None)
                    for value in (*binding["refs"].values(),
                                  *binding["assumption_refs"]):
                        bound = _ref(value, "method_input reference")
                        bound_kind = self._kind(bound)
                        if bound.id in members and members[bound.id] != (bound, bound_kind):
                            raise ResearchError("method input conflicts with current object revision")
                        members[bound.id] = (bound, bound_kind)

                if continuation_name is not None:
                    continuation = self._resolve_existing_or_batch(
                        {"local_id": continuation_name}, aliases, "method continuation"
                    )
                    self._check_continuation(continuation, problem_effect[0], state,
                                             members, required_conditions)

                if changed:
                    new_state = Ref(state.id, state.revision if is_new else state.revision + 1)
                    self._put_version(new_state, "state", {"study_ref": study.json()}, "core")
                    self.db.executemany(
                        """INSERT INTO state_members
                           (state_id, state_revision, object_id, object_revision, role)
                           VALUES (?, ?, ?, ?, ?)""",
                        (
                            (new_state.id, new_state.revision, ref.id, ref.revision, role)
                            for ref, role in members.values()
                        ),
                    )
                    previous = {} if is_new else self._progress(state)
                    for ref, role in members.values():
                        if role != "problem":
                            continue
                        self._continuation(new_state, ref)
                        status, contribution = previous.get(ref, ("open", None))
                        if prior_root == ref and reframed:
                            status = "superseded"
                        if problem_effect is not None and ref == problem_effect[0]:
                            status = problem_effect[1]
                            contribution = self._resolve_existing_or_batch(
                                {"local_id": problem_effect[2]}, aliases,
                                "problem contribution",
                            )
                        self.db.execute(
                            """INSERT INTO problem_progress VALUES (?, ?, ?, ?, ?, ?, ?)""",
                            (new_state.id, new_state.revision, ref.id, ref.revision,
                             status, contribution.id if contribution else None,
                             contribution.revision if contribution else None),
                        )
                    if attempt_key is not None:
                        attempt = self._resolve_existing_or_batch(
                            {"local_id": "method_attempt"}, aliases, "method attempt"
                        )
                        self.db.execute(
                            "INSERT INTO attempt_index VALUES (?, ?, ?)",
                            (attempt_key, attempt.id, attempt.revision),
                        )
                    if is_new:
                        self.db.execute(
                            "INSERT INTO studies VALUES (?, ?, ?)",
                            (study.id, new_state.id, new_state.revision),
                        )
                    else:
                        self.db.execute(
                            "UPDATE studies SET current_revision = ? WHERE study_id = ?",
                            (new_state.revision, study.id),
                        )
                    state = new_state

                return {
                    "study_ref": study.json(),
                    "state_ref": state.json(),
                    "problem_refs": [
                        ref.json() for ref, role in members.values() if role == "problem"
                    ],
                    "missing": [],
                    "condition_claim_refs": [
                        (aliases[item] if isinstance(item, str) else item).json()
                        for item in claim_results
                    ],
                    "local_refs": {
                        name: ref.json() for name, ref in aliases.items()
                        if not name.startswith("$")
                    },
                }
        except BaseException:
            for path in created_paths:
                path.unlink(missing_ok=True)
            self._cleanup_orphans()
            raise

    def _put_relation(
        self, item: dict[str, Any], ref: Ref, kind: str, aliases: dict[str, Ref]
    ) -> None:
        relation_type = _text(item.get("relation_type"), "relation_type")
        explanation = _text(item.get("explanation"), "relation.explanation")
        context = self._resolve_existing_or_batch(
            item.get("context_ref", aliases["$context"].json()),
            aliases, "relation.context_ref",
        )
        self._require_kind(context, {"context"}, "relation.context_ref")
        participants = _items(item.get("participants"), "participants")
        if len(participants) < 2:
            raise ResearchError("relation needs at least two participants")
        self.db.execute(
            "INSERT INTO relations VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ref.id, ref.revision, kind, relation_type,
             context.id, context.revision, explanation),
        )
        for position, value in enumerate(participants):
            participant = _record(value, f"participants[{position}]")
            role = _text(participant.get("role"), "participant.role")
            target = self._resolve_existing_or_batch(
                participant.get("ref"), aliases, "participant.ref"
            )
            self.db.execute(
                "INSERT INTO relation_participants VALUES (?, ?, ?, ?, ?, ?)",
                (ref.id, ref.revision, position, role, target.id, target.revision),
            )
        for condition in self._reference_list(
            item.get("condition_refs", []), aliases, "condition_refs"
        ):
            self._require_kind(condition, {"assumption", "knowledge"}, "condition_ref")
            self.db.execute(
                "INSERT INTO relation_conditions VALUES (?, ?, ?, ?)",
                (ref.id, ref.revision, condition.id, condition.revision),
            )
        for basis in self._reference_list(
            item.get("basis_refs", []), aliases, "basis_refs"
        ):
            self.db.execute(
                "INSERT INTO relation_basis VALUES (?, ?, ?, ?)",
                (ref.id, ref.revision, basis.id, basis.revision),
            )

    def _put_judgment(
        self, item: dict[str, Any], ref: Ref, aliases: dict[str, Ref]
    ) -> None:
        target = self._resolve_existing_or_batch(
            item.get("target_ref"), aliases, "judgment.target_ref"
        )
        context = self._resolve_existing_or_batch(
            item.get("context_ref", aliases["$context"].json()),
            aliases, "judgment.context_ref",
        )
        self._require_kind(context, {"context"}, "judgment.context_ref")
        assessment = _text(item.get("assessment"), "judgment.assessment")
        claim = _text(item.get("claim"), "judgment.claim")
        basis = self._reference_list(
            item.get("basis_refs"), aliases, "judgment.basis_refs"
        )
        if not basis:
            raise ResearchError("judgment needs at least one basis reference")
        challenge = None
        if "challenges_ref" in item:
            challenge = self._resolve_existing_or_batch(
                item["challenges_ref"], aliases, "judgment.challenges_ref"
            )
            self._require_kind(challenge, {"judgment"}, "judgment.challenges_ref")
            if challenge == ref:
                raise ResearchError("judgment cannot challenge itself")
        self.db.execute(
            """INSERT INTO judgments VALUES
               (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ref.id, ref.revision, target.id, target.revision,
             context.id, context.revision, assessment, claim,
             challenge.id if challenge else None,
             challenge.revision if challenge else None),
        )
        for cited in basis:
            self.db.execute(
                "INSERT INTO judgment_basis VALUES (?, ?, ?, ?)",
                (ref.id, ref.revision, cited.id, cited.revision),
            )

    def _open_problems(
        self, state: Ref, members: dict[str, tuple[Ref, str]]
    ) -> list[dict[str, Any]]:
        progress = self._progress(state)
        return [
            ref.json() for ref, role in members.values()
            if role == "problem" and progress.get(ref, ("open", None))[0] == "open"
        ]

    def advance(self, request: dict[str, Any]) -> dict[str, Any]:
        from .orchestration import advance

        if self.readonly:
            raise ResearchError("workspace was opened for inspection only")
        try:
            return advance(self, request)
        finally:
            self._native_condition_checks = []

    def run(self, request: dict[str, Any]) -> dict[str, Any]:
        if self.readonly:
            raise ResearchError("workspace was opened for inspection only")
        from .routes import run
        return run(self, request)

    def inspect(self, request: dict[str, Any]) -> dict[str, Any]:
        request = _record(request, "request")
        ref = _ref(request.get("ref"), "ref")
        kind = self._kind(ref)
        output: dict[str, Any] = {
            "ref": ref.json(),
            "kind": kind,
            "content": self._content(ref),
            "conditions": [],
            "evidence_refs": [],
            "relations": [],
            "open_problem_refs": [],
        }
        row = self.db.execute(
            "SELECT origin FROM object_versions WHERE id = ? AND revision = ?",
            (ref.id, ref.revision),
        ).fetchone()
        output["origin"] = row[0]
        if kind == "study":
            _, state, members = self._study(ref.json())
            output["state_ref"] = state.json()
            output["open_problem_refs"] = self._open_problems(state, members)
        elif kind == "state":
            members = self._members(ref)
            output["members"] = [
                {"ref": item.json(), "role": role}
                for item, role in members.values()
            ]
            output["open_problem_refs"] = self._open_problems(ref, members)
        elif kind == "material":
            file_row = self.db.execute(
                """SELECT format, relative_path FROM material_files
                   WHERE id = ? AND revision = ?""",
                (ref.id, ref.revision),
            ).fetchone()
            output["content"] = {
                **output["content"],
                "format": file_row[0],
                "path": str(self.root / file_row[1]),
            }
        elif kind == "problem":
            context = self.db.execute(
                """SELECT context_id, context_revision FROM problem_contexts
                   WHERE id = ? AND revision = ?""",
                (ref.id, ref.revision),
            ).fetchone()
            output["context_ref"] = Ref(context[0], context[1]).json()
        elif kind in RELATION_KINDS:
            row = self.db.execute(
                """SELECT relation_type, context_id, context_revision, explanation
                   FROM relations WHERE id = ? AND revision = ?""",
                (ref.id, ref.revision),
            ).fetchone()
            output["content"] = {
                "relation_type": row[0],
                "context_ref": Ref(row[1], row[2]).json(),
                "explanation": row[3],
                "payload": output["content"],
                "participants": [
                    {"role": entry[0], "ref": Ref(entry[1], entry[2]).json()}
                    for entry in self.db.execute(
                        """SELECT role, object_id, object_revision
                           FROM relation_participants
                           WHERE relation_id = ? AND relation_revision = ?
                           ORDER BY position""",
                        (ref.id, ref.revision),
                    )
                ],
            }
            output["conditions"] = [
                Ref(entry[0], entry[1]).json()
                for entry in self.db.execute(
                    """SELECT condition_id, condition_revision FROM relation_conditions
                       WHERE relation_id = ? AND relation_revision = ?""",
                    (ref.id, ref.revision),
                )
            ]
            output["evidence_refs"] = [
                Ref(entry[0], entry[1]).json()
                for entry in self.db.execute(
                    """SELECT basis_id, basis_revision FROM relation_basis
                       WHERE relation_id = ? AND relation_revision = ?""",
                    (ref.id, ref.revision),
                )
            ]
        elif kind == "judgment":
            row = self.db.execute(
                """SELECT target_id, target_revision, context_id, context_revision,
                          assessment, claim, challenges_id, challenges_revision
                   FROM judgments WHERE id = ? AND revision = ?""",
                (ref.id, ref.revision),
            ).fetchone()
            output["content"] = {
                "assessment": row[4], "claim": row[5],
                "payload": output["content"],
            }
            output["target_ref"] = Ref(row[0], row[1]).json()
            output["context_ref"] = Ref(row[2], row[3]).json()
            if row[6] is not None:
                output["challenges_ref"] = Ref(row[6], row[7]).json()
            output["evidence_refs"] = [
                Ref(entry[0], entry[1]).json()
                for entry in self.db.execute(
                    """SELECT basis_id, basis_revision FROM judgment_basis
                       WHERE judgment_id = ? AND judgment_revision = ?""",
                    (ref.id, ref.revision),
                )
            ]

        if kind not in {"study", "state"}:
            output["relations"] = [
                Ref(row[0], row[1]).json()
                for row in self.db.execute(
                    """SELECT DISTINCT relation_id, relation_revision
                       FROM relation_participants
                       WHERE object_id = ? AND object_revision = ?""",
                    (ref.id, ref.revision),
                )
            ]
            output["judgment_refs"] = [
                Ref(row[0], row[1]).json()
                for row in self.db.execute(
                    """SELECT id, revision FROM judgments
                       WHERE target_id = ? AND target_revision = ?""",
                    (ref.id, ref.revision),
                )
            ]
        else:
            from .overview import research_overview

            output["research_overview"] = research_overview(
                self, state if kind == "study" else ref, members
            )
        return output
