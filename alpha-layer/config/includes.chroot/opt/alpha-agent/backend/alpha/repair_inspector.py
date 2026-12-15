"""Read-only inspection of repair source and backup files.

This module never changes workspace files or repair journal state.
"""
from __future__ import annotations

from typing import Any


def inspect_repair_files(broker: Any, transaction: dict[str, Any]) -> dict[str, Any]:
    """Inspect both journal paths through the broker's descriptor-safe reader.

    The transaction must come from the authenticated owner's RepairStore lookup.
    Journal digests are compared with fresh bounded snapshots; no recovery action
    is selected or executed here.
    """
    required = {
        "source_path",
        "backup_path",
        "original_sha256",
        "replacement_sha256",
    }
    if not isinstance(transaction, dict) or not required.issubset(transaction):
        raise ValueError("A complete persisted repair transaction is required.")

    expected_original = transaction["original_sha256"]
    expected_replacement = transaction["replacement_sha256"]
    if (
        not isinstance(expected_original, str)
        or len(expected_original) != 64
        or not isinstance(expected_replacement, str)
        or len(expected_replacement) != 64
    ):
        raise ValueError("Persisted SHA-256 digests are invalid.")

    def inspect(path: str, expected: str, alternate: str | None = None) -> dict[str, Any]:
        try:
            snapshot = broker.inspect_workspace_file(path)
        except FileNotFoundError:
            return {"status": "missing", "sha256": None, "size_bytes": None}
        except (OSError, PermissionError, ValueError) as exc:
            return {
                "status": "uninspectable",
                "sha256": None,
                "size_bytes": None,
                "error_type": type(exc).__name__,
            }

        digest = snapshot["sha256"]
        if digest == expected:
            status = "matches_expected"
        elif alternate is not None and digest == alternate:
            status = "matches_alternate"
        else:
            status = "digest_mismatch"
        return {
            "status": status,
            "sha256": digest,
            "size_bytes": snapshot["size_bytes"],
        }

    source = inspect(transaction["source_path"], expected_original, expected_replacement)
    backup = inspect(transaction["backup_path"], expected_original)

    if source["status"] == "matches_expected" and backup["status"] == "matches_expected":
        assessment = "original_and_backup_match"
    elif source["status"] == "matches_alternate" and backup["status"] == "matches_expected":
        assessment = "replacement_present_backup_matches_original"
    elif source["status"] == "matches_expected" and backup["status"] == "missing":
        assessment = "original_present_backup_missing"
    elif "uninspectable" in {source["status"], backup["status"]}:
        assessment = "inspection_incomplete"
    else:
        assessment = "manual_review_required"

    return {
        "transaction_id": transaction.get("transaction_id"),
        "source": source,
        "backup": backup,
        "assessment": assessment,
        "read_only": True,
        "recovery_performed": False,
        "journal_state_changed": False,
        "next_step": "human_review_before_any_recovery_action",
    }
