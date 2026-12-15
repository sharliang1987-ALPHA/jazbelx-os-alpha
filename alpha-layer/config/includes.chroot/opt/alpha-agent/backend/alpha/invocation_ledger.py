"""Durable invocation ledger for ALPHA Tool Broker.

This module records invocation identity, idempotency, leases and effect
reconciliation. It never executes adapters and never retries external effects.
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


TERMINAL = {"effect_committed", "not_committed", "effect_unknown", "failed"}
ACTIVE = {"accepted", "running", "cancel_requested", "reconciling"}


class LedgerError(RuntimeError):
    pass


class IdempotencyConflict(LedgerError):
    pass


class StaleLease(LedgerError):
    pass


@dataclass(frozen=True)
class InvocationRecord:
    invocation_id: str
    owner_id: str
    capability_id: str
    capability_version: str
    idempotency_key: str
    request_digest: str
    state: str
    generation: int
    worker_id: str | None
    lease_until: str | None
    external_operation_id: str | None
    execution_returned: bool
    result: dict[str, Any] | None
    created_at: str
    updated_at: str


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _canonical(value: dict[str, Any]) -> tuple[str, str]:
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invocation request must contain finite JSON values.") from exc
    return raw, hashlib.sha256(raw.encode("utf-8")).hexdigest()


class InvocationLedger:
    """SQLite WAL ledger. Expired executions become UNKNOWN, never auto-replayed."""

    def __init__(self, database: str | Path, *, timeout: float = 10.0):
        self.database = str(database)
        self.timeout = timeout
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS invocations (
                    invocation_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    capability_version TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    request_digest TEXT NOT NULL,
                    state TEXT NOT NULL CHECK(state IN
                      ('accepted','running','cancel_requested','reconciling',
                       'effect_committed','not_committed','effect_unknown','failed')),
                    generation INTEGER NOT NULL DEFAULT 0,
                    worker_id TEXT,
                    lease_until TEXT,
                    external_operation_id TEXT,
                    execution_returned INTEGER NOT NULL DEFAULT 0 CHECK(execution_returned IN (0,1)),
                    result_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(owner_id, capability_id, capability_version, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_invocations_recovery
                    ON invocations(state, lease_until);
                CREATE TABLE IF NOT EXISTS invocation_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    invocation_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(invocation_id) REFERENCES invocations(invocation_id)
                );
                CREATE INDEX IF NOT EXISTS idx_invocation_events
                    ON invocation_events(invocation_id, event_id);
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(invocations)")}
            if "execution_returned" not in columns:
                db.execute("ALTER TABLE invocations ADD COLUMN execution_returned INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=self.timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _event(db, invocation_id: str, event: str, details: dict[str, Any]) -> None:
        db.execute(
            "INSERT INTO invocation_events(invocation_id,event,details_json,created_at) VALUES(?,?,?,?)",
            (invocation_id, event, json.dumps(details, sort_keys=True), _stamp(_now())),
        )

    @staticmethod
    def _record(row: sqlite3.Row) -> InvocationRecord:
        return InvocationRecord(
            invocation_id=row["invocation_id"], owner_id=row["owner_id"],
            capability_id=row["capability_id"], capability_version=row["capability_version"],
            idempotency_key=row["idempotency_key"], request_digest=row["request_digest"],
            state=row["state"], generation=row["generation"], worker_id=row["worker_id"],
            lease_until=row["lease_until"], external_operation_id=row["external_operation_id"],
            execution_returned=bool(row["execution_returned"]),
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            created_at=row["created_at"], updated_at=row["updated_at"],
        )

    def accept(self, *, owner_id: str, capability_id: str, capability_version: str,
               idempotency_key: str, request: dict[str, Any]) -> tuple[InvocationRecord, bool]:
        for name, value, limit in (
            ("owner_id", owner_id, 128), ("capability_id", capability_id, 100),
            ("capability_version", capability_version, 32), ("idempotency_key", idempotency_key, 128),
        ):
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"Invalid {name}.")
        if not isinstance(request, dict):
            raise ValueError("request must be a JSON object.")
        _, digest = _canonical(request)
        now, invocation_id = _stamp(_now()), str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT * FROM invocations WHERE owner_id=? AND capability_id=?
                AND capability_version=? AND idempotency_key=?""",
                (owner_id, capability_id, capability_version, idempotency_key)).fetchone()
            if row:
                if row["request_digest"] != digest:
                    db.rollback()
                    raise IdempotencyConflict("Idempotency key is already bound to another request.")
                db.commit()
                return self._record(row), False
            db.execute("""INSERT INTO invocations(invocation_id,owner_id,capability_id,
                capability_version,idempotency_key,request_digest,state,created_at,updated_at)
                VALUES(?,?,?,?,?,?,'accepted',?,?)""",
                (invocation_id, owner_id, capability_id, capability_version,
                 idempotency_key, digest, now, now))
            self._event(db, invocation_id, "accepted", {"request_digest": digest})
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(row), True

    def claim(self, invocation_id: str, worker_id: str, *, lease_seconds: int = 60) -> InvocationRecord:
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 128:
            raise ValueError("Invalid worker_id.")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600.")
        now_dt = _now()
        now, until = _stamp(now_dt), _stamp(now_dt + timedelta(seconds=lease_seconds))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            if row is None:
                raise LedgerError("Invocation not found.")
            if row["state"] != "accepted":
                raise LedgerError("Only accepted invocations may be claimed; never replay an uncertain effect.")
            generation = row["generation"] + 1
            cur = db.execute("""UPDATE invocations SET state='running',worker_id=?,lease_until=?,
                generation=?,updated_at=? WHERE invocation_id=? AND state='accepted'""",
                (worker_id, until, generation, now, invocation_id))
            if cur.rowcount != 1:
                raise LedgerError("Invocation claim lost a concurrent race.")
            self._event(db, invocation_id, "claimed", {"worker_id": worker_id, "generation": generation})
            result = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(result)

    def renew(self, invocation_id: str, worker_id: str, generation: int, *,
              lease_seconds: int = 60) -> InvocationRecord:
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600.")
        now_dt = _now()
        now, until = _stamp(now_dt), _stamp(now_dt + timedelta(seconds=lease_seconds))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE invocations SET lease_until=?,updated_at=?
                WHERE invocation_id=? AND worker_id=? AND generation=?
                AND state IN ('running','cancel_requested','reconciling')
                AND lease_until>?""",
                (until, now, invocation_id, worker_id, generation, now))
            if cur.rowcount != 1:
                raise StaleLease("Lease is expired, stale, or owned by another worker.")
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(row)

    def request_cancel(self, invocation_id: str) -> InvocationRecord:
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            if row is None:
                raise LedgerError("Invocation not found.")
            if row["state"] == "accepted":
                db.execute("""UPDATE invocations SET state='not_committed',updated_at=?
                    WHERE invocation_id=? AND state='accepted'""", (now, invocation_id))
                self._event(db, invocation_id, "cancelled_before_claim", {})
            elif row["state"] == "running":
                db.execute("""UPDATE invocations SET state='cancel_requested',updated_at=?
                    WHERE invocation_id=? AND state='running'""", (now, invocation_id))
                self._event(db, invocation_id, "cancel_requested", {})
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            if row is None:
                raise LedgerError("Invocation not found.")
            db.commit()
            return self._record(row)


    def mark_execution_returned(self, invocation_id: str, worker_id: str,
                                generation: int) -> InvocationRecord:
        """Persist that adapter execution returned; cancellation may reconcile only after this."""
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE invocations SET execution_returned=1,updated_at=?
                WHERE invocation_id=? AND worker_id=? AND generation=?
                AND state IN ('running','cancel_requested') AND execution_returned=0
                AND lease_until>?""",
                (now, invocation_id, worker_id, generation, now))
            if cur.rowcount == 1:
                self._event(db, invocation_id, "execution_returned", {"generation": generation})
            else:
                # Idempotent retry is safe only for the same live owner and generation.
                row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
                if (row is None or row["worker_id"] != worker_id
                        or row["generation"] != generation
                        or row["state"] not in {"running", "cancel_requested"}
                        or not row["execution_returned"]
                        or row["lease_until"] is None or row["lease_until"] <= now):
                    raise StaleLease("Cannot mark execution returned with a stale lease.")
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(row)

    def claim_reconciliation(self, invocation_id: str, controller_id: str, *,
                             lease_seconds: int = 60) -> InvocationRecord:
        """Atomically assign one controller after adapter execution has returned."""
        if not isinstance(controller_id, str) or not controller_id.strip() or len(controller_id) > 128:
            raise ValueError("Invalid controller_id.")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600.")
        now_dt = _now()
        now, until = _stamp(now_dt), _stamp(now_dt + timedelta(seconds=lease_seconds))
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            if row is None:
                raise LedgerError("Invocation not found.")
            if row["state"] != "cancel_requested" or not row["execution_returned"]:
                raise LedgerError("Reconciliation requires a pending cancellation and returned execution.")
            generation = row["generation"] + 1
            cur = db.execute("""UPDATE invocations SET state='reconciling',worker_id=?,
                generation=?,lease_until=?,updated_at=?
                WHERE invocation_id=? AND state='cancel_requested' AND execution_returned=1
                AND generation=?""",
                (controller_id, generation, until, now, invocation_id, row["generation"]))
            if cur.rowcount != 1:
                raise LedgerError("Reconciliation claim lost a concurrent race.")
            self._event(db, invocation_id, "reconciliation_claimed",
                        {"controller_id": controller_id, "generation": generation})
            result = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(result)

    def finalize(self, invocation_id: str, worker_id: str, generation: int, *,
                 state: str, result: dict[str, Any] | None = None,
                 external_operation_id: str | None = None) -> InvocationRecord:
        if state not in TERMINAL:
            raise ValueError("Final state must be terminal.")
        if result is not None:
            raw, _ = _canonical(result)
            if len(raw.encode("utf-8")) > 65536:
                raise ValueError("Result exceeds 65536 bytes.")
        else:
            raw = None
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE invocations SET state=?,result_json=?,external_operation_id=?,
                worker_id=NULL,lease_until=NULL,updated_at=?
                WHERE invocation_id=? AND worker_id=? AND generation=?
                AND state IN ('running','cancel_requested','reconciling') AND execution_returned=1
                AND lease_until>?""",
                (state, raw, external_operation_id, now, invocation_id, worker_id, generation, now))
            if cur.rowcount != 1:
                raise StaleLease("Cannot finalize with an expired or stale lease.")
            self._event(db, invocation_id, "finalized", {"state": state,
                "external_operation_id": external_operation_id})
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            db.commit()
            return self._record(row)

    def recover_expired(self) -> int:
        """Fence expired workers and mark effect UNKNOWN; do not automatically replay."""
        now = _stamp(_now())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("""SELECT invocation_id,generation FROM invocations
                WHERE state IN ('running','cancel_requested','reconciling')
                AND lease_until IS NOT NULL AND lease_until<=?""", (now,)).fetchall()
            for row in rows:
                db.execute("""UPDATE invocations SET state='effect_unknown',generation=generation+1,
                    worker_id=NULL,lease_until=NULL,updated_at=?
                    WHERE invocation_id=? AND generation=?""",
                    (now, row["invocation_id"], row["generation"]))
                self._event(db, row["invocation_id"], "lease_expired_unknown",
                            {"fenced_generation": row["generation"] + 1})
            db.commit()
            return len(rows)

    def get(self, invocation_id: str) -> InvocationRecord | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM invocations WHERE invocation_id=?", (invocation_id,)).fetchone()
            return self._record(row) if row else None

    def events(self, invocation_id: str) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("""SELECT event,details_json,created_at FROM invocation_events
                WHERE invocation_id=? ORDER BY event_id""", (invocation_id,)).fetchall()
            return [{"event": r["event"], "details": json.loads(r["details_json"]),
                     "created_at": r["created_at"]} for r in rows]
