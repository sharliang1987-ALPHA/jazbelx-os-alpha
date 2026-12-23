-- ALPHA MEMORY schema v2: local principal and project membership registry.
-- Additive only. Existing projects remain unclaimed until an explicit local claim.
-- Applied by MemoryStore after migration 0001 with foreign_keys enabled.

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS principals (
    principal_id TEXT PRIMARY KEY
        CHECK (length(principal_id) BETWEEN 1 AND 128),
    principal_type TEXT NOT NULL
        CHECK (principal_type IN ('local_os_user', 'api_token_fingerprint')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled')),
    created_at TEXT NOT NULL,
    disabled_at TEXT,
    CHECK (
        (status = 'active' AND disabled_at IS NULL)
        OR (status = 'disabled' AND disabled_at IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS project_memberships (
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE CASCADE,
    principal_id TEXT NOT NULL REFERENCES principals(principal_id) ON DELETE RESTRICT,
    role TEXT NOT NULL CHECK (role IN ('owner', 'editor')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'revoked')),
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    PRIMARY KEY (project_id, principal_id),
    CHECK (
        (status = 'active' AND revoked_at IS NULL)
        OR (status = 'revoked' AND revoked_at IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS idx_project_memberships_principal_status
    ON project_memberships(principal_id, status, project_id);
CREATE INDEX IF NOT EXISTS idx_project_memberships_project_status
    ON project_memberships(project_id, status, role);

-- One immutable claim record per legacy project. A claim must be created by
-- the trusted local UI/API after explicit user confirmation, in the same
-- transaction as the initial owner membership.
CREATE TABLE IF NOT EXISTS legacy_project_claims (
    project_id TEXT PRIMARY KEY REFERENCES projects(project_id) ON DELETE CASCADE,
    principal_id TEXT NOT NULL REFERENCES principals(principal_id) ON DELETE RESTRICT,
    claim_method TEXT NOT NULL
        CHECK (claim_method = 'explicit_local_user_confirmation'),
    claimed_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_legacy_project_claims_principal
    ON legacy_project_claims(principal_id, claimed_at);

CREATE TABLE IF NOT EXISTS identity_audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL CHECK (event_type IN (
        'legacy_project_claimed', 'membership_revoked', 'principal_disabled'
    )),
    principal_id TEXT NOT NULL,
    project_id TEXT,
    occurred_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied', 'failure')),
    details_redacted TEXT NOT NULL DEFAULT '' CHECK (length(details_redacted) <= 500)
);

CREATE INDEX IF NOT EXISTS idx_identity_audit_principal_time
    ON identity_audit_events(principal_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_identity_audit_project_time
    ON identity_audit_events(project_id, occurred_at);

CREATE TRIGGER IF NOT EXISTS identity_audit_no_update
BEFORE UPDATE ON identity_audit_events BEGIN
    SELECT RAISE(ABORT, 'identity audit events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS identity_audit_no_delete
BEFORE DELETE ON identity_audit_events BEGIN
    SELECT RAISE(ABORT, 'identity audit events are append-only');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (2, 'alpha_memory_principals_memberships_and_legacy_claims');

COMMIT;
