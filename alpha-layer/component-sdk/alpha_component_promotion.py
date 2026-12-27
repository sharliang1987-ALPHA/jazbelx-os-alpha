"""Read-only promotion planner for verified ALPHA component transactions.

This module creates a compare-and-swap promotion intent. It never writes the
active pointer, moves component files, updates lifecycle state, grants access,
starts services or executes component code.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from alpha_component_journal import JournalError, _database, load_stage_receipt

HEX64 = re.compile(r"^[0-9a-f]{64}$")
MAX_POINTER_BYTES = 64 * 1024

class PromotionPlanError(ValueError):
    pass

def _load_active_pointer(path: Path) -> dict | None:
    if path.is_symlink():
        raise PromotionPlanError("Active pointer may not be a symbolic link.")
    if not path.exists():
        return None
    info = path.stat()
    if not path.is_file() or info.st_size > MAX_POINTER_BYTES:
        raise PromotionPlanError("Active pointer must be a bounded regular file.")
    if info.st_mode & 0o022:
        raise PromotionPlanError("Active pointer may not be group/world writable.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PromotionPlanError("Active pointer is invalid JSON.") from exc
    if not isinstance(value, dict) or set(value) != {"schema_version", "component_id", "version", "artifact_sha256", "generation"}:
        raise PromotionPlanError("Active pointer schema is invalid.")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise PromotionPlanError("Unsupported active pointer schema.")
    if not isinstance(value["component_id"], str) or not isinstance(value["version"], str):
        raise PromotionPlanError("Active pointer identity is invalid.")
    if not isinstance(value["artifact_sha256"], str) or not HEX64.fullmatch(value["artifact_sha256"]):
        raise PromotionPlanError("Active pointer artifact digest is invalid.")
    if type(value["generation"]) is not int or value["generation"] < 1:
        raise PromotionPlanError("Active pointer generation is invalid.")
    return value

def prepare_promotion_plan(*, journal_path: str | Path, transaction_id: str,
                           active_pointer_path: str | Path, components_root: str | Path) -> dict:
    """Create a read-only CAS plan from a VERIFIED transaction and receipt."""
    try:
        receipt = load_stage_receipt(journal_path=journal_path, transaction_id=transaction_id)
    except (JournalError, OSError, ValueError) as exc:
        raise PromotionPlanError("Could not load a valid staging receipt.") from exc
    if receipt is None:
        raise PromotionPlanError("Verified transaction has no persisted staging receipt.")
    db, _ = _database(journal_path)
    try:
        row = db.execute("SELECT state,plan_sha256,component_id,version FROM transactions WHERE transaction_id=?",
                         (transaction_id,)).fetchone()
    finally:
        db.close()
    if row is None or row[0] != "VERIFIED":
        raise PromotionPlanError("Only a VERIFIED transaction can be planned for promotion.")
    state, plan_digest, component_id, version = row
    inventory = receipt["inventory"]
    if inventory.get("plan_sha256") != plan_digest:
        raise PromotionPlanError("Receipt and transaction plan digest differ.")
    if inventory.get("component_id") != component_id or inventory.get("version") != version:
        raise PromotionPlanError("Receipt identity differs from transaction identity.")
    if inventory.get("status") != "STAGED_NOT_INSTALLED":
        raise PromotionPlanError("Staged inventory is not in a non-installed state.")
    if any(inventory.get(key) is not False for key in ("permissions_granted", "activation_performed", "install_permitted")):
        raise PromotionPlanError("Staged inventory contains an invalid authorization state.")
    artifact_hash = inventory.get("artifact_sha256")
    if not isinstance(artifact_hash, str) or not HEX64.fullmatch(artifact_hash):
        raise PromotionPlanError("Staged artifact digest is invalid.")
    stage_path = Path(receipt["staging_path"])
    if stage_path.is_symlink() or not stage_path.is_dir():
        raise PromotionPlanError("Staging directory is missing or unsafe.")
    stage_root = stage_path.resolve(strict=True)
    entries = inventory.get("entries")
    if not isinstance(entries, list) or not entries or len(entries) > 10_004:
        raise PromotionPlanError("Staging inventory entry list is invalid.")
    seen = set()
    total = 0
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "size", "sha256"}:
            raise PromotionPlanError("Malformed staging inventory entry.")
        name, size, expected = entry["path"], entry["size"], entry["sha256"]
        relative = Path(name)
        if not isinstance(name, str) or not name or relative.is_absolute() or relative.as_posix() != name or any(part in {"", ".", ".."} for part in relative.parts):
            raise PromotionPlanError("Unsafe staged inventory path.")
        if name in seen or type(size) is not int or size < 0 or not isinstance(expected, str) or not HEX64.fullmatch(expected):
            raise PromotionPlanError("Duplicate or invalid staged inventory entry.")
        seen.add(name)
        target = stage_root / relative
        cursor = stage_root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise PromotionPlanError("Staged path contains a symbolic link.")
        if not target.is_file():
            raise PromotionPlanError("Staged inventory file is missing.")
        digest = hashlib.sha256()
        actual_size = 0
        with target.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                actual_size += len(chunk)
                digest.update(chunk)
        if actual_size != size or digest.hexdigest() != expected:
            raise PromotionPlanError("Staged inventory file changed after verification.")
        total += size
    if total != inventory.get("total_bytes") or len(seen) != inventory.get("entry_count"):
        raise PromotionPlanError("Staged inventory totals are inconsistent.")
    root_value = Path(components_root).expanduser()
    if not root_value.is_absolute() or root_value.is_symlink() or not root_value.is_dir():
        raise PromotionPlanError("Components root must be an existing absolute non-symlink directory.")
    root = root_value.resolve(strict=True)
    pointer = Path(active_pointer_path).expanduser()
    if not pointer.is_absolute() or pointer.parent.is_symlink():
        raise PromotionPlanError("Active pointer path must be absolute with a non-symlink parent.")
    current = _load_active_pointer(pointer)
    if current is not None and current["component_id"] != component_id:
        raise PromotionPlanError("Active pointer belongs to a different component.")
    expected_generation = 0 if current is None else current["generation"]
    expected_pointer_sha256 = None
    if current is not None:
        expected_pointer_sha256 = hashlib.sha256(pointer.read_bytes()).hexdigest()
    target_generation = expected_generation + 1
    target_relative = (Path(component_id.replace(".", "/")) / version / artifact_hash).as_posix()
    target_path = root / target_relative
    try:
        target_path.relative_to(root)
    except ValueError as exc:
        raise PromotionPlanError("Derived component target escapes components root.") from exc
    if target_path.exists() or target_path.is_symlink():
        raise PromotionPlanError("Immutable version target already exists; refusing overwrite.")
    body = {
        "schema_version": 1,
        "status": "PROMOTION_PLAN_ONLY",
        "transaction_id": transaction_id,
        "component_id": component_id,
        "version": version,
        "plan_sha256": plan_digest,
        "artifact_sha256": artifact_hash,
        "staging_path": str(stage_path),
        "components_root": str(root),
        "target_relative_path": target_relative,
        "active_pointer_path": str(pointer),
        "expected_active_generation": expected_generation,
        "expected_active_pointer_sha256": expected_pointer_sha256,
        "target_generation": target_generation,
        "permissions_granted": False,
        "promotion_performed": False,
        "activation_performed": False,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    body["promotion_plan_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body
