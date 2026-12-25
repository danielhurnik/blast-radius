"""SQLite schema. Append a script to ``MIGRATIONS`` to change it; never edit one that has shipped."""

from __future__ import annotations

_INITIAL = """
CREATE TABLE snapshots (
    id          TEXT PRIMARY KEY,
    root_path   TEXT NOT NULL,
    summary     TEXT NOT NULL,
    indexed_at  TEXT NOT NULL
) STRICT;

CREATE TABLE ingest_runs (
    id          TEXT PRIMARY KEY,
    snapshot    TEXT NOT NULL,
    record      TEXT NOT NULL,
    started_at  TEXT NOT NULL
) STRICT;
CREATE INDEX ingest_runs_by_snapshot ON ingest_runs (snapshot, started_at);

CREATE TABLE runs (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    snapshot      TEXT NOT NULL,
    title         TEXT NOT NULL,
    ticket        TEXT NOT NULL,
    channels      TEXT NOT NULL,
    inject_fault  INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL,
    cancel_asked  INTEGER NOT NULL DEFAULT 0,
    auto_resumes  INTEGER NOT NULL DEFAULT 0,
    revision      INTEGER NOT NULL DEFAULT 1,
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    pending       TEXT,
    decision      TEXT,
    brief         TEXT,
    error         TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
) STRICT;
CREATE INDEX runs_by_time ON runs (created_at);

CREATE TABLE run_events (
    run_id  TEXT NOT NULL REFERENCES runs (id) ON DELETE CASCADE,
    seq     INTEGER NOT NULL,
    type    TEXT NOT NULL,
    event   TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
) STRICT, WITHOUT ROWID;

-- Append-only: each row's hash covers the previous one, and the triggers refuse ordinary edits. Someone with write
-- access to the file can still drop the triggers, which is why the hash chain exists.
CREATE TABLE audit (
    seq     INTEGER PRIMARY KEY,
    run_id  TEXT NOT NULL,
    entry   TEXT NOT NULL,
    hash    TEXT NOT NULL UNIQUE
) STRICT;
CREATE INDEX audit_by_run ON audit (run_id);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;

-- Vectors are little-endian float32. The key covers the model digest, the task prefix and the text.
CREATE TABLE embeddings (
    key     TEXT PRIMARY KEY,
    vector  BLOB NOT NULL
) STRICT, WITHOUT ROWID;
"""

MIGRATIONS: tuple[str, ...] = (_INITIAL,)
