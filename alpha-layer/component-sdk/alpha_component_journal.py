"""Durable approval-nonce journal and install transaction state machine.

This module records authorization consumption and recovery state only. It does
not extract packages, modify component directories, grant permissions, activate
services, execute code, or perform rollback actions.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import sqlite3
import time
import uuid
from pathlib import Path

from alpha_component_approval import (
    ApprovalError,
    _canonical_plan_digest,
    verify_component_approval,
)

SCHEMA_VERSION = 1
MAX_DB_PATH_BYTES = 4096
NONTERMINAL = {
    "APPROVED_RESERVED", "STAGING", "STAGED", "VERIFYING",
    "VERIFIED", "ACTIVATION_PENDING", "RECOVERY_REQUIRED",
    "ROLLBACK_REQUIRED",
}
TRANSITIONS = {
    "APPROVED_RESERVED": {"STAGING", "ABORTED", "RECOVERY_REQUIRED"},
    "STAGING": {"STAGED", "ABORTED", "RECOVERY_REQUIRED"},
    "STAGED": {"VERIFYING", "ABORTED", "RECOVERY_REQUIRED"},
    "VERIFYING": {"VERIFIED", "ABORTED", "RECOVERY_REQUIRED"},
    "VERIFIED": {"ACTIVATION_PENDING", "ABORTED", "RECOVERY_REQUIRED"},
    "ACTIVATION_PENDING": {"ROLLBACK_REQUIRED", "RECOVERY_REQUIRED"},
    "RECOVERY_REQUIRED": {"ROLLBACK_REQUIRED", "ABORTED"},
    "ROLLBACK_REQUIRED": set(),
    "ABORTED": set(),
}


class JournalError(ValueError):
    pass


def _database(path: str | Path) -> tuple[sqlite3.Connection, Path]:
    target = Path(path).expanduser()
    if not target.is_absolute() or len(str(target).encode("utf-8")) > MAX_DB_PATH_BYTES:
        raise JournalError("Journal path must be absolute and bounded.")
    if target.is_symlink():
        raise JournalError("Journal database may not be a symbolic link.")
    parent = target.parent
    if not parent.is_dir() or parent.is_symlink():
        raise JournalError("Journal parent must be an existing non-symlink directory.")
    if target.exists() and not target.is_file():
        raise JournalError("Journal path must be a regular file.")
    if target.exists() and target.stat().st_mode & 0o022:
        raise JournalError("Journal database may not be group/world writable.")
    connection = sqlite3.connect(str(target), timeout=10, isolation_level=None)
    os.chmod(target, 0o600)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("PRAGMA journal_mode=WAL")
    _initialize(connection)
    return connection, target


def _initialize(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS journal_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transactions (
            transaction_id TEXT PRIMARY KEY,
            plan_sha256 TEXT NOT NULL,
            component_id TEXT NOT NULL,
            version TEXT NOT NULL,
            approval_id TEXT NOT NULL UNIQUE,
            nonce TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS consumed_approvals (
            nonce TEXT PRIMARY KEY,
            approval_id TEXT NOT NULL UNIQUE,
            plan_sha256 TEXT NOT NULL,
            transaction_id TEXT NOT NULL UNIQUE REFERENCES transactions(transaction_id),
            consumed_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transaction_receipts (
            transaction_id TEXT PRIMARY KEY REFERENCES transactions(transaction_id),
            staging_path TEXT NOT NULL,
            inventory_json TEXT NOT NULL,
            inventory_sha256 TEXT NOT NULL,
            recorded_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS transactions_state_idx ON transactions(state);
    """)
    row = db.execute("SELECT value FROM journal_meta WHERE key='schema_version'").fetchone()
    if row is None:
        db.execute("INSERT INTO journal_meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    elif row[0] != str(SCHEMA_VERSION):
        raise JournalError("Unsupported transaction journal schema version.")


def reserve_approved_transaction(*, plan: dict, approval_path: str | Path,
                                 trust_store_path: str | Path,
                                 journal_path: str | Path, now: int | None = None) -> dict:
    """Verify approval and atomically consume its nonce into one durable transaction."""
    try:
        plan_digest = _canonical_plan_digest(plan)
        verified = verify_component_approval(
            plan, approval_path, trust_store_path, now=now)
    except (ApprovalError, OSError, ValueError) as exc:
        raise JournalError("Component approval verification failed.") from exc
    if verified.get("approval_signature_verified") is not True:
        raise JournalError("Approval verifier did not return a verified signature.")
    if verified.get("plan_sha256") != plan_digest:
        raise JournalError("Verified approval is bound to a different plan.")
    if verified.get("nonce_consumed") is not False or verified.get("permissions_granted") is not False:
        raise JournalError("Approval verifier returned an invalid authorization state.")

    transaction_id = str(uuid.uuid4())
    timestamp = int(time.time()) if now is None else now
    db, _ = _database(journal_path)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO transactions
            (transaction_id,plan_sha256,component_id,version,approval_id,nonce,state,created_at,updated_at)
            VALUES(?,?,?,?,?,?, 'APPROVED_RESERVED',?,?)""",
            (transaction_id, plan_digest, plan["component_id"], plan["version"],
             verified["approval_id"], verified["nonce"], timestamp, timestamp))
        db.execute(
            """INSERT INTO consumed_approvals
            (nonce,approval_id,plan_sha256,transaction_id,consumed_at)
            VALUES(?,?,?,?,?)""",
            (verified["nonce"], verified["approval_id"], plan_digest, transaction_id, timestamp))
        db.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        db.execute("ROLLBACK")
        raise JournalError("Approval nonce or approval ID has already been consumed.") from exc
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()
    return {
        "status": "APPROVAL_RESERVED",
        "transaction_id": transaction_id,
        "plan_sha256": plan_digest,
        "approval_id": verified["approval_id"],
        "nonce_consumed": True,
        "permissions_granted": False,
        "install_permitted": False,
        "filesystem_modified": False,
    }


def transition_transaction(*, journal_path: str | Path, transaction_id: str,
                            target_state: str, now: int | None = None) -> dict:
    if not isinstance(transaction_id, str) or len(transaction_id) != 36:
        raise JournalError("Invalid transaction ID.")
    if target_state not in TRANSITIONS:
        raise JournalError("Unknown transaction state.")
    timestamp = int(time.time()) if now is None else now
    db, _ = _database(journal_path)
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM transactions WHERE transaction_id=?", (transaction_id,)
        ).fetchone()
        if row is None:
            raise JournalError("Transaction does not exist.")
        previous = row[0]
        if target_state not in TRANSITIONS.get(previous, set()):
            raise JournalError("Invalid transaction transition: " + previous + " -> " + target_state)
        db.execute(
            "UPDATE transactions SET state=?,updated_at=? WHERE transaction_id=?",
            (target_state, timestamp, transaction_id))
        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        db.close()
    return {
        "transaction_id": transaction_id,
        "previous_state": previous,
        "state": target_state,
        "permissions_granted": False,
        "activation_performed": False,
    }



def record_stage_receipt(*, journal_path: str | Path, transaction_id: str,
                         plan_sha256: str, inventory: dict,
                         now: int | None = None) -> dict:
    if not isinstance(inventory, dict) or inventory.get("status") != "STAGED_NOT_INSTALLED":
        raise JournalError("Only a non-installed staging inventory can be recorded.")
    if inventory.get("plan_sha256") != plan_sha256:
        raise JournalError("Staging receipt is bound to a different plan.")
    if (inventory.get("permissions_granted") is not False or
            inventory.get("activation_performed") is not False or
            inventory.get("install_permitted") is not False):
        raise JournalError("Staging receipt contains an invalid authorization state.")
    staging_path = inventory.get("staging_path")
    if not isinstance(staging_path, str) or not Path(staging_path).is_absolute():
        raise JournalError("Staging receipt path must be absolute.")
    inventory_body = dict(inventory)
    embedded_digest = inventory_body.pop("inventory_sha256", None)
    inventory_canonical = json.dumps(inventory_body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if embedded_digest != hashlib.sha256(inventory_canonical.encode("utf-8")).hexdigest():
        raise JournalError("Staging inventory digest is invalid.")
    canonical = json.dumps(inventory, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    timestamp = int(time.time()) if now is None else now
    db, _ = _database(journal_path)
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT state,plan_sha256 FROM transactions WHERE transaction_id=?",
                         (transaction_id,)).fetchone()
        if row is None or row[0] not in {"STAGING", "STAGED"}:
            raise JournalError("Transaction is not in a staging state.")
        if row[1] != plan_sha256:
            raise JournalError("Transaction plan digest mismatch.")
        db.execute("INSERT INTO transaction_receipts(transaction_id,staging_path,inventory_json,inventory_sha256,recorded_at) VALUES(?,?,?,?,?)",
                   (transaction_id, staging_path, canonical, digest, timestamp))
        db.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        if db.in_transaction: db.execute("ROLLBACK")
        raise JournalError("A staging receipt already exists for this transaction.") from exc
    except Exception:
        if db.in_transaction: db.execute("ROLLBACK")
        raise
    finally:
        db.close()
    return {"transaction_id": transaction_id, "staging_path": staging_path,
            "inventory_sha256": digest, "receipt_persisted": True}

def load_stage_receipt(*, journal_path: str | Path, transaction_id: str) -> dict | None:
    db, _ = _database(journal_path)
    try:
        row = db.execute("SELECT staging_path,inventory_json,inventory_sha256,recorded_at FROM transaction_receipts WHERE transaction_id=?",
                         (transaction_id,)).fetchone()
    finally:
        db.close()
    if row is None: return None
    staging_path, raw, expected, recorded_at = row
    if hashlib.sha256(raw.encode("utf-8")).hexdigest() != expected:
        raise JournalError("Persisted staging receipt digest mismatch.")
    inventory = json.loads(raw)
    inventory_body = dict(inventory)
    embedded_digest = inventory_body.pop("inventory_sha256", None)
    inventory_canonical = json.dumps(inventory_body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if embedded_digest != hashlib.sha256(inventory_canonical.encode("utf-8")).hexdigest():
        raise JournalError("Persisted staging inventory digest mismatch.")
    if inventory.get("staging_path") != staging_path:
        raise JournalError("Persisted staging receipt path mismatch.")
    return {"transaction_id": transaction_id, "staging_path": staging_path,
            "inventory": inventory, "inventory_sha256": expected, "recorded_at": recorded_at}


def inspect_recovery(*, journal_path: str | Path) -> list[dict]:
    db, _ = _database(journal_path)
    try:
        rows = db.execute(
            """SELECT transaction_id,plan_sha256,component_id,version,approval_id,
                      state,created_at,updated_at
               FROM transactions WHERE state IN
               ('APPROVED_RESERVED','STAGING','STAGED','VERIFYING','VERIFIED',
                'ACTIVATION_PENDING','RECOVERY_REQUIRED','ROLLBACK_REQUIRED')
               ORDER BY created_at,transaction_id"""
        ).fetchall()
    finally:
        db.close()
    fields = ("transaction_id","plan_sha256","component_id","version",
              "approval_id","state","created_at","updated_at")
    return [dict(zip(fields, row)) for row in rows]



def inspect_transaction_recovery(*, journal_path: str | Path) -> list[dict]:
    pending = inspect_recovery(journal_path=journal_path)
    results = []
    for item in pending:
        receipt = load_stage_receipt(journal_path=journal_path, transaction_id=item["transaction_id"])
        item["staging_receipt"] = receipt
        item["recovery_hint"] = (
            "VERIFY_PERSISTED_STAGING" if receipt is not None else
            "LOCATE_TRANSACTION_STAGING_DIRECTORY" if item["state"] in {"STAGING", "STAGED", "VERIFYING"} else
            "REVIEW_TRANSACTION_STATE"
        )
        results.append(item)
    return results

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect ALPHA component transaction recovery state; never installs or activates.")
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("recover")
    show.add_argument("--journal", required=True)
    args = parser.parse_args()
    try:
        result = inspect_transaction_recovery(journal_path=args.journal)
    except (JournalError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps({"pending_recovery": result}, ensure_ascii=False, indent=2))
    print("Recovery inspection only: no rollback, installation, activation, or permission grant was performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
