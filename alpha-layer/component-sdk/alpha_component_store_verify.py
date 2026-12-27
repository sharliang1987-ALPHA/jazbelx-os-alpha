"""Read-only verification of an immutable inactive component store entry.

This verifier never changes the active pointer, lifecycle ledger, permissions,
or service state and never executes stored code.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from alpha_component_journal import JournalError, _database

HEX64 = re.compile(r"^[0-9a-f]{64}$")
MAX_RECEIPT_BYTES = 64 * 1024


class StoreVerificationError(ValueError):
    pass


def _read_regular(path: Path, *, maximum: int) -> bytes:
    if path.is_symlink():
        raise StoreVerificationError("Store metadata may not be a symbolic link.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise StoreVerificationError("Store metadata is not a bounded regular file.")
        chunks = []
        remaining = maximum + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) > maximum:
            raise StoreVerificationError("Store metadata exceeds its size limit.")
        return raw
    finally:
        os.close(fd)


def verify_stored_component(*, journal_path: str | Path, transaction_id: str,
                            components_root: str | Path) -> dict:
    """Verify stored receipt, transaction binding and artifact bytes read-only."""
    db, _ = _database(journal_path)
    try:
        row = db.execute(
            "SELECT state,plan_sha256,component_id,version FROM transactions WHERE transaction_id=?",
            (transaction_id,),
        ).fetchone()
    finally:
        db.close()
    if row is None or row[0] != "VERIFIED":
        raise StoreVerificationError("Only a VERIFIED transaction may be verified in the inactive store.")
    _, plan_digest, component_id, version = row
    if not isinstance(component_id, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", component_id):
        raise StoreVerificationError("Component identity is invalid.")
    if not isinstance(version, str) or not version or len(version) > 128 or "/" in version or "\\" in version or version in {".", ".."}:
        raise StoreVerificationError("Component version is invalid.")
    root_arg = Path(components_root).expanduser()
    if not root_arg.is_absolute() or root_arg.is_symlink() or not root_arg.is_dir():
        raise StoreVerificationError("Components root must be an existing absolute non-symlink directory.")
    root = root_arg.resolve(strict=True)
    component_dir = root.joinpath(*component_id.split("."), version)
    if component_dir.is_symlink() or not component_dir.is_dir():
        raise StoreVerificationError("Stored component version directory is missing or unsafe.")
    for parent in [root, *component_dir.parents]:
        if parent != root and root not in parent.parents:
            raise StoreVerificationError("Stored component path escapes the configured root.")
        if parent.is_symlink():
            raise StoreVerificationError("Stored component path contains a symbolic link.")
    candidates = [p for p in component_dir.iterdir() if p.is_dir() and not p.is_symlink()]
    matches = []
    for directory in candidates:
        digest = directory.name
        if not HEX64.fullmatch(digest):
            continue
        receipt_path = directory / "store-receipt.json"
        artifact_path = directory / "component.bin"
        receipt_raw = _read_regular(receipt_path, maximum=MAX_RECEIPT_BYTES)
        try:
            receipt = json.loads(receipt_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StoreVerificationError("Stored component receipt is invalid JSON.") from exc
        if not isinstance(receipt, dict):
            raise StoreVerificationError("Stored component receipt must be an object.")
        expected_fields = {
            "schema_version", "status", "transaction_id", "component_id", "version",
            "plan_sha256", "artifact_sha256", "artifact_size",
            "permissions_granted", "activation_performed", "store_receipt_sha256",
        }
        if set(receipt) != expected_fields:
            raise StoreVerificationError("Stored component receipt schema is invalid.")
        receipt_body = dict(receipt)
        receipt_digest = receipt_body.pop("store_receipt_sha256")
        canonical = json.dumps(receipt_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if not isinstance(receipt_digest, str) or hashlib.sha256(canonical).hexdigest() != receipt_digest:
            raise StoreVerificationError("Stored component receipt digest is invalid.")
        if (receipt["schema_version"] != 1 or receipt["status"] != "STORED_INACTIVE" or
                receipt["transaction_id"] != transaction_id or receipt["component_id"] != component_id or
                receipt["version"] != version or receipt["plan_sha256"] != plan_digest or
                receipt["artifact_sha256"] != digest or receipt["permissions_granted"] is not False or
                receipt["activation_performed"] is not False):
            raise StoreVerificationError("Stored receipt does not match the requested transaction.")
        if type(receipt["artifact_size"]) is not int or receipt["artifact_size"] <= 0:
            raise StoreVerificationError("Stored artifact size is invalid.")
        if artifact_path.is_symlink():
            raise StoreVerificationError("Stored artifact may not be a symbolic link.")
        fd = os.open(artifact_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o222:
                raise StoreVerificationError("Stored artifact must be a read-only regular file.")
            actual_size = 0
            hasher = hashlib.sha256()
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                actual_size += len(chunk)
                hasher.update(chunk)
        finally:
            os.close(fd)
        if actual_size != receipt["artifact_size"] or hasher.hexdigest() != digest:
            raise StoreVerificationError("Stored artifact failed independent integrity verification.")
        matches.append({
            "status": "STORED_INACTIVE_VERIFIED",
            "transaction_id": transaction_id,
            "component_id": component_id,
            "version": version,
            "artifact_sha256": digest,
            "artifact_size": actual_size,
            "stored_path": str(directory),
            "permissions_granted": False,
            "activation_performed": False,
        })
    if len(matches) != 1:
        raise StoreVerificationError("Expected exactly one matching immutable stored version.")
    return matches[0]
