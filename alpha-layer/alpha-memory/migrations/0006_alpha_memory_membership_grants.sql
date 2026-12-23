-- ALPHA MEMORY schema v6: record membership grants in the immutable identity audit.
-- Rebuild the constrained event table because SQLite cannot alter a CHECK list in place.
BEGIN IMMEDIATE;

DROP TRIGGER IF EXISTS identity_audit_no_update;
DROP TRIGGER IF EXISTS identity_audit_no_delete;

CREATE TABLE identity_audit_events_v6 (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'legacy_project_claimed', 'membership_granted',
        'membership_revoked', 'principal_disabled'
    )),
    principal_id TEXT NOT NULL,
    project_id TEXT,
    occurred_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied', 'failure')),
    details_redacted TEXT NOT NULL DEFAULT '' CHECK (length(details_redacted) <= 500)
);

INSERT INTO identity_audit_events_v6(
    event_id,event_type,principal_id,project_id,occurred_at,outcome,details_redacted
)
SELECT event_id,event_type,principal_id,project_id,occurred_at,outcome,details_redacted
FROM identity_audit_events ORDER BY event_id;

DROP TABLE identity_audit_events;
ALTER TABLE identity_audit_events_v6 RENAME TO identity_audit_events;

CREATE INDEX IF NOT EXISTS idx_identity_audit_principal_time
    ON identity_audit_events(principal_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_identity_audit_project_time
    ON identity_audit_events(project_id, occurred_at);

CREATE TRIGGER identity_audit_no_update
BEFORE UPDATE ON identity_audit_events BEGIN
    SELECT RAISE(ABORT, 'identity audit events are append-only');
END;
CREATE TRIGGER identity_audit_no_delete
BEFORE DELETE ON identity_audit_events BEGIN
    SELECT RAISE(ABORT, 'identity audit events are append-only');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (6, 'alpha_memory_membership_grant_audit');

COMMIT;
