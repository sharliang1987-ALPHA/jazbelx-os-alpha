-- ALPHA MEMORY schema v4: append-only ownership transfer history.
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS ownership_transfers (
    transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE RESTRICT,
    previous_owner_id TEXT NOT NULL REFERENCES principals(principal_id) ON DELETE RESTRICT,
    new_owner_id TEXT NOT NULL REFERENCES principals(principal_id) ON DELETE RESTRICT,
    transferred_at TEXT NOT NULL,
    CHECK (previous_owner_id <> new_owner_id)
);

CREATE INDEX IF NOT EXISTS idx_ownership_transfers_project_time
    ON ownership_transfers(project_id, transferred_at);

CREATE TRIGGER IF NOT EXISTS ownership_transfers_no_update
BEFORE UPDATE ON ownership_transfers BEGIN
    SELECT RAISE(ABORT, 'ownership transfer history is append-only');
END;
CREATE TRIGGER IF NOT EXISTS ownership_transfers_no_delete
BEFORE DELETE ON ownership_transfers BEGIN
    SELECT RAISE(ABORT, 'ownership transfer history is append-only');
END;

INSERT OR IGNORE INTO schema_migrations(version, name)
VALUES (4, 'alpha_memory_ownership_transfer_history');

COMMIT;
