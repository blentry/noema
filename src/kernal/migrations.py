"""Ordered SQLite schema changes."""

MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: (
        """CREATE TABLE objects (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL
        )""",
        """CREATE TABLE object_versions (
            id TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (revision > 0),
            content_json TEXT NOT NULL,
            origin TEXT NOT NULL,
            PRIMARY KEY (id, revision),
            FOREIGN KEY (id) REFERENCES objects(id)
        )""",
        """CREATE TABLE studies (
            study_id TEXT PRIMARY KEY,
            state_id TEXT NOT NULL UNIQUE,
            current_revision INTEGER NOT NULL CHECK (current_revision > 0),
            FOREIGN KEY (study_id) REFERENCES objects(id),
            FOREIGN KEY (state_id, current_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE state_members (
            state_id TEXT NOT NULL,
            state_revision INTEGER NOT NULL,
            object_id TEXT NOT NULL,
            object_revision INTEGER NOT NULL,
            role TEXT NOT NULL,
            PRIMARY KEY (state_id, state_revision, object_id),
            FOREIGN KEY (state_id, state_revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (object_id, object_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE material_files (
            id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            format TEXT NOT NULL,
            relative_path TEXT NOT NULL UNIQUE,
            PRIMARY KEY (id, revision),
            FOREIGN KEY (id, revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE problem_contexts (
            id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            context_id TEXT NOT NULL,
            context_revision INTEGER NOT NULL,
            PRIMARY KEY (id, revision),
            FOREIGN KEY (id, revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (context_id, context_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE relations (
            id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            family TEXT NOT NULL CHECK (family IN ('semantic_relation', 'process_link')),
            relation_type TEXT NOT NULL,
            context_id TEXT NOT NULL,
            context_revision INTEGER NOT NULL,
            explanation TEXT NOT NULL,
            PRIMARY KEY (id, revision),
            FOREIGN KEY (id, revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (context_id, context_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE relation_participants (
            relation_id TEXT NOT NULL,
            relation_revision INTEGER NOT NULL,
            position INTEGER NOT NULL,
            role TEXT NOT NULL,
            object_id TEXT NOT NULL,
            object_revision INTEGER NOT NULL,
            PRIMARY KEY (relation_id, relation_revision, position),
            FOREIGN KEY (relation_id, relation_revision)
                REFERENCES relations(id, revision),
            FOREIGN KEY (object_id, object_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE relation_conditions (
            relation_id TEXT NOT NULL,
            relation_revision INTEGER NOT NULL,
            condition_id TEXT NOT NULL,
            condition_revision INTEGER NOT NULL,
            PRIMARY KEY (relation_id, relation_revision, condition_id, condition_revision),
            FOREIGN KEY (relation_id, relation_revision)
                REFERENCES relations(id, revision),
            FOREIGN KEY (condition_id, condition_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE relation_basis (
            relation_id TEXT NOT NULL,
            relation_revision INTEGER NOT NULL,
            basis_id TEXT NOT NULL,
            basis_revision INTEGER NOT NULL,
            PRIMARY KEY (relation_id, relation_revision, basis_id, basis_revision),
            FOREIGN KEY (relation_id, relation_revision)
                REFERENCES relations(id, revision),
            FOREIGN KEY (basis_id, basis_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE judgments (
            id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            target_id TEXT NOT NULL,
            target_revision INTEGER NOT NULL,
            context_id TEXT NOT NULL,
            context_revision INTEGER NOT NULL,
            assessment TEXT NOT NULL,
            claim TEXT NOT NULL,
            challenges_id TEXT,
            challenges_revision INTEGER,
            PRIMARY KEY (id, revision),
            FOREIGN KEY (id, revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (target_id, target_revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (context_id, context_revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (challenges_id, challenges_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """CREATE TABLE judgment_basis (
            judgment_id TEXT NOT NULL,
            judgment_revision INTEGER NOT NULL,
            basis_id TEXT NOT NULL,
            basis_revision INTEGER NOT NULL,
            PRIMARY KEY (judgment_id, judgment_revision, basis_id, basis_revision),
            FOREIGN KEY (judgment_id, judgment_revision)
                REFERENCES judgments(id, revision),
            FOREIGN KEY (basis_id, basis_revision)
                REFERENCES object_versions(id, revision)
        )""",
        "CREATE INDEX state_members_by_object ON state_members(object_id, object_revision)",
        "CREATE INDEX relation_participants_by_object ON relation_participants(object_id, object_revision)",
        "CREATE INDEX judgments_by_target ON judgments(target_id, target_revision)",
    ),
    2: (
        """CREATE TABLE problem_progress (
            state_id TEXT NOT NULL,
            state_revision INTEGER NOT NULL,
            problem_id TEXT NOT NULL,
            problem_revision INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'answered', 'superseded')),
            contribution_id TEXT,
            contribution_revision INTEGER,
            PRIMARY KEY (state_id, state_revision, problem_id),
            FOREIGN KEY (state_id, state_revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (problem_id, problem_revision)
                REFERENCES object_versions(id, revision),
            FOREIGN KEY (contribution_id, contribution_revision)
                REFERENCES object_versions(id, revision)
        )""",
        """INSERT INTO problem_progress
            (state_id, state_revision, problem_id, problem_revision, status)
            SELECT state_id, state_revision, object_id, object_revision, 'open'
            FROM state_members WHERE role = 'problem'""",
        """CREATE TABLE attempt_index (
            input_key TEXT PRIMARY KEY,
            attempt_id TEXT NOT NULL,
            attempt_revision INTEGER NOT NULL,
            FOREIGN KEY (attempt_id, attempt_revision)
                REFERENCES object_versions(id, revision)
        )""",
    ),
    3: (
        """CREATE TABLE workspace_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""",
        "INSERT INTO workspace_metadata (key, value) VALUES ('format', 'mmt-research-v1')",
    ),
}
