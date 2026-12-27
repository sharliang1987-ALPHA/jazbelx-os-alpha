"""Orchestrate approval reservation, safe staging and independent verification.

This orchestrator stops at VERIFIED. It never promotes into the installed
components tree, grants capabilities, activates services or executes payloads.
"""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path, PurePosixPath

from alpha_component_journal import (
    JournalError,
    reserve_approved_transaction,
    record_stage_receipt,
    transition_transaction,
)
from alpha_component_stage import StageError, stage_verified_package


class TransactionError(RuntimeError):
    pass


def _verify_stage_inventory(inventory: dict) -> dict:
    if inventory.get("status") != "STAGED_NOT_INSTALLED":
        raise TransactionError("Staging result is not in STAGED_NOT_INSTALLED state.")
    if inventory.get("permissions_granted") is not False:
        raise TransactionError("Staging result claims permissions were granted.")
    if inventory.get("activation_performed") is not False:
        raise TransactionError("Staging result claims activation was performed.")
    if inventory.get("install_permitted") is not False:
        raise TransactionError("Staging result claims installation is permitted.")
    root = Path(inventory.get("staging_path", ""))
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise TransactionError("Staging directory is missing or unsafe.")
    root = root.resolve(strict=True)
    entries = inventory.get("entries")
    if not isinstance(entries, list) or not entries or len(entries) > 10_004:
        raise TransactionError("Staging inventory entry list is invalid.")
    seen = set()
    total = 0
    verified = []
    for item in entries:
        if not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}:
            raise TransactionError("Malformed staging inventory entry.")
        name, size, expected = item["path"], item["size"], item["sha256"]
        if (not isinstance(name, str) or not name or
                PurePosixPath(name).is_absolute() or
                PurePosixPath(name).as_posix() != name or
                any(part in {"", ".", ".."} for part in PurePosixPath(name).parts)):
            raise TransactionError("Unsafe path in staging inventory.")
        if name in seen:
            raise TransactionError("Duplicate path in staging inventory.")
        seen.add(name)
        if type(size) is not int or size < 0 or not isinstance(expected, str) or len(expected) != 64:
            raise TransactionError("Invalid size or digest in staging inventory.")
        target = root.joinpath(*PurePosixPath(name).parts)
        current = root
        for part in PurePosixPath(name).parts:
            current = current / part
            if current.is_symlink():
                raise TransactionError("Symlink found in staged component.")
        if not target.is_file():
            raise TransactionError("Staged entry is missing or not a regular file.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise TransactionError("Staged entry is not a regular file.")
            digest = hashlib.sha256()
            actual_size = 0
            with os.fdopen(fd, "rb", closefd=False) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    actual_size += len(chunk)
                    digest.update(chunk)
            if actual_size != size or digest.hexdigest() != expected:
                raise TransactionError("Staged entry changed after initial verification.")
        finally:
            os.close(fd)
        total += size
        verified.append({"path": name, "size": size, "sha256": expected})
    if total != inventory.get("total_bytes"):
        raise TransactionError("Staging inventory total does not match its entries.")
    if len(seen) != inventory.get("entry_count"):
        raise TransactionError("Staging inventory count does not match its entries.")
    artifact = root / "payload" / "component.bin"
    if artifact.is_symlink() or not artifact.is_file():
        raise TransactionError("Staged component artifact is missing.")
    artifact_digest = hashlib.sha256()
    with artifact.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            artifact_digest.update(chunk)
    artifact_hash = artifact_digest.hexdigest()
    if artifact_hash != inventory.get("artifact_sha256"):
        raise TransactionError("Staged component artifact digest changed.")
    return {
        "entry_count": len(verified),
        "total_bytes": total,
        "entries": verified,
        "artifact_sha256": artifact_hash,
    }


def prepare_component_transaction(*, package_path, plan, approval_path,
                                   trust_store_path, journal_path,
                                   staging_root, now=None) -> dict:
    """Reserve approval, stage package, then independently verify staged bytes."""
    reservation = reserve_approved_transaction(
        plan=plan,
        approval_path=approval_path,
        trust_store_path=trust_store_path,
        journal_path=journal_path,
        now=now,
    )
    transaction_id = reservation["transaction_id"]
    state = "APPROVED_RESERVED"
    try:
        transition_transaction(
            journal_path=journal_path,
            transaction_id=transaction_id,
            target_state="STAGING",
            now=now,
        )
        state = "STAGING"
        inventory = stage_verified_package(
            package_path=package_path,
            plan=plan,
            staging_root=staging_root,
            transaction_id=transaction_id,
        )
        record_stage_receipt(
            journal_path=journal_path,
            transaction_id=transaction_id,
            plan_sha256=reservation["plan_sha256"],
            inventory=inventory,
            now=now,
        )
        transition_transaction(
            journal_path=journal_path,
            transaction_id=transaction_id,
            target_state="STAGED",
            now=now,
        )
        state = "STAGED"
        transition_transaction(
            journal_path=journal_path,
            transaction_id=transaction_id,
            target_state="VERIFYING",
            now=now,
        )
        state = "VERIFYING"
        verified = _verify_stage_inventory(inventory)
        transition_transaction(
            journal_path=journal_path,
            transaction_id=transaction_id,
            target_state="VERIFIED",
            now=now,
        )
        state = "VERIFIED"
        return {
            "status": "COMPONENT_PREPARED_NOT_INSTALLED",
            "transaction_id": transaction_id,
            "plan_sha256": reservation["plan_sha256"],
            "approval_id": reservation["approval_id"],
            "journal_state": state,
            "staging_path": inventory["staging_path"],
            "staging_inventory": verified,
            "nonce_consumed": True,
            "permissions_granted": False,
            "install_permitted": False,
            "activation_performed": False,
            "filesystem_modified": True,
        }
    except Exception as exc:
        target_state = "ABORTED" if state in {"APPROVED_RESERVED", "STAGING"} else "RECOVERY_REQUIRED"
        try:
            transition_transaction(
                journal_path=journal_path,
                transaction_id=transaction_id,
                target_state=target_state,
                now=now,
            )
        except (JournalError, OSError):
            target_state = "RECOVERY_REQUIRED"
        raise TransactionError(
            "Component preparation failed; transaction "
            + transaction_id + " requires state " + target_state
            + ". Approval remains consumed; no component was installed or activated."
        ) from exc
