"""Read-only static health assessment for an active native component.

This module verifies pointer/store integrity only. It does not load, execute,
probe or grant permissions to the component. Runtime health is a separate phase.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from alpha_component_activation_switch import (
    ActivationSwitchError,
    _canonical,
    _verify_stored_artifact,
)


class ComponentHealthError(ValueError):
    pass


def assess_active_component(*, active_pointer_path: str | Path,
                            components_root: str | Path) -> dict:
    pointer = Path(active_pointer_path)
    if not pointer.is_absolute() or pointer.is_symlink():
        raise ComponentHealthError("Active pointer must be an absolute non-symlink file.")
    try:
        fd = os.open(pointer, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                     getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        raise ComponentHealthError("Active pointer cannot be opened safely.") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size <= 0 or info.st_size > 64 * 1024:
            raise ComponentHealthError("Active pointer must be a bounded regular file.")
        raw = os.read(fd, 64 * 1024 + 1)
    finally:
        os.close(fd)
    if len(raw) > 64 * 1024:
        raise ComponentHealthError("Active pointer exceeds size limit.")
    try:
        pointer_data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ComponentHealthError("Active pointer is invalid JSON.") from exc
    required = {"schema_version", "component_id", "version", "artifact_sha256", "generation"}
    if not isinstance(pointer_data, dict) or set(pointer_data) != required:
        raise ComponentHealthError("Active pointer schema is invalid.")
    if (pointer_data["schema_version"] != 1 or
            not isinstance(pointer_data["component_id"], str) or
            not isinstance(pointer_data["version"], str) or
            not isinstance(pointer_data["artifact_sha256"], str) or
            type(pointer_data["generation"]) is not int or pointer_data["generation"] < 1):
        raise ComponentHealthError("Active pointer fields are invalid.")
    try:
        from alpha_component_activation_switch import _read_pointer
        current_raw, current_digest = _read_pointer(pointer)
        if current_raw != raw or current_digest != hashlib.sha256(raw).hexdigest():
            raise ComponentHealthError("Active pointer changed during inspection.")
        # The transaction/plan binding is recovered from the immutable store receipt,
        # then independently verified by the activation switch's receipt validator.
        root = Path(components_root)
        if root.is_symlink() or not root.is_absolute() or not root.is_dir():
            raise ComponentHealthError("Component store root is invalid.")
        cursor = root.resolve(strict=True)
        for segment in pointer_data["component_id"].split(".") + [
            pointer_data["version"], pointer_data["artifact_sha256"]
        ]:
            if segment in {"", ".", ".."} or "/" in segment or "\\" in segment:
                raise ComponentHealthError("Unsafe component identity path.")
            cursor = cursor / segment
            if cursor.is_symlink() or not cursor.is_dir():
                raise ComponentHealthError("Component store directory is missing or unsafe.")
        receipt_path = cursor / "store-receipt.json"
        receipt_fd = os.open(receipt_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            receipt_info = os.fstat(receipt_fd)
            if not stat.S_ISREG(receipt_info.st_mode) or receipt_info.st_size > 64 * 1024:
                raise ComponentHealthError("Store receipt is invalid.")
            receipt_raw = os.read(receipt_fd, 64 * 1024 + 1)
        finally:
            os.close(receipt_fd)
        if len(receipt_raw) > 64 * 1024:
            raise ComponentHealthError("Store receipt exceeds size limit.")
        receipt = json.loads(receipt_raw.decode("utf-8"))
        transaction_id = receipt.get("transaction_id")
        plan_sha256 = receipt.get("plan_sha256")
        if not isinstance(transaction_id, str) or not isinstance(plan_sha256, str):
            raise ComponentHealthError("Store receipt transaction binding is missing.")
        artifact = _verify_stored_artifact(
            root, pointer_data["component_id"], pointer_data["version"],
            pointer_data["artifact_sha256"], transaction_id, plan_sha256)
        del artifact
    except (ActivationSwitchError, OSError, ValueError, KeyError) as exc:
        if isinstance(exc, ComponentHealthError):
            raise
        raise ComponentHealthError("Active component integrity verification failed.") from exc
    return {
        "status": "INTEGRITY_VERIFIED_RUNTIME_UNCHECKED",
        "component_id": pointer_data["component_id"],
        "version": pointer_data["version"],
        "generation": pointer_data["generation"],
        "artifact_sha256": pointer_data["artifact_sha256"],
        "artifact_integrity": "VERIFIED",
        "store_receipt": "VERIFIED",
        "runtime_compatibility": "NOT_CHECKED",
        "service_health": "NOT_CHECKED",
        "component_code_executed": False,
        "permissions_granted": False,
    }
