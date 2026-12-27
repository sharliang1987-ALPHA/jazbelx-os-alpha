"""Durably reserve an approved activation operation in SQLite.

The approval nonce, activation operation and transaction-state transition are
committed together. This module does not change the active pointer, grant
capabilities, start services or execute component code.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

from alpha_component_activation_approval import (
    ActivationApprovalError,
    verify_activation_approval,
)
from alpha_component_journal import JournalError, _database


class ActivationCommitError(ValueError):
    pass


def _canonical(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def reserve_activation_operation(*, intent: dict, approval_path: str | Path,
                                 trust_store_path: str | Path,
                                 journal_path: str | Path,
                                 now: int | None = None) -> dict:
    """Consume one activation nonce and persist a recoverable pending operation."""
    try:
        verified = verify_activation_approval(
            intent, approval_path, trust_store_path, now=now)
    except (ActivationApprovalError, OSError, ValueError) as exc:
        raise ActivationCommitError("Activation approval verification failed.") from exc
    if verified.get("approval_signature_verified") is not True or verified.get("nonce_consumed") is not False:
        raise ActivationCommitError("Approval verifier returned an invalid state.")
    intent_digest = verified["intent_sha256"]
    if intent.get("activation_intent_sha256") != intent_digest:
        raise ActivationCommitError("Activation intent digest mismatch.")
    timestamp = int(time.time()) if now is None else now
    if timestamp >= verified["expires_at"]:
        raise ActivationCommitError("Activation approval expired before reservation.")
    operation_id = verified["approval_id"]
    target = intent["target_pointer"]
    target_json = _canonical(target)
    target_digest = hashlib.sha256(target_json.encode("utf-8")).hexdigest()
    if target_digest != intent["target_pointer_sha256"]:
        raise ActivationCommitError("Target pointer digest mismatch.")
    db, _ = _database(journal_path)
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state,plan_sha256,component_id,version FROM transactions WHERE transaction_id=?",
            (intent["transaction_id"],),
        ).fetchone()
        if row is None or row[0] != "VERIFIED":
            raise ActivationCommitError("Install transaction must be VERIFIED.")
        if (row[1] != intent["plan_sha256"] or row[2] != intent["component_id"]
                or row[3] != intent["version"]):
            raise ActivationCommitError("Activation intent does not match the install journal.")
        db.execute("""
            CREATE TABLE IF NOT EXISTS activation_operations (
                operation_id TEXT PRIMARY KEY,
                transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(transaction_id),
                nonce TEXT NOT NULL UNIQUE,
                intent_sha256 TEXT NOT NULL UNIQUE,
                component_id TEXT NOT NULL,
                version TEXT NOT NULL,
                artifact_sha256 TEXT NOT NULL,
                pointer_path TEXT NOT NULL,
                expected_generation INTEGER NOT NULL,
                expected_pointer_sha256 TEXT,
                target_pointer_json TEXT NOT NULL,
                target_pointer_sha256 TEXT NOT NULL,
                approval_expires_at INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN
                    ('PREPARED','POINTER_SWITCHED','HEALTHY','RECOVERY_REQUIRED','ROLLED_BACK')),
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS consumed_activation_approvals (
                nonce TEXT PRIMARY KEY,
                approval_id TEXT NOT NULL UNIQUE,
                intent_sha256 TEXT NOT NULL UNIQUE,
                transaction_id TEXT NOT NULL REFERENCES transactions(transaction_id),
                consumed_at INTEGER NOT NULL
            )
        """)
        db.execute("""
            INSERT INTO activation_operations
            (operation_id,transaction_id,nonce,intent_sha256,component_id,version,
             artifact_sha256,pointer_path,expected_generation,expected_pointer_sha256,
             target_pointer_json,target_pointer_sha256,approval_expires_at,state,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'PREPARED',?,?)
        """, (
            operation_id, intent["transaction_id"], verified["nonce"], intent_digest,
            intent["component_id"], intent["version"], intent["artifact_sha256"],
            intent["active_pointer_path"], intent["expected_active_generation"],
            intent["expected_active_pointer_sha256"], target_json, target_digest,
            verified["expires_at"], timestamp, timestamp,
        ))
        db.execute(
            "INSERT INTO consumed_activation_approvals(nonce,approval_id,intent_sha256,transaction_id,consumed_at) VALUES(?,?,?,?,?)",
            (verified["nonce"], operation_id, intent_digest, intent["transaction_id"], timestamp),
        )
        db.execute(
            "UPDATE transactions SET state='ACTIVATION_PENDING',updated_at=? WHERE transaction_id=? AND state='VERIFIED'",
            (timestamp, intent["transaction_id"]),
        )
        if db.execute("SELECT changes()").fetchone()[0] != 1:
            raise ActivationCommitError("Install transaction changed concurrently.")
        db.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise ActivationCommitError("Activation approval, nonce, or transaction was already reserved.") from exc
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()
    return {
        "status": "ACTIVATION_PREPARED",
        "operation_id": operation_id,
        "transaction_id": intent["transaction_id"],
        "intent_sha256": intent_digest,
        "nonce_consumed": True,
        "operation_persisted": True,
        "active_pointer_changed": False,
        "permissions_granted": False,
        "service_started": False,
        "code_executed": False,
    }


def inspect_activation_operations(*, journal_path: str | Path) -> list[dict]:
    db, _ = _database(journal_path)
    try:
        try:
            rows = db.execute("""
                SELECT operation_id,transaction_id,component_id,version,state,
                       expected_generation,expected_pointer_sha256,target_pointer_sha256,
                       approval_expires_at,created_at,updated_at
                FROM activation_operations
                WHERE state IN ('PREPARED','POINTER_SWITCHED','RECOVERY_REQUIRED')
                ORDER BY created_at,operation_id
            """).fetchall()
        except sqlite3.OperationalError:
            return []
    finally:
        db.close()
    fields = ("operation_id","transaction_id","component_id","version","state",
              "expected_generation","expected_pointer_sha256","target_pointer_sha256",
              "approval_expires_at","created_at","updated_at")
    return [dict(zip(fields, row)) for row in rows]
