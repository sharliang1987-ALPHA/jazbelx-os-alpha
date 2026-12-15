"""Owner-scoped persistent journal for supervised repair transactions.

This module records repair intent and state transitions. It never reads,
writes, replaces, deletes, or restores workspace files.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any


STATES = {
    "prepared",
    "backup_verified",
    "replacement_pending",
    "replaced",
    "recovery_required",
    "recovered",
    "failed",
}
TRANSITIONS = {
    "prepared": {"backup_verified", "failed"},
    "backup_verified": {"replacement_pending", "recovery_required", "failed"},
    "replacement_pending": {"replaced", "recovery_required", "failed"},
    "recovery_required": {"recovered", "failed"},
    "replaced": set(),
    "recovered": set(),
    "failed": set(),
}
MAX_DETAIL_BYTES = 4096


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _valid_workspace_path(value: str) -> bool:
    """Accept only unambiguous, non-root POSIX workspace-relative paths."""
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        return False
    if value.startswith("/"):
        return False
    # Reject empty, dot, and parent components instead of silently normalizing.
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    parsed = PurePosixPath(value)
    return not parsed.is_absolute() and bool(parsed.parts)


def _valid_digest(value: str) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value.lower())
    )


class RepairStore:
    """SQLite journal with owner isolation and compare-and-transition semantics."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS repair_transactions (
                    transaction_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    backup_path TEXT NOT NULL,
                    original_sha256 TEXT NOT NULL,
                    replacement_sha256 TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN (
                        'prepared','backup_verified','replacement_pending',
                        'replaced','recovery_required','recovered','failed'
                    )),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_repairs_owner_updated
                    ON repair_transactions(owner_id, updated_at);
                CREATE TABLE IF NOT EXISTS repair_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    transaction_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    from_state TEXT,
                    to_state TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(transaction_id)
                        REFERENCES repair_transactions(transaction_id)
                );
                CREATE INDEX IF NOT EXISTS idx_repair_events_owner_tx
                    ON repair_events(owner_id, transaction_id, event_id);
                CREATE TRIGGER IF NOT EXISTS repair_events_no_update
                BEFORE UPDATE ON repair_events
                BEGIN
                    SELECT RAISE(ABORT, 'repair event history is immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS repair_events_no_delete
                BEFORE DELETE ON repair_events
                BEGIN
                    SELECT RAISE(ABORT, 'repair event history is immutable');
                END;
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA journal_mode=WAL")
            yield db
        finally:
            db.close()

    @staticmethod
    def _detail(detail: dict[str, Any] | None) -> str:
        if detail is None:
            detail = {}
        if not isinstance(detail, dict):
            raise TypeError("Repair event detail must be a JSON object.")
        try:
            encoded = json.dumps(detail, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Repair event detail must contain finite JSON values.") from exc
        if len(encoded.encode("utf-8")) > MAX_DETAIL_BYTES:
            raise ValueError("Repair event detail exceeds 4 KiB.")
        return encoded

    def create(
        self,
        owner_id: str,
        source_path: str,
        backup_path: str,
        original_sha256: str,
        replacement_sha256: str,
        *,
        detail: dict[str, Any] | None = None,
    ) -> dict:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("An authenticated owner is required.")
        if not _valid_workspace_path(source_path):
            raise ValueError("Source path must be a safe relative workspace path.")
        if not _valid_workspace_path(backup_path):
            raise ValueError("Backup path must be a safe relative workspace path.")
        if source_path == backup_path:
            raise ValueError("Source and backup paths must differ.")
        if not _valid_digest(original_sha256) or not _valid_digest(replacement_sha256):
            raise ValueError("Both original and replacement SHA-256 digests are required.")
        encoded = self._detail(detail)
        transaction_id = str(uuid.uuid4())
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO repair_transactions VALUES(?,?,?,?,?,?,?,?,?)""",
                (transaction_id, owner_id, source_path, backup_path,
                 original_sha256.lower(), replacement_sha256.lower(),
                 "prepared", now, now),
            )
            db.execute(
                """INSERT INTO repair_events
                   (transaction_id,owner_id,from_state,to_state,detail_json,created_at)
                   VALUES(?,?,NULL,'prepared',?,?)""",
                (transaction_id, owner_id, encoded, now),
            )
            db.execute("COMMIT")
        return self.get(owner_id, transaction_id)

    def transition(
        self,
        owner_id: str,
        transaction_id: str,
        expected_state: str,
        new_state: str,
        *,
        detail: dict[str, Any] | None = None,
    ) -> dict:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("An authenticated owner is required.")
        if expected_state not in STATES or new_state not in STATES:
            raise ValueError("Unknown repair transaction state.")
        if new_state not in TRANSITIONS[expected_state]:
            raise ValueError(f"Transition from {expected_state} to {new_state} is prohibited.")
        encoded = self._detail(detail)
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state FROM repair_transactions WHERE transaction_id=? AND owner_id=?",
                (transaction_id, owner_id),
            ).fetchone()
            if row is None:
                db.execute("ROLLBACK")
                raise KeyError("Repair transaction not found.")
            if row["state"] != expected_state:
                db.execute("ROLLBACK")
                raise ValueError("Repair transaction state changed; refresh before continuing.")
            changed = db.execute(
                """UPDATE repair_transactions SET state=?,updated_at=?
                   WHERE transaction_id=? AND owner_id=? AND state=?""",
                (new_state, now, transaction_id, owner_id, expected_state),
            ).rowcount
            if changed != 1:
                db.execute("ROLLBACK")
                raise ValueError("Repair transaction state changed concurrently.")
            db.execute(
                """INSERT INTO repair_events
                   (transaction_id,owner_id,from_state,to_state,detail_json,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (transaction_id, owner_id, expected_state, new_state, encoded, now),
            )
            db.execute("COMMIT")
        return self.get(owner_id, transaction_id)

    def get(self, owner_id: str, transaction_id: str) -> dict:
        with self._connect() as db:
            row = db.execute(
                """SELECT transaction_id,source_path,backup_path,original_sha256,
                          replacement_sha256,state,created_at,updated_at
                   FROM repair_transactions WHERE transaction_id=? AND owner_id=?""",
                (transaction_id, owner_id),
            ).fetchone()
        if row is None:
            raise KeyError("Repair transaction not found.")
        return dict(row)

    def list_for_owner(self, owner_id: str, limit: int = 50) -> list[dict]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")
        with self._connect() as db:
            rows = db.execute(
                """SELECT transaction_id,source_path,backup_path,original_sha256,
                          replacement_sha256,state,created_at,updated_at
                   FROM repair_transactions WHERE owner_id=?
                   ORDER BY updated_at DESC, transaction_id LIMIT ?""",
                (owner_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def recovery_diagnostics_for_owner(self, owner_id: str, limit: int = 50) -> list[dict]:
        """Inspect nonterminal journal entries without touching workspace files.

        Results describe persisted journal state only. They do not establish
        that a source or backup file currently exists or matches its digest.
        """
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("An authenticated owner is required.")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")

        pending_states = ("prepared", "backup_verified", "replacement_pending", "recovery_required")
        placeholders = ",".join("?" for _ in pending_states)
        assessments = {
            "prepared": (
                "prepared_not_advanced",
                "Transaction was recorded, but the journal does not record a verified backup.",
            ),
            "backup_verified": (
                "backup_verified_before_replacement",
                "The journal records a verified backup; replacement is not recorded as pending.",
            ),
            "replacement_pending": (
                "replacement_may_be_interrupted",
                "The journal records replacement as pending; inspect current files before any decision.",
            ),
            "recovery_required": (
                "recovery_required",
                "The journal explicitly requires supervised recovery review.",
            ),
        }
        results = []
        with self._connect() as db:
            db.execute("BEGIN")
            rows = db.execute(
                f"""SELECT transaction_id,source_path,backup_path,original_sha256,
                           replacement_sha256,state,created_at,updated_at
                    FROM repair_transactions
                    WHERE owner_id=? AND state IN ({placeholders})
                    ORDER BY updated_at DESC, transaction_id
                    LIMIT ?""",
                (owner_id, *pending_states, limit),
            ).fetchall()
            for row in rows:
                transaction = dict(row)
                events = db.execute(
                    """SELECT from_state,to_state FROM repair_events
                       WHERE transaction_id=? AND owner_id=? ORDER BY event_id""",
                    (transaction["transaction_id"], owner_id),
                ).fetchall()
                chain_valid = bool(events)
                previous = None
                for index, event in enumerate(events):
                    from_state = event["from_state"]
                    to_state = event["to_state"]
                    if index == 0:
                        valid_event = from_state is None and to_state == "prepared"
                    else:
                        valid_event = (
                            from_state == previous
                            and to_state in STATES
                            and to_state in TRANSITIONS.get(from_state, set())
                        )
                    if not valid_event:
                        chain_valid = False
                        break
                    previous = to_state
                if previous != transaction["state"]:
                    chain_valid = False

                if chain_valid:
                    classification, explanation = assessments[transaction["state"]]
                else:
                    classification = "journal_inconsistent"
                    explanation = (
                        "Persisted transaction state and event history do not form a valid chain; "
                        "do not proceed without an independent review."
                    )
                results.append({
                    **transaction,
                    "event_count": len(events),
                    "journal_consistent": chain_valid,
                    "classification": classification,
                    "explanation": explanation,
                    "filesystem_verified": False,
                    "required_next_step": "independent_read_only_file_inspection_before_any_recovery",
                })
            db.execute("COMMIT")
        return results

    def events(self, owner_id: str, transaction_id: str) -> list[dict]:
        # Verify ownership before returning any event history.
        self.get(owner_id, transaction_id)
        with self._connect() as db:
            rows = db.execute(
                """SELECT event_id,from_state,to_state,detail_json,created_at
                   FROM repair_events WHERE transaction_id=? AND owner_id=?
                   ORDER BY event_id""",
                (transaction_id, owner_id),
            ).fetchall()
        return [
            {**dict(row), "detail": json.loads(row["detail_json"])}
            for row in rows
        ]
