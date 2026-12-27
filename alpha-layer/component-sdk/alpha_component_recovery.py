"""Explicit recovery coordinator for interrupted component activations.

Recovery is metadata/pointer reconciliation only. It never starts component
services, grants permissions, loads native libraries or executes component code.
"""
from __future__ import annotations

import time
from pathlib import Path

from alpha_component_activation_commit import inspect_activation_operations
from alpha_component_activation_switch import (
    ActivationSwitchError,
    reconcile_activation,
)


class ComponentRecoveryError(ValueError):
    pass


def recover_pending_activations(*, journal_path: str | Path,
                                components_root: str | Path,
                                now: int | None = None) -> dict:
    timestamp = int(time.time()) if now is None else now
    pending = inspect_activation_operations(journal_path=journal_path)
    results = []
    for operation in pending:
        operation_id = operation["operation_id"]
        try:
            result = reconcile_activation(
                operation_id=operation_id,
                journal_path=journal_path,
                components_root=components_root,
                now=timestamp,
            )
            results.append({
                "operation_id": operation_id,
                "status": result["status"],
                "active_pointer_changed": result.get("active_pointer_changed", False),
                "error": None,
            })
        except (ActivationSwitchError, OSError, ValueError) as exc:
            results.append({
                "operation_id": operation_id,
                "status": "RECOVERY_REQUIRED",
                "active_pointer_changed": False,
                "error": str(exc),
            })
    counts = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "status": "RECOVERY_SCAN_COMPLETE",
        "operations_examined": len(results),
        "results": results,
        "summary": counts,
        "permissions_granted": False,
        "services_started": False,
        "component_code_executed": False,
    }


def inspect_recovery_state(*, journal_path: str | Path) -> dict:
    pending = inspect_activation_operations(journal_path=journal_path)
    return {
        "status": "RECOVERY_STATE_INSPECTED",
        "pending_count": len(pending),
        "operations": pending,
        "mutated": False,
    }
