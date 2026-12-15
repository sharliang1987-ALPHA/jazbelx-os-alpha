-- ALPHA MEMORY schema v1. Local-first knowledge store.
-- Apply only after opening a local SQLite database with foreign_keys enabled.
PRAGMA foreign_keys = ON;

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 160),
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'paused', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approved_roots (
    root_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    canonical_path TEXT NOT NULL UNIQUE,
    root_identity TEXT NOT NULL,
    permission_state TEXT NOT NULL DEFAULT 'active'
        CHECK (permission_state IN ('active', 'revoked')),
    approved_at TEXT NOT NULL,
    revoked_at TEXT,
    CHECK (
        (permission_state = 'active' AND revoked_at IS NULL)
        OR (permission_state = 'revoked' AND revoked_at IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS knowledge_records (
    record_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    source_root_id TEXT REFERENCES approved_roots(root_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN (
        'fact', 'confirmed_decision', 'proposal', 'pending_task',
        'verified_event', 'user_preference', 'reference'
    )),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN (
        'active', 'superseded', 'completed', 'rejected', 'needs_verification'
    )),
    title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 240),
    content TEXT NOT NULL CHECK (length(content) <= 100000),
    source_type TEXT NOT NULL DEFAULT 'user',
    source_ref TEXT,
    source_commit TEXT,
    observed_at TEXT,
    recorded_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    confidence REAL CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    verification_method TEXT,
    approved_for_sync INTEGER NOT NULL DEFAULT 0 CHECK (approved_for_sync IN (0, 1)),
    supersedes_id TEXT REFERENCES knowledge_records(record_id) ON DELETE SET NULL,
    payload_hash TEXT
);

CREATE INDEX IF NOT EXISTS idx_knowledge_project_status
    ON knowledge_records(project_id, status);
CREATE INDEX IF NOT EXISTS idx_knowledge_kind_status
    ON knowledge_records(kind, status);
CREATE INDEX IF NOT EXISTS idx_knowledge_source_root
    ON knowledge_records(source_root_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_sync_approved
    ON knowledge_records(approved_for_sync) WHERE approved_for_sync = 1;

CREATE TABLE IF NOT EXISTS knowledge_versions (
    version_id TEXT PRIMARY KEY,
    record_id TEXT NOT NULL REFERENCES knowledge_records(record_id) ON DELETE CASCADE,
    previous_kind TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    previous_title TEXT NOT NULL,
    previous_content TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    change_reason TEXT
);

CREATE INDEX IF NOT EXISTS idx_knowledge_versions_record
    ON knowledge_versions(record_id, changed_at);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'permission_granted', 'permission_revoked', 'index_started',
        'index_completed', 'index_cancelled', 'record_created',
        'record_updated', 'record_deleted', 'sync_approved',
        'sync_completed', 'sync_rejected'
    )),
    actor TEXT NOT NULL CHECK (actor IN ('user', 'assistant', 'system')),
    project_id TEXT,
    root_id TEXT,
    record_id TEXT,
    occurred_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied', 'failure')),
    details_redacted TEXT NOT NULL DEFAULT ''
        CHECK (length(details_redacted) <= 2000)
);

CREATE INDEX IF NOT EXISTS idx_audit_events_time
    ON audit_events(occurred_at);
CREATE INDEX IF NOT EXISTS idx_audit_events_project
    ON audit_events(project_id, occurred_at);

CREATE TABLE IF NOT EXISTS index_jobs (
    job_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    root_id TEXT NOT NULL REFERENCES approved_roots(root_id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN (
        'queued', 'running', 'completed', 'cancelled', 'failed'
    )),
    started_at TEXT,
    completed_at TEXT,
    files_seen INTEGER NOT NULL DEFAULT 0 CHECK (files_seen >= 0),
    files_indexed INTEGER NOT NULL DEFAULT 0 CHECK (files_indexed >= 0),
    files_skipped INTEGER NOT NULL DEFAULT 0 CHECK (files_skipped >= 0),
    error_code TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    title,
    content,
    content='knowledge_records',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS knowledge_fts_insert
AFTER INSERT ON knowledge_records BEGIN
    INSERT INTO knowledge_fts(rowid, title, content)
    VALUES (new.rowid, new.title, new.content);
END;

CREATE TRIGGER IF NOT EXISTS knowledge_fts_delete
AFTER DELETE ON knowledge_records BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, content)
    VALUES ('delete', old.rowid, old.title, old.content);
END;

CREATE TRIGGER IF NOT EXISTS knowledge_fts_update
AFTER UPDATE OF title, content ON knowledge_records BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, content)
    VALUES ('delete', old.rowid, old.title, old.content);
    INSERT INTO knowledge_fts(rowid, title, content)
    VALUES (new.rowid, new.title, new.content);
END;

CREATE TRIGGER IF NOT EXISTS knowledge_versions_before_update
BEFORE UPDATE OF kind, status, title, content ON knowledge_records
WHEN old.kind != new.kind OR old.status != new.status
  OR old.title != new.title OR old.content != new.content
BEGIN
    INSERT INTO knowledge_versions(
        version_id, record_id, previous_kind, previous_status,
        previous_title, previous_content, changed_at, changed_by, change_reason
    ) VALUES (
        lower(hex(randomblob(16))), old.record_id, old.kind, old.status,
        old.title, old.content, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        'system', 'automatic pre-update snapshot'
    );
END;

-- Audit records are append-only. They contain metadata, never source content or secrets.
CREATE TRIGGER IF NOT EXISTS audit_events_no_update
BEFORE UPDATE ON audit_events BEGIN
    SELECT RAISE(ABORT, 'audit events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete
BEFORE DELETE ON audit_events BEGIN
    SELECT RAISE(ABORT, 'audit events are append-only');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (1, 'alpha_memory_local_knowledge_store');

COMMIT;


CREATE TRIGGER IF NOT EXISTS knowledge_records_require_project_insert
BEFORE INSERT ON knowledge_records
WHEN NEW.project_id IS NULL OR length(trim(NEW.project_id)) = 0
BEGIN
 SELECT RAISE(ABORT, 'project_id is required');
END;

CREATE TRIGGER IF NOT EXISTS knowledge_records_require_project_update
BEFORE UPDATE OF project_id ON knowledge_records
WHEN NEW.project_id IS NULL OR length(trim(NEW.project_id)) = 0
BEGIN
 SELECT RAISE(ABORT, 'project_id is required');
END;
