"""Persistent, owner-scoped task queue for ALPHA AGENT.

This module schedules work only. It deliberately does not execute commands,
invoke tools, or bypass PermissionBroker approvals.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


_STATES = {"pending", "awaiting_approval", "running", "succeeded", "failed", "cancelled"}
_TERMINAL = {"succeeded", "failed", "cancelled"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class Task:
    task_id: str
    owner_id: str
    task_type: str
    payload: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    worker_id: str | None
    lease_until: str | None
    result: dict[str, Any] | None
    error: str | None
    created_at: str
    updated_at: str


class TaskQueue:
    """SQLite-backed queue with idempotency, leases and owner isolation."""

    def __init__(self, database: str | Path, *, max_payload_bytes: int = 65536):
        self.database = str(database)
        self.max_payload_bytes = max_payload_bytes
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    idempotency_key TEXT,
                    status TEXT NOT NULL CHECK(status IN
                        ('pending','awaiting_approval','running','succeeded','failed','cancelled')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL,
                    worker_id TEXT,
                    lease_until TEXT,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_id, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_tasks_claim
                    ON tasks(status, created_at);
                CREATE TABLE IF NOT EXISTS task_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _task(row: sqlite3.Row) -> Task:
        return Task(
            task_id=row["task_id"], owner_id=row["owner_id"],
            task_type=row["task_type"], payload=json.loads(row["payload_json"]),
            status=row["status"], attempts=row["attempts"],
            max_attempts=row["max_attempts"], worker_id=row["worker_id"],
            lease_until=row["lease_until"],
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            error=row["error"], created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def enqueue(
        self, owner_id: str, task_type: str, payload: dict[str, Any], *,
        requires_approval: bool = True, idempotency_key: str | None = None,
        max_attempts: int = 3,
    ) -> Task:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        if not isinstance(task_type, str) or not task_type.strip() or len(task_type) > 100:
            raise ValueError("A task type of 1-100 characters is required.")
        if not isinstance(payload, dict):
            raise ValueError("Task payload must be a JSON object.")
        if not 1 <= max_attempts <= 10:
            raise ValueError("max_attempts must be between 1 and 10.")
        if idempotency_key is not None and (not idempotency_key.strip() or len(idempotency_key) > 128):
            raise ValueError("Invalid idempotency key.")
        try:
            payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Payload must contain finite JSON-compatible values.") from exc
        if len(payload_json.encode("utf-8")) > self.max_payload_bytes:
            raise ValueError("Task payload exceeds configured size limit.")
        digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        task_id, now = str(uuid.uuid4()), _stamp(_now())
        status = "awaiting_approval" if requires_approval else "pending"
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if idempotency_key is not None:
                existing = db.execute(
                    "SELECT * FROM tasks WHERE owner_id=? AND idempotency_key=?",
                    (owner_id, idempotency_key),
                ).fetchone()
                if existing:
                    if existing["payload_digest"] != digest or existing["task_type"] != task_type:
                        db.rollback()
                        raise ValueError("Idempotency key already belongs to a different task.")
                    db.commit()
                    return self._task(existing)
            db.execute("""
                INSERT INTO tasks(task_id,owner_id,task_type,payload_json,payload_digest,
                    idempotency_key,status,max_attempts,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)
            """, (task_id, owner_id, task_type, payload_json, digest, idempotency_key,
                  status, max_attempts, now, now))
            self._event(db, task_id, owner_id, "enqueued", {"status": status})
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(row)

    def approve(self, task_id: str, owner_id: str) -> Task:
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE tasks SET status='pending',updated_at=?
                WHERE task_id=? AND owner_id=? AND status='awaiting_approval'""",
                (now, task_id, owner_id))
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Task is not awaiting approval or does not belong to owner.")
            self._event(db, task_id, owner_id, "approved", {})
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(row)

    def claim(self, worker_id: str, *, lease_seconds: int = 60) -> Task | None:
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 128:
            raise ValueError("Valid worker_id is required.")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600.")
        now_dt, now = _now(), _stamp(_now())
        lease_until = _stamp(now_dt + timedelta(seconds=lease_seconds))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # Expired leases are retryable; exhausted tasks become failed.
            expired = db.execute("""SELECT task_id,owner_id,attempts,max_attempts FROM tasks
                WHERE status='running' AND lease_until<=?""", (now,)).fetchall()
            for row in expired:
                new_status = "pending" if row["attempts"] < row["max_attempts"] else "failed"
                db.execute("""UPDATE tasks SET status=?,worker_id=NULL,lease_until=NULL,
                    error=?,updated_at=? WHERE task_id=? AND status='running'""",
                    (new_status, "Worker lease expired.", now, row["task_id"]))
                self._event(db, row["task_id"], row["owner_id"], "lease_expired", {"next_status": new_status})
            row = db.execute("""SELECT * FROM tasks WHERE status='pending'
                AND attempts<max_attempts ORDER BY created_at,task_id LIMIT 1""").fetchone()
            if row is None:
                db.commit()
                return None
            cur = db.execute("""UPDATE tasks SET status='running',worker_id=?,lease_until=?,
                attempts=attempts+1,updated_at=? WHERE task_id=? AND status='pending'""",
                (worker_id, lease_until, now, row["task_id"]))
            if cur.rowcount != 1:
                db.rollback()
                return None
            self._event(db, row["task_id"], row["owner_id"], "claimed", {"worker_id": worker_id})
            claimed = db.execute("SELECT * FROM tasks WHERE task_id=?", (row["task_id"],)).fetchone()
            db.commit()
            return self._task(claimed)

    def renew_lease(self, task_id: str, worker_id: str, *, lease_seconds: int = 60) -> Task:
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600.")
        now_dt = _now()
        now, lease_until = _stamp(now_dt), _stamp(now_dt + timedelta(seconds=lease_seconds))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE tasks SET lease_until=?,updated_at=?
                WHERE task_id=? AND worker_id=? AND status='running' AND lease_until>?""",
                (lease_until, now, task_id, worker_id, now))
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Task lease is missing, expired, or owned by another worker.")
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(row)

    def complete(self, task_id: str, worker_id: str, result: dict[str, Any]) -> Task:
        if not isinstance(result, dict):
            raise ValueError("Task result must be a JSON object.")
        try:
            result_json = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Task result must contain finite JSON-compatible values.") from exc
        if len(result_json.encode("utf-8")) > self.max_payload_bytes:
            raise ValueError("Task result exceeds configured size limit.")
        return self._finish(task_id, worker_id, "succeeded", result_json, None)

    def fail(self, task_id: str, worker_id: str, error: str, *, retry: bool = False) -> Task:
        if not isinstance(error, str) or not error:
            raise ValueError("A non-empty error description is required.")
        return self._finish(task_id, worker_id, "pending" if retry else "failed", None, error[:2000])

    def _finish(self, task_id: str, worker_id: str, status: str,
                result_json: str | None, error: str | None) -> Task:
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT owner_id,attempts,max_attempts,lease_until FROM tasks WHERE task_id=? AND status='running' AND worker_id=?",
                             (task_id, worker_id)).fetchone()
            if row is None or row["lease_until"] is None or row["lease_until"] <= now:
                db.rollback()
                raise ValueError("Task lease is missing, expired, or owned by another worker.")
            final_status = status
            if status == "pending" and row["attempts"] >= row["max_attempts"]:
                final_status = "failed"
            db.execute("""UPDATE tasks SET status=?,result_json=?,error=?,worker_id=NULL,
                lease_until=NULL,updated_at=? WHERE task_id=?""",
                (final_status, result_json, error, now, task_id))
            self._event(db, task_id, row["owner_id"], final_status, {"error": error} if error else {})
            updated = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(updated)

    def reject(self, task_id: str, owner_id: str, reason: str = "") -> Task:
        """Reject an awaiting approval task; persisted state remains cancelled."""
        if len(reason) > 500:
            raise ValueError("Rejection reason must be at most 500 characters.")
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE tasks SET status='cancelled',worker_id=NULL,
                   lease_until=NULL,error=?,updated_at=?
                   WHERE task_id=? AND owner_id=? AND status='awaiting_approval'""",
                (reason or "Rejected by owner.", now, task_id, owner_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Task is not awaiting approval or does not belong to owner.")
            self._event(db, task_id, owner_id, "rejected", {"reason": reason[:500]})
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(row)

    def cancel(self, task_id: str, owner_id: str) -> Task:
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE tasks SET status='cancelled',worker_id=NULL,
                lease_until=NULL,updated_at=? WHERE task_id=? AND owner_id=?
                AND status IN ('pending','awaiting_approval')""", (now, task_id, owner_id))
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Task cannot be cancelled or does not belong to owner.")
            self._event(db, task_id, owner_id, "cancelled", {})
            row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            db.commit()
            return self._task(row)

    def list_events(self, task_id: str, owner_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200.")
        with self._connect() as db:
            owned = db.execute(
                "SELECT 1 FROM tasks WHERE task_id=? AND owner_id=?",
                (task_id, owner_id),
            ).fetchone()
            if owned is None:
                return []
            rows = db.execute(
                """SELECT event_id, event, details_json, created_at
                   FROM task_events WHERE task_id=? AND owner_id=?
                   ORDER BY event_id ASC LIMIT ?""",
                (task_id, owner_id, limit),
            ).fetchall()
            return [
                {
                    "event_id": row["event_id"],
                    "event": row["event"],
                    "details": json.loads(row["details_json"]),
                    "created_at": row["created_at"],
                }
                for row in rows
            ]

    def list_for_owner(self, owner_id: str, *, limit: int = 50) -> list[Task]:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM tasks WHERE owner_id=? ORDER BY created_at DESC, task_id DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
            return [self._task(row) for row in rows]

    def list_awaiting_approval(self, owner_id: str, *, limit: int = 50) -> list[Task]:
        """Return only this owner's tasks waiting for an explicit decision."""
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM tasks WHERE owner_id=? AND status='awaiting_approval'
                   ORDER BY created_at ASC, task_id ASC LIMIT ?""",
                (owner_id, limit),
            ).fetchall()
            return [self._task(row) for row in rows]

    def summary_for_owner(self, owner_id: str) -> dict[str, int]:
        """Count all task states for one owner without truncating the result set."""
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT status, COUNT(*) AS total FROM tasks WHERE owner_id=? GROUP BY status",
                (owner_id,),
            ).fetchall()
        summary = {state: 0 for state in sorted(_STATES)}
        for row in rows:
            summary[row["status"]] = row["total"]
        summary["total"] = sum(summary.values())
        summary["awaiting_decision"] = summary["awaiting_approval"]
        return summary

    def get(self, task_id: str, owner_id: str) -> Task | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM tasks WHERE task_id=? AND owner_id=?",
                             (task_id, owner_id)).fetchone()
            return self._task(row) if row else None

    @staticmethod
    def _event(db: sqlite3.Connection, task_id: str, owner_id: str,
               event: str, details: dict[str, Any]) -> None:
        db.execute("""INSERT INTO task_events(task_id,owner_id,event,details_json,created_at)
            VALUES(?,?,?,?,?)""",
            (task_id, owner_id, event, json.dumps(details, sort_keys=True),
             _stamp(_now())))
