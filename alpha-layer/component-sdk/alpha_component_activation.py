"""Read-only active-component manager and CAS activation planner.

This module validates an immutable stored component and computes an activation
intent. It never writes the active pointer, consumes approval, grants
capabilities, starts services, or executes component code.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from alpha_component_journal import _database
from alpha_component_store_verify import (
    StoreVerificationError,
    verify_stored_component,
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")
MAX_POINTER_BYTES = 64 * 1024


class ActivationPlanError(ValueError):
    pass


def _read_pointer(path: Path) -> tuple[dict | None, str | None]:
    if path.is_symlink():
        raise ActivationPlanError("Active pointer may not be a symbolic link.")
    if not path.exists():
        return None, None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(path, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_POINTER_BYTES:
            raise ActivationPlanError("Active pointer must be a bounded regular file.")
        if info.st_mode & 0o022:
            raise ActivationPlanError("Active pointer may not be group/world writable.")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_POINTER_BYTES:
                raise ActivationPlanError("Active pointer exceeds its size limit.")
            chunks.append(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ActivationPlanError("Active pointer is invalid JSON.") from exc
    expected = {"schema_version", "component_id", "version", "artifact_sha256", "generation"}
    if not isinstance(value, dict) or set(value) != expected:
        raise ActivationPlanError("Active pointer schema is invalid.")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ActivationPlanError("Unsupported active pointer schema.")
    if not isinstance(value["component_id"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", value["component_id"]):
        raise ActivationPlanError("Active pointer component identity is invalid.")
    if not isinstance(value["version"], str) or not value["version"] or len(value["version"]) > 128 or "/" in value["version"] or "\\" in value["version"]:
        raise ActivationPlanError("Active pointer version is invalid.")
    if not isinstance(value["artifact_sha256"], str) or not HEX64.fullmatch(value["artifact_sha256"]):
        raise ActivationPlanError("Active pointer digest is invalid.")
    if type(value["generation"]) is not int or value["generation"] < 1:
        raise ActivationPlanError("Active pointer generation is invalid.")
    return value, hashlib.sha256(raw).hexdigest()


def prepare_activation_plan(*, journal_path: str | Path, transaction_id: str,
                            components_root: str | Path,
                            active_pointer_path: str | Path) -> dict:
    """Verify stored bytes and prepare, but do not perform, a CAS activation."""
    verified = verify_stored_component(
        journal_path=journal_path,
        transaction_id=transaction_id,
        components_root=components_root,
    )
    db, _ = _database(journal_path)
    try:
        row = db.execute(
            "SELECT state,plan_sha256,component_id,version FROM transactions WHERE transaction_id=?",
            (transaction_id,),
        ).fetchone()
    finally:
        db.close()
    if row is None or row[0] != "VERIFIED":
        raise ActivationPlanError("Transaction must remain VERIFIED before activation review.")
    _, plan_digest, component_id, version = row
    if verified["component_id"] != component_id or verified["version"] != version:
        raise ActivationPlanError("Verified stored artifact identity differs from the journal.")
    pointer = Path(active_pointer_path).expanduser()
    if not pointer.is_absolute() or not pointer.parent.is_dir():
        raise ActivationPlanError("Active pointer parent must be an existing absolute directory.")
    cursor = Path(pointer.anchor)
    for part in pointer.parent.parts[1:]:
        cursor = cursor / part
        if cursor.is_symlink() or not cursor.is_dir():
            raise ActivationPlanError("Active pointer parent chain contains a missing or symbolic-link directory.")
    current, pointer_digest = _read_pointer(pointer)
    if current is not None and current["component_id"] != component_id:
        raise ActivationPlanError("Active pointer belongs to a different component.")
    generation = 0 if current is None else current["generation"]
    if generation >= (2**63 - 1):
        raise ActivationPlanError("Active pointer generation is exhausted.")
    target = {
        "schema_version": 1,
        "component_id": component_id,
        "version": version,
        "artifact_sha256": verified["artifact_sha256"],
        "generation": generation + 1,
    }
    canonical = json.dumps(target, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    intent = {
        "schema_version": 1,
        "status": "ACTIVATION_REVIEW_REQUIRED",
        "transaction_id": transaction_id,
        "plan_sha256": plan_digest,
        "component_id": component_id,
        "version": version,
        "artifact_sha256": verified["artifact_sha256"],
        "stored_path": verified["stored_path"],
        "active_pointer_path": str(pointer),
        "expected_active_generation": generation,
        "expected_active_pointer_sha256": pointer_digest,
        "target_pointer": target,
        "target_pointer_sha256": hashlib.sha256(canonical).hexdigest(),
        "activation_authorization_required": True,
        "activation_performed": False,
        "permissions_granted": False,
        "service_started": False,
        "code_executed": False,
    }
    digest = hashlib.sha256(
        json.dumps(intent, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    intent["activation_intent_sha256"] = digest
    return intent


def inspect_active_component(*, active_pointer_path: str | Path) -> dict:
    """Read-only inspection of the active pointer; does not execute the target."""
    pointer = Path(active_pointer_path).expanduser()
    if not pointer.is_absolute():
        raise ActivationPlanError("Active pointer path must be absolute.")
    value, digest = _read_pointer(pointer)
    if value is None:
        return {"status": "NO_ACTIVE_COMPONENT", "activation_performed": False}
    return {
        "status": "ACTIVE_POINTER_PRESENT_UNVERIFIED",
        "component_id": value["component_id"],
        "version": value["version"],
        "artifact_sha256": value["artifact_sha256"],
        "generation": value["generation"],
        "pointer_sha256": digest,
        "runtime_health_verified": False,
        "code_executed": False,
    }
