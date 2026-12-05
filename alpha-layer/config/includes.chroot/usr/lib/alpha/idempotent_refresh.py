#!/usr/bin/env python3
"""Transactional idempotent refresh extension for the isolated ALPHA prototype.

This module is not an HTTP endpoint and does not provide production key custody.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import uuid

from response_protector import ResponseProtectionError
from session_store import InvalidRefreshToken, SessionStore


class IdempotencyConflict(RuntimeError):
    """An idempotency key was reused for a different logical request."""


class IdempotentRefreshStore(SessionStore):
    """SessionStore with encrypted, bounded refresh-response replay records."""

    OPERATION = "POST /v1/sessions/refresh"
    RETENTION_SECONDS = 45

    def __init__(self, database, response_protector):
        self.response_protector = response_protector
        super().__init__(database)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS refresh_idempotency (
                    id TEXT PRIMARY KEY,
                    actor_user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    family_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    key_hash TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    key_id TEXT NOT NULL,
                    response_ciphertext BLOB NOT NULL,
                    created_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    UNIQUE(actor_user_id, session_id, operation, key_hash)
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS idx_refresh_idempotency_expiry ON refresh_idempotency(expires_at)")

    @staticmethod
    def _aad(record_id, actor, session, device, family, operation, key_hash, fingerprint):
        return json.dumps({
            "v": 1, "record_id": record_id, "actor": actor, "session": session,
            "device": device, "family": family, "operation": operation,
            "key_hash": key_hash, "fingerprint": fingerprint,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")

    @staticmethod
    def _fingerprint(idempotency_key, token_hash, device_id):
        message = (token_hash + "|" + device_id + "|" + IdempotentRefreshStore.OPERATION).encode()
        return hmac.new(idempotency_key.encode("utf-8"), message, hashlib.sha256).hexdigest()

    def rotate_refresh_token_idempotent(self, refresh_token, idempotency_key,
                                        issue_access_token, now=None):
        now = int(time.time()) if now is None else int(now)
        if not isinstance(idempotency_key, str) or len(idempotency_key.encode("utf-8")) < 22:
            raise ValueError("Idempotency-Key must contain at least 128 bits of client-generated entropy")
        if self.response_protector is None:
            raise ResponseProtectionError("Secure replay encryption is unavailable")
        token_hash = self._hash(refresh_token)
        key_hash = self._hash(idempotency_key)
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT r.*,s.user_id,s.device_id,s.status AS session_status,
                          d.status AS device_status
                   FROM refresh_tokens r
                   JOIN sessions s ON s.id=r.session_id
                   JOIN devices d ON d.id=s.device_id
                   WHERE r.token_hash=?""", (token_hash,)
            ).fetchone()
            if row is None or row["revoked_at"] is not None:
                db.rollback()
                raise InvalidRefreshToken("Refresh token is invalid")

            fingerprint = self._fingerprint(idempotency_key, token_hash, row["device_id"])
            existing = db.execute(
                """SELECT * FROM refresh_idempotency
                   WHERE actor_user_id=? AND session_id=? AND operation=? AND key_hash=?""",
                (row["user_id"], row["session_id"], self.OPERATION, key_hash),
            ).fetchone()

            if existing is not None and existing["expires_at"] > now:
                if not hmac.compare_digest(existing["request_fingerprint"], fingerprint):
                    db.rollback()
                    raise IdempotencyConflict("Idempotency-Key conflicts with a different request")
                if row["session_status"] != "active" or row["device_status"] != "active":
                    db.rollback()
                    raise InvalidRefreshToken("Session or device is revoked")
                aad = self._aad(existing["id"], existing["actor_user_id"],
                                existing["session_id"], existing["device_id"],
                                existing["family_id"], existing["operation"],
                                existing["key_hash"], existing["request_fingerprint"])
                try:
                    plaintext = self.response_protector.open(bytes(existing["response_ciphertext"]), aad)
                    replay = json.loads(plaintext.decode("utf-8"))
                except Exception as exc:
                    db.rollback()
                    raise ResponseProtectionError("Stored refresh response could not be authenticated") from exc
                db.commit()
                return {**replay, "idempotent_replay": True}

            if existing is not None:
                db.execute("DELETE FROM refresh_idempotency WHERE id=?", (existing["id"],))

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
            next_expiry = now + 30 * 24 * 3600
            result = {
                **issue_access_token(row["user_id"], row["session_id"], row["device_id"], now),
                "refresh_token": next_token,
                "refresh_expires_at": next_expiry,
            }
            record_id = str(uuid.uuid4())
            aad = self._aad(record_id, row["user_id"], row["session_id"],
                            row["device_id"], row["family_id"], self.OPERATION,
                            key_hash, fingerprint)
            try:
                ciphertext = self.response_protector.seal(
                    json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8"), aad
                )
                key_id = self.response_protector.key_id
                if not isinstance(ciphertext, bytes) or not ciphertext:
                    raise ResponseProtectionError("Invalid protected response")
            except Exception as exc:
                db.rollback()
                if isinstance(exc, ResponseProtectionError):
                    raise
                raise ResponseProtectionError("Refresh response encryption failed") from exc

            db.execute("UPDATE refresh_tokens SET consumed_at=? WHERE id=? AND consumed_at IS NULL",
                       (now, row["id"]))
            db.execute("INSERT INTO refresh_tokens VALUES(?,?,?,?,?,?,NULL,NULL)",
                       (next_id, row["session_id"], row["family_id"],
                        self._hash(next_token), now, next_expiry))
            db.execute(
                """INSERT INTO refresh_idempotency
                   (id,actor_user_id,session_id,device_id,family_id,operation,key_hash,
                    request_fingerprint,key_id,response_ciphertext,created_at,expires_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (record_id, row["user_id"], row["session_id"], row["device_id"],
                 row["family_id"], self.OPERATION, key_hash, fingerprint,
                 key_id, ciphertext, now, now + self.RETENTION_SECONDS),
            )
            self._audit(db, row["user_id"], row["device_id"], row["session_id"],
                        "refresh_token.rotated", "success", row["family_id"])
            db.commit()
            return {**result, "idempotent_replay": False}
