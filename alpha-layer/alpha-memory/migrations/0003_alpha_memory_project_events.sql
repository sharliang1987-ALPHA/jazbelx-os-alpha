-- ALPHA MEMORY schema v3: project lifecycle audit events.
-- Kept separate from identity v2 to preserve already-applied v2 databases.
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS project_identity_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL CHECK (event_type IN ('project_created')),
    principal_id TEXT NOT NULL REFERENCES principals(principal_id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE RESTRICT,
    occurred_at TEXT NOT NULL,
    details_redacted TEXT NOT NULL DEFAULT '' CHECK (length(details_redacted) <= 500)
);

CREATE INDEX IF NOT EXISTS idx_project_identity_events_project_time
    ON project_identity_events(project_id, occurred_at);

CREATE TRIGGER IF NOT EXISTS project_identity_events_no_update
BEFORE UPDATE ON project_identity_events BEGIN
    SELECT RAISE(ABORT, 'project identity events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS project_identity_events_no_delete
BEFORE DELETE ON project_identity_events BEGIN
    SELECT RAISE(ABORT, 'project identity events are append-only');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (3, 'alpha_memory_project_lifecycle_audit');

COMMIT;
