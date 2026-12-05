#!/usr/bin/env python3
"""ALPHA Session Gateway persistence prototype.

This module is deliberately not wired to a network listener or desktop/mobile UI.
It stores only hashes of pairing and refresh tokens. It is not production auth.
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class SessionStoreError(Exception):
    pass


class InvalidPairingCode(SessionStoreError):
    pass


class InvalidRefreshToken(SessionStoreError):
    pass


DEFAULT_SESSION_SCOPES = ("device:read", "projects:read", "conversations:read", "events:read")


class SessionStore:
    def __init__(self, database: str | Path):
        self.database = str(database)
        self._initialize()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _initialize(self):
        with self._connect() as db:
            db.executescript("""
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    platform TEXT NOT NULL CHECK(platform IN ('alpha-desktop','alpha-mobile')),
                    status TEXT NOT NULL CHECK(status IN ('pending','active','revoked')),
                    created_at INTEGER NOT NULL,
                    revoked_at INTEGER,
                    pending_expires_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS pairing_codes (
                    id TEXT PRIMARY KEY,
                    code_hash TEXT NOT NULL UNIQUE,
                    owner_user_id TEXT NOT NULL,
                    target_platform TEXT NOT NULL CHECK(target_platform IN ('alpha-desktop','alpha-mobile')),
                    expires_at INTEGER NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    consumed_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    device_id TEXT NOT NULL REFERENCES devices(id),
                    status TEXT NOT NULL CHECK(status IN ('active','revoked')),
                    created_at INTEGER NOT NULL,
                    revoked_at INTEGER,
                    scopes_json TEXT NOT NULL DEFAULT '["device:read","projects:read","conversations:read","events:read"]'
                );
                CREATE TABLE IF NOT EXISTS refresh_tokens (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id),
                    family_id TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    issued_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    consumed_at INTEGER,
                    revoked_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_refresh_family ON refresh_tokens(family_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_device ON sessions(device_id, status);
                CREATE TABLE IF NOT EXISTS audit_events (
                    id TEXT PRIMARY KEY,
                    occurred_at INTEGER NOT NULL,
                    actor_user_id TEXT,
                    device_id TEXT,
                    session_id TEXT,
                    event_type TEXT NOT NULL,
                    result TEXT NOT NULL,
                    correlation_id TEXT NOT NULL
                );
            """)
            device_columns = {row["name"] for row in db.execute("PRAGMA table_info(devices)").fetchall()}
            if "pending_expires_at" not in device_columns:
                db.execute("ALTER TABLE devices ADD COLUMN pending_expires_at INTEGER")
            # Idempotent migration for databases created before scopes were persisted.
            session_columns = {
                row["name"] for row in db.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "scopes_json" not in session_columns:
                db.execute(
                    """ALTER TABLE sessions ADD COLUMN scopes_json TEXT NOT NULL
                    DEFAULT '["device:read","projects:read","conversations:read","events:read"]'"""
                )

    def _audit(self, db, actor, device, session, event, result, correlation):
        db.execute(
            "INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), int(time.time()), actor, device, session,
             event, result, correlation or str(uuid.uuid4())),
        )

    def issue_pairing_code(self, owner_user_id: str, target_platform: str,
                           ttl_seconds: int = 300, now: int | None = None):
        if target_platform not in ("alpha-desktop", "alpha-mobile"):
            raise ValueError("Unsupported platform")
        if not 1 <= ttl_seconds <= 300:
            raise ValueError("Pairing TTL must be between 1 and 300 seconds")
        now = int(time.time()) if now is None else int(now)
        code = secrets.token_urlsafe(24)  # 192 bits before URL-safe encoding
        pairing_id = str(uuid.uuid4())
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT INTO pairing_codes VALUES (?,?,?,?,?,?,?,NULL)",
                (pairing_id, self._hash(code), owner_user_id, target_platform,
                 now + ttl_seconds, 0, 5),
            )
            self._audit(db, owner_user_id, None, None, "pairing_code.issued",
                        "success", pairing_id)
            db.commit()
        return {"pairing_id": pairing_id, "pairing_code": code,
                "expires_at": now + ttl_seconds}

    def consume_pairing_code(self, code: str, device_id: str, platform: str,
                             now: int | None = None):
        now = int(time.time()) if now is None else int(now)
        if platform not in ("alpha-desktop", "alpha-mobile"):
            raise ValueError("Unsupported platform")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM pairing_codes WHERE code_hash=?",
                (self._hash(code),),
            ).fetchone()
            if (row is None or row["consumed_at"] is not None or
                    row["expires_at"] <= now or row["attempts"] >= row["max_attempts"] or
                    row["target_platform"] != platform):
                if row is not None and row["consumed_at"] is None:
                    db.execute("UPDATE pairing_codes SET attempts=attempts+1 WHERE id=?",
                               (row["id"],))
                db.commit()
                raise InvalidPairingCode("Pairing code is invalid or expired")
            # A device identifier is immutable once assigned to another owner.
            existing = db.execute("SELECT user_id,status FROM devices WHERE id=?",
                                  (device_id,)).fetchone()
            if existing and existing["user_id"] != row["owner_user_id"]:
                db.rollback()
                raise SessionStoreError("Device belongs to another user")
            if existing and existing["status"] != "revoked":
                db.rollback()
                raise SessionStoreError("Device is already active or awaiting confirmation")
            db.execute("UPDATE pairing_codes SET consumed_at=? WHERE id=?",
                       (now, row["id"]))
            db.execute(
                "INSERT INTO devices(id,user_id,platform,status,created_at,pending_expires_at) VALUES(?,?,?,'pending',?,?) "
                "ON CONFLICT(id) DO UPDATE SET platform=excluded.platform,status='pending',revoked_at=NULL,pending_expires_at=excluded.pending_expires_at",
                (device_id, row["owner_user_id"], platform, now, now + 600),
            )
            self._audit(db, row["owner_user_id"], device_id, None,
                        "device.pairing_requested", "pending_trusted_confirmation", row["id"])
            db.commit()
            return {"user_id": row["owner_user_id"], "device_id": device_id,
                    "status": "pending_trusted_confirmation"}

    def confirm_pending_device(self, authenticated_user_id: str,
                               trusted_device_id: str, pending_device_id: str,
                               now: int | None = None):
        """Confirm a pending device from a different, already-active device."""
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            trusted = db.execute(
                "SELECT id FROM devices WHERE id=? AND user_id=? AND status='active'",
                (trusted_device_id, authenticated_user_id),
            ).fetchone()
            pending = db.execute(
                "SELECT id,platform,pending_expires_at FROM devices WHERE id=? AND user_id=? AND status='pending'",
                (pending_device_id, authenticated_user_id),
            ).fetchone()
            if not trusted or not pending or trusted_device_id == pending_device_id:
                db.rollback()
                raise SessionStoreError("Trusted confirmation is not authorized")
            if pending["pending_expires_at"] is None or pending["pending_expires_at"] <= now:
                db.execute("UPDATE devices SET status='revoked',revoked_at=? WHERE id=? AND status='pending'",
                           (now, pending_device_id))
                self._audit(db, authenticated_user_id, pending_device_id, None,
                            "device.pairing_expired", "revoked", pending_device_id)
                db.commit()
                raise SessionStoreError("Pending device confirmation expired")
            db.execute("UPDATE devices SET status='active',pending_expires_at=NULL WHERE id=? AND status='pending'",
                       (pending_device_id,))
            session_id = str(uuid.uuid4())
            family_id = str(uuid.uuid4())
            refresh = secrets.token_urlsafe(48)
            import json
            db.execute(
                "INSERT INTO sessions(id,user_id,device_id,status,created_at,revoked_at,scopes_json) "
                "VALUES(?,?,?,'active',?,NULL,?)",
                (session_id, authenticated_user_id, pending_device_id, now,
                 json.dumps(DEFAULT_SESSION_SCOPES)),
            )
            db.execute("INSERT INTO refresh_tokens VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (str(uuid.uuid4()), session_id, family_id,
                        self._hash(refresh), now, now + 30 * 24 * 3600))
            self._audit(db, authenticated_user_id, pending_device_id, session_id,
                        "device.paired", "success", trusted_device_id)
            db.commit()
            return {"user_id": authenticated_user_id, "device_id": pending_device_id,
                    "session_id": session_id, "refresh_token": refresh,
                    "refresh_expires_at": now + 30 * 24 * 3600}


    def cancel_pending_device(self, authenticated_user_id: str, pending_device_id: str,
                              now: int | None = None) -> bool:
        """Cancel only a pending device owned by the authenticated user."""
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id FROM devices WHERE id=? AND user_id=? AND status='pending'",
                (pending_device_id, authenticated_user_id),
            ).fetchone()
            if row is None:
                db.rollback()
                return False
            db.execute(
                "UPDATE devices SET status='revoked',revoked_at=?,pending_expires_at=NULL "
                "WHERE id=? AND status='pending'",
                (now, pending_device_id),
            )
            self._audit(db, authenticated_user_id, pending_device_id, None,
                        "device.pairing_cancelled", "success", pending_device_id)
            db.commit()
            return True

    def expire_pending_devices(self, now: int | None = None) -> int:
        """Revoke expired pending devices; safe to run repeatedly."""
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT id,user_id FROM devices WHERE status='pending' "
                "AND pending_expires_at IS NOT NULL AND pending_expires_at<=?",
                (now,),
            ).fetchall()
            for row in rows:
                db.execute(
                    "UPDATE devices SET status='revoked',revoked_at=?,pending_expires_at=NULL "
                    "WHERE id=? AND status='pending'",
                    (now, row["id"]),
                )
                self._audit(db, row["user_id"], row["id"], None,
                            "device.pairing_expired", "revoked", row["id"])
            db.commit()
            return len(rows)

    def rotate_refresh_token(self, refresh_token: str, now: int | None = None,
                             result_factory=None):
        """Rotate atomically with optional local result creation before commit.

        If result_factory raises, the transaction rolls back and the presented
        refresh token remains usable. The callback must not perform I/O or
        external side effects.
        """
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT r.*,s.user_id,s.device_id,s.status AS session_status,d.status AS device_status "
                "FROM refresh_tokens r JOIN sessions s ON s.id=r.session_id "
                "JOIN devices d ON d.id=s.device_id WHERE r.token_hash=?",
                (self._hash(refresh_token),),
            ).fetchone()
            if row is None or row["revoked_at"] is not None:
                db.rollback()
                raise InvalidRefreshToken("Refresh token is invalid")
            if row["consumed_at"] is not None:
                db.execute("UPDATE refresh_tokens SET revoked_at=? WHERE family_id=?",
                           (now, row["family_id"]))
                db.execute("UPDATE sessions SET status='revoked',revoked_at=? WHERE id=?",
                           (now, row["session_id"]))
                
                self._audit(db, row["user_id"], row["device_id"], row["session_id"],
                            "refresh_token.reuse_detected", "family_revoked", row["family_id"])
                db.commit()
                raise InvalidRefreshToken("Refresh token reuse detected; family revoked")
            if (row["expires_at"] <= now or row["session_status"] != "active"
                    or row["device_status"] != "active"):
                db.rollback()
                raise InvalidRefreshToken("Refresh token expired or session revoked")
            next_token = secrets.token_urlsafe(48)
            next_id = str(uuid.uuid4())
            db.execute("UPDATE refresh_tokens SET consumed_at=? WHERE id=? AND consumed_at IS NULL",
                       (now, row["id"]))
            db.execute("INSERT INTO refresh_tokens VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (next_id, row["session_id"], row["family_id"],
                        self._hash(next_token), now, now + 30 * 24 * 3600))
            self._audit(db, row["user_id"], row["device_id"], row["session_id"],
                        "refresh_token.rotated", "success", row["family_id"])
            result = {"refresh_token": next_token, "user_id": row["user_id"],
                      "session_id": row["session_id"], "device_id": row["device_id"],
                      "refresh_expires_at": now + 30 * 24 * 3600}
            if result_factory is not None:
                result["issued_result"] = result_factory(result)
            db.commit()
            return result

    def is_session_active(self, user_id: str, session_id: str,
                          device_id: str, now: int | None = None) -> bool:
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            row = db.execute(
                "SELECT s.id FROM sessions s JOIN devices d ON d.id=s.device_id "
                "WHERE s.id=? AND s.user_id=? AND s.device_id=? "
                "AND s.status='active' AND d.status='active'",
                (session_id, user_id, device_id),
            ).fetchone()
            return row is not None

    def get_session_scopes(self, user_id: str, session_id: str,
                           device_id: str) -> frozenset[str]:
        """Return server-persisted scopes only for an active session and device."""
        import json
        with self._connect() as db:
            row = db.execute(
                "SELECT s.scopes_json FROM sessions s JOIN devices d ON d.id=s.device_id "
                "WHERE s.id=? AND s.user_id=? AND s.device_id=? "
                "AND s.status='active' AND d.status='active'",
                (session_id, user_id, device_id),
            ).fetchone()
            if row is None:
                return frozenset()
            try:
                scopes = json.loads(row["scopes_json"])
            except (TypeError, ValueError):
                return frozenset()
            if not isinstance(scopes, list) or not all(
                isinstance(scope, str) and scope for scope in scopes
            ):
                return frozenset()
            return frozenset(scopes)

    def revoke_device(self, user_id: str, device_id: str, now: int | None = None):
        now = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM devices WHERE id=? AND user_id=?",
                             (device_id, user_id)).fetchone()
            if row is None:
                db.rollback()
                return False
            db.execute("UPDATE devices SET status='revoked',revoked_at=? WHERE id=?",
                       (now, device_id))
            db.execute("UPDATE sessions SET status='revoked',revoked_at=? WHERE device_id=?",
                       (now, device_id))
            db.execute(
                "UPDATE refresh_tokens SET revoked_at=? WHERE session_id IN "
                "(SELECT id FROM sessions WHERE device_id=?)",
                (now, device_id),
            )
            self._audit(db, user_id, device_id, None, "device.revoked",
                        "success", str(uuid.uuid4()))
            db.commit()
            return True
