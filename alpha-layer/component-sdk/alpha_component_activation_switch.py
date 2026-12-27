"""Recoverable active-pointer switch for a durably reserved component activation.

SQLite and the filesystem are not one atomic resource. This module uses a
durable PREPARED journal row, a per-pointer advisory lock, atomic replace and
reconciliation so an interrupted switch can be recognized without guessing.
It never starts services, grants capabilities or executes component code.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import time
from pathlib import Path

from alpha_component_journal import _database


class ActivationSwitchError(ValueError):
    pass


def _canonical(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _safe_directory(path: Path) -> Path:
    if not path.is_absolute():
        raise ActivationSwitchError("Pointer parent must be absolute.")
    cursor = Path(path.anchor)
    for part in path.parts[1:]:
        cursor = cursor / part
        if cursor.is_symlink() or not cursor.is_dir():
            raise ActivationSwitchError("Pointer path contains a missing or symbolic-link directory.")
    info = cursor.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022:
        raise ActivationSwitchError("Pointer directory must be a protected directory.")
    return cursor


def _read_pointer(path: Path) -> tuple[bytes | None, str | None]:
    if path.is_symlink():
        raise ActivationSwitchError("Active pointer may not be a symbolic link.")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    except FileNotFoundError:
        return None, None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 or info.st_mode & 0o022:
            raise ActivationSwitchError("Active pointer is not a protected bounded regular file.")
        chunks, total = [], 0
        while True:
            part = os.read(fd, 65536)
            if not part:
                break
            total += len(part)
            if total > 64 * 1024:
                raise ActivationSwitchError("Active pointer exceeds size limit.")
            chunks.append(part)
        raw = b"".join(chunks)
        return raw, hashlib.sha256(raw).hexdigest()
    finally:
        os.close(fd)


def _verify_stored_artifact(root: Path, component_id: str, version: str, digest: str,\n                            transaction_id: str, plan_sha256: str) -> Path:
    if root.is_symlink() or not root.is_dir() or not root.is_absolute():
        raise ActivationSwitchError("Component store root must be an existing absolute non-symlink directory.")
    root = root.resolve(strict=True)
    parts = component_id.split(".") + [version, digest]
    cursor = root
    for part in parts:
        if part in {"", ".", ".."} or "/" in part or "\\" in part:
            raise ActivationSwitchError("Unsafe component-store path segment.")
        cursor = cursor / part
        if cursor.is_symlink() or not cursor.is_dir():
            raise ActivationSwitchError("Stored component directory is missing or unsafe.")
    artifact = cursor / "component.bin"
    if artifact.is_symlink():
        raise ActivationSwitchError("Stored artifact may not be a symbolic link.")
    fd = os.open(artifact, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o222:
            raise ActivationSwitchError("Stored artifact must be a read-only regular file.")
        hasher = hashlib.sha256()
        while True:
            part = os.read(fd, 1024 * 1024)
            if not part:
                break
            hasher.update(part)
        if hasher.hexdigest() != digest:
            raise ActivationSwitchError("Stored artifact digest no longer matches the activation record.")
    finally:
        os.close(fd)
    artifact_size = info.st_size\n    receipt = cursor / "store-receipt.json"
    if receipt.is_symlink():
        raise ActivationSwitchError("Store receipt may not be a symbolic link.")
    receipt_fd = os.open(receipt, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        receipt_info = os.fstat(receipt_fd)
        if not stat.S_ISREG(receipt_info.st_mode) or receipt_info.st_size > 64 * 1024:
            raise ActivationSwitchError("Store receipt is invalid.")
        raw = os.read(receipt_fd, 64 * 1024 + 1)
    finally:
        os.close(receipt_fd)
    if len(raw) > 64 * 1024:
        raise ActivationSwitchError("Store receipt exceeds size limit.")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationSwitchError("Store receipt is invalid JSON.") from exc
    expected = {"schema_version", "status", "transaction_id", "component_id", "version",
                "plan_sha256", "artifact_sha256", "artifact_size", "permissions_granted",
                "activation_performed", "store_receipt_sha256"}
    if not isinstance(value, dict) or set(value) != expected:
        raise ActivationSwitchError("Store receipt schema is invalid.")
    receipt_digest = value.pop("store_receipt_sha256")
    if hashlib.sha256(_canonical(value)).hexdigest() != receipt_digest:
        raise ActivationSwitchError("Store receipt digest mismatch.")
    if (value["schema_version"] != 1 or value["status"] != "STORED_INACTIVE" or
            value["component_id"] != component_id or value["version"] != version or
            value["artifact_sha256"] != digest or value["transaction_id"] != transaction_id or\n            value["plan_sha256"] != plan_sha256 or value["artifact_size"] != artifact_size or\n            value["permissions_granted"] is not False or
            value["activation_performed"] is not False):
        raise ActivationSwitchError("Store receipt does not authorize this artifact identity.")
    return artifact


def _mark_recovery(db: sqlite3.Connection, operation_id: str, transaction_id: str, now: int) -> None:
    db.execute("UPDATE activation_operations SET state='RECOVERY_REQUIRED',updated_at=? WHERE operation_id=? AND state IN ('PREPARED','POINTER_SWITCHED','RECOVERY_REQUIRED')",
               (now, operation_id))
    db.execute("UPDATE transactions SET state='RECOVERY_REQUIRED',updated_at=? WHERE transaction_id=? AND state='ACTIVATION_PENDING'",
               (now, transaction_id))


def switch_active_component(*, operation_id: str, journal_path: str | Path,
                            components_root: str | Path, now: int | None = None) -> dict:
    timestamp = int(time.time()) if now is None else now
    db, _ = _database(journal_path)
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""
            SELECT transaction_id,component_id,version,artifact_sha256,pointer_path,
                   expected_generation,expected_pointer_sha256,target_pointer_json,
                   target_pointer_sha256,approval_expires_at,state
            FROM activation_operations WHERE operation_id=?
        """, (operation_id,)).fetchone()
        if row is None:
            raise ActivationSwitchError("Activation operation does not exist.")
        (transaction_id, component_id, version, artifact_digest, pointer_text,
         expected_generation, expected_pointer_digest, target_json, target_digest,
         expires_at, state) = row
        tx_row = db.execute("SELECT plan_sha256,state FROM transactions WHERE transaction_id=?",\n                            (transaction_id,)).fetchone()\n        if tx_row is None or tx_row[1] not in {"ACTIVATION_PENDING", "RECOVERY_REQUIRED"}:\n            raise ActivationSwitchError("Install transaction is not pending activation.")\n        plan_digest = tx_row[0]\n        if state not in {"PREPARED", "POINTER_SWITCHED"}:
            raise ActivationSwitchError("Activation operation is not switchable.")
        if timestamp >= expires_at and state == "PREPARED":
            raise ActivationSwitchError("Activation approval expired before pointer switch.")
        target = json.loads(target_json)
        if hashlib.sha256(_canonical(target)).hexdigest() != target_digest:
            raise ActivationSwitchError("Persisted target pointer digest mismatch.")
        if (target.get("component_id") != component_id or target.get("version") != version or
                target.get("artifact_sha256") != artifact_digest or
                target.get("generation") != expected_generation + 1):
            raise ActivationSwitchError("Persisted target pointer identity mismatch.")
        pointer = Path(pointer_text)
        if not pointer.is_absolute() or pointer.name in {"", ".", ".."}:
            raise ActivationSwitchError("Active pointer path is invalid.")
        parent = _safe_directory(pointer.parent)
        lock_path = parent / ("." + pointer.name + ".alpha-activation.lock")
        if lock_path.is_symlink():
            raise ActivationSwitchError("Activation lock may not be a symbolic link.")
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            os.fchmod(lock_fd, 0o600)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            _verify_stored_artifact(Path(components_root), component_id, version, artifact_digest, transaction_id, plan_digest)
            current_raw, current_digest = _read_pointer(pointer)
            target_raw = _canonical(target)
            target_raw_digest = hashlib.sha256(target_raw).hexdigest()
            if target_raw_digest != target_digest:
                raise ActivationSwitchError("Target pointer canonical digest mismatch.")
            if current_digest == target_digest and current_raw == target_raw:
                db.execute("UPDATE activation_operations SET state='POINTER_SWITCHED',updated_at=? WHERE operation_id=?",
                           (timestamp, operation_id))
                db.execute("UPDATE transactions SET state='ACTIVATION_PENDING',updated_at=? WHERE transaction_id=? AND state IN ('ACTIVATION_PENDING','RECOVERY_REQUIRED')",
                           (timestamp, transaction_id))
                db.execute("COMMIT")
                return {"status": "POINTER_SWITCHED_RECONCILED", "operation_id": operation_id,
                        "active_pointer_changed": False, "pointer_matches_authorized_target": True,
                        "permissions_granted": False, "service_started": False, "code_executed": False}
            if state == "POINTER_SWITCHED":
                raise ActivationSwitchError("Journal says pointer switched but current pointer differs.")
            current = None
            if current_raw is not None:
                try:
                    current = json.loads(current_raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ActivationSwitchError("Current active pointer is invalid JSON.") from exc
                if not isinstance(current, dict) or current.get("generation") != expected_generation:
                    raise ActivationSwitchError("Current pointer generation changed.")
            elif expected_generation != 0:
                raise ActivationSwitchError("Expected an existing active pointer.")
            if current_digest != expected_pointer_digest:
                raise ActivationSwitchError("Current active pointer digest changed (CAS conflict).")
            artifact = _verify_stored_artifact(Path(components_root), component_id, version, artifact_digest)
            del artifact
            fd, temp_name = tempfile.mkstemp(prefix="." + pointer.name + ".alpha-new-", dir=str(parent))
            temp_path = Path(temp_name)
            try:
                os.fchmod(fd, 0o600)
                view = memoryview(target_raw)
                while view:
                    written = os.write(fd, view)
                    if written <= 0:
                        raise ActivationSwitchError("Short write while preparing active pointer.")
                    view = view[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
            try:
                latest_raw, latest_digest = _read_pointer(pointer)
                if latest_digest != expected_pointer_digest:
                    raise ActivationSwitchError("Active pointer changed during switch preparation.")
                os.replace(temp_path, pointer)
                parent_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(parent_fd)
                finally:
                    os.close(parent_fd)
            finally:
                if temp_path.exists():
                    temp_path.unlink()
            db.execute("UPDATE activation_operations SET state='POINTER_SWITCHED',updated_at=? WHERE operation_id=? AND state='PREPARED'",
                       (timestamp, operation_id))
            if db.execute("SELECT changes()").fetchone()[0] != 1:
                raise ActivationSwitchError("Activation operation state changed concurrently.")
            db.execute("COMMIT")
        finally:
            os.close(lock_fd)
    except Exception as exc:
        if db.in_transaction:
            try:
                db.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        try:
            db.execute("BEGIN IMMEDIATE")
            _mark_recovery(db, operation_id, transaction_id if "transaction_id" in locals() else "", timestamp)
            db.execute("COMMIT")
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
        if isinstance(exc, ActivationSwitchError):
            raise
        raise ActivationSwitchError("Activation switch failed; recovery state was recorded when possible.") from exc
    finally:
        db.close()
    return {"status": "POINTER_SWITCHED", "operation_id": operation_id,
            "active_pointer_changed": True, "permissions_granted": False,
            "service_started": False, "code_executed": False}


def reconcile_activation(*, operation_id: str, journal_path: str | Path,
                         components_root: str | Path, now: int | None = None) -> dict:
    """Idempotently reconcile PREPARED/RECOVERY_REQUIRED state with the pointer."""
    db, _ = _database(journal_path)
    try:
        row = db.execute("SELECT state FROM activation_operations WHERE operation_id=?", (operation_id,)).fetchone()
    finally:
        db.close()
    if row is None:
        raise ActivationSwitchError("Activation operation does not exist.")
    if row[0] == "RECOVERY_REQUIRED":
        db, _ = _database(journal_path)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE activation_operations SET state='PREPARED',updated_at=? WHERE operation_id=? AND state='RECOVERY_REQUIRED'",
                       (int(time.time()) if now is None else now, operation_id))
            db.execute("UPDATE transactions SET state='ACTIVATION_PENDING',updated_at=? WHERE transaction_id=(SELECT transaction_id FROM activation_operations WHERE operation_id=?) AND state='RECOVERY_REQUIRED'",
                       (int(time.time()) if now is None else now, operation_id))
            db.execute("COMMIT")
        finally:
            db.close()
    return switch_active_component(operation_id=operation_id, journal_path=journal_path,
                                    components_root=components_root, now=now)
