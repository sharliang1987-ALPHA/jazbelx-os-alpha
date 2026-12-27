"""Immutable, inactive component artifact store.

Copies a VERIFIED transaction artifact into a content-addressed version store.
It never changes the active pointer, grants capabilities, starts services, or
executes component code.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path, PurePosixPath

from alpha_component_journal import JournalError, _database, load_stage_receipt

HEX64 = re.compile(r"^[0-9a-f]{64}$")
CHUNK_SIZE = 1024 * 1024

class ComponentStoreError(ValueError):
    pass

def _hash_fd(fd: int) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    os.lseek(fd, 0, os.SEEK_SET)
    while True:
        chunk = os.read(fd, CHUNK_SIZE)
        if not chunk:
            break
        size += len(chunk)
        digest.update(chunk)
    os.lseek(fd, 0, os.SEEK_SET)
    return size, digest.hexdigest()

def _open_regular_nofollow(path: Path) -> int:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise ComponentStoreError("Component artifact must be a regular file.")
    return fd

def store_verified_component(*, journal_path: str | Path, transaction_id: str,
                             components_root: str | Path) -> dict:
    """Copy the verified artifact into an immutable inactive version directory."""
    try:
        receipt = load_stage_receipt(journal_path=journal_path, transaction_id=transaction_id)
    except (JournalError, OSError, ValueError) as exc:
        raise ComponentStoreError("Could not load a valid staging receipt.") from exc
    if receipt is None:
        raise ComponentStoreError("Transaction has no persisted staging receipt.")
    db, _ = _database(journal_path)
    try:
        row = db.execute("SELECT state,plan_sha256,component_id,version FROM transactions WHERE transaction_id=?",
                         (transaction_id,)).fetchone()
    finally:
        db.close()
    if row is None or row[0] != "VERIFIED":
        raise ComponentStoreError("Only a VERIFIED transaction can enter the immutable store.")
    _, plan_digest, component_id, version = row
    inventory = receipt["inventory"]
    if inventory.get("plan_sha256") != plan_digest or inventory.get("component_id") != component_id or inventory.get("version") != version:
        raise ComponentStoreError("Receipt does not match the verified transaction.")
    if inventory.get("status") != "STAGED_NOT_INSTALLED" or any(inventory.get(k) is not False for k in ("permissions_granted", "activation_performed", "install_permitted")):
        raise ComponentStoreError("Staged inventory has an invalid authorization state.")
    artifact_hash = inventory.get("artifact_sha256")
    if not isinstance(artifact_hash, str) or not HEX64.fullmatch(artifact_hash):
        raise ComponentStoreError("Artifact digest is invalid.")
    artifact_entries = [entry for entry in inventory.get("entries", [])
                        if isinstance(entry, dict) and entry.get("path") == "payload/component.bin"]
    if len(artifact_entries) != 1 or artifact_entries[0].get("sha256") != artifact_hash:
        raise ComponentStoreError("Artifact does not match its staged inventory entry.")
    expected_artifact_size = artifact_entries[0].get("size")
    if type(expected_artifact_size) is not int or expected_artifact_size <= 0:
        raise ComponentStoreError("Artifact inventory size is invalid.")
    stage = Path(receipt["staging_path"])
    if stage.is_symlink() or not stage.is_dir():
        raise ComponentStoreError("Staging directory is missing or unsafe.")
    source = stage / "payload" / "component.bin"
    if source.is_symlink() or not source.is_file():
        raise ComponentStoreError("Staged component artifact is missing or unsafe.")
    root_arg = Path(components_root).expanduser()
    if not root_arg.is_absolute() or root_arg.is_symlink() or not root_arg.is_dir():
        raise ComponentStoreError("Components root must be an existing absolute non-symlink directory.")
    root = root_arg.resolve(strict=True)
    relative = PurePosixPath(*component_id.split("."), version, artifact_hash)
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise ComponentStoreError("Invalid component store identity.")
    parent = root.joinpath(*relative.parts[:-1])
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    cursor = root
    for part in relative.parts[:-1]:
        cursor = cursor / part
        if cursor.is_symlink() or not cursor.is_dir():
            raise ComponentStoreError("Component store path contains an unsafe directory.")
    target = root.joinpath(*relative.parts)
    lock_path = root / ".alpha-component-store.lock"
    if lock_path.is_symlink():
        raise ComponentStoreError("Component store lock may not be a symbolic link.")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        if target.exists() or target.is_symlink():
            raise ComponentStoreError("Immutable version already exists; refusing overwrite.")
        source_fd = _open_regular_nofollow(source)
        temporary = Path(tempfile.mkdtemp(prefix=".alpha-store-", dir=str(parent)))
        os.chmod(temporary, 0o700)
        temporary_artifact = temporary / "component.bin"
        try:
            source_info = os.fstat(source_fd)
            source_size, source_hash = _hash_fd(source_fd)
            if source_hash != artifact_hash or source_size != expected_artifact_size:
                raise ComponentStoreError("Staged artifact digest or size changed before storage.")
            out_fd = os.open(temporary_artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o500)
            try:
                digest = hashlib.sha256()
                copied = 0
                os.lseek(source_fd, 0, os.SEEK_SET)
                while True:
                    chunk = os.read(source_fd, CHUNK_SIZE)
                    if not chunk:
                        break
                    view = memoryview(chunk)
                    while view:
                        written = os.write(out_fd, view)
                        if written <= 0:
                            raise ComponentStoreError("Short write while storing component artifact.")
                        view = view[written:]
                    copied += len(chunk)
                    digest.update(chunk)
                os.fsync(out_fd)
            finally:
                os.close(out_fd)
            if copied != source_size or digest.hexdigest() != artifact_hash:
                raise ComponentStoreError("Stored artifact failed post-copy digest verification.")
            os.chmod(temporary_artifact, 0o444)
            receipt_data = {
                "schema_version": 1, "status": "STORED_INACTIVE",
                "transaction_id": transaction_id, "component_id": component_id,
                "version": version, "plan_sha256": plan_digest,
                "artifact_sha256": artifact_hash, "artifact_size": copied,
                "permissions_granted": False, "activation_performed": False,
            }
            raw = json.dumps(receipt_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
            receipt_data["store_receipt_sha256"] = hashlib.sha256(raw).hexdigest()
            receipt_file = temporary / "store-receipt.json"
            fd = os.open(receipt_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o400)
            try:
                os.write(fd, json.dumps(receipt_data, sort_keys=True, separators=(",", ":")).encode("utf-8"))
                os.fsync(fd)
            finally:
                os.close(fd)
            dir_fd = os.open(temporary, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
            os.rename(temporary, target)
            parent_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(parent_fd)
            finally:
                os.close(parent_fd)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        finally:
            os.close(source_fd)
    finally:
        os.close(lock_fd)
    return {
        "status": "STORED_INACTIVE", "transaction_id": transaction_id,
        "component_id": component_id, "version": version,
        "artifact_sha256": artifact_hash, "stored_path": str(target),
        "permissions_granted": False, "activation_performed": False,
    }
