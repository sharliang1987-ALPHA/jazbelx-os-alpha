-- ALPHA MEMORY schema v5: enforce local-only legacy claims at the database boundary.
-- This protects the invariant even if a future caller bypasses the Rust store method.
BEGIN IMMEDIATE;

CREATE TRIGGER IF NOT EXISTS legacy_claim_requires_local_principal
BEFORE INSERT ON legacy_project_claims
WHEN NOT EXISTS (
    SELECT 1 FROM principals
    WHERE principal_id=NEW.principal_id
      AND principal_type='local_os_user'
      AND status='active'
)
BEGIN
    SELECT RAISE(ABORT, 'legacy project claims require an active local OS principal');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (5, 'alpha_memory_local_only_legacy_claims');

COMMIT;
