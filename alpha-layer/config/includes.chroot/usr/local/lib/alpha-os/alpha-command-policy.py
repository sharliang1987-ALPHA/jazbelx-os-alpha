#!/usr/bin/env python3
"""Policy planner for ALPHA Command Center requests.

This module classifies structured intents and emits an authorization decision.
It never executes commands, invokes a shell, grants privileges, or treats speech
recognition as authorization.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

READ_ONLY = {
    "system.status", "system.report", "process.list", "service.list",
    "resource.inspect", "agent.status", "jobs.list", "events.recent",
    "security.status", "cloud.status",
}
REVERSIBLE_USER = {
    "application.open", "user-task.pause", "user-task.resume",
    "preference.set",
}
PRIVILEGED = {
    "package.install", "package.remove", "service.restart",
    "system.setting.change", "driver.manage", "firewall.change",
    "account.manage",
}
DESTRUCTIVE = {
    "storage.partition", "storage.format", "storage.erase",
    "boot-media.overwrite", "data.delete", "system.reset",
}
ALL_ACTIONS = READ_ONLY | REVERSIBLE_USER | PRIVILEGED | DESTRUCTIVE
ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}$")


def _valid_identifier(value: Any) -> bool:
    return isinstance(value, str) and bool(ID_PATTERN.fullmatch(value))


def plan_request(document: dict[str, Any]) -> dict[str, Any]:
    """Return a non-executing policy decision for one structured command request."""
    if not isinstance(document, dict):
        raise ValueError("request-must-be-an-object")
    action = document.get("action")
    request_id = document.get("request_id")
    origin = document.get("origin", "unknown")
    target = document.get("target")
    transcript = document.get("transcript")

    if not _valid_identifier(request_id):
        raise ValueError("invalid-request-id")
    if not isinstance(action, str) or action not in ALL_ACTIONS:
        return {
            "schema_version": 1,
            "request_id": request_id,
            "decision": "rejected",
            "reason": "action-not-in-allowlist",
            "execution": "not-executed",
        }
    if not isinstance(origin, str) or origin not in {"text", "voice", "remote", "agent"}:
        return {
            "schema_version": 1, "request_id": request_id,
            "decision": "rejected", "reason": "invalid-origin",
            "execution": "not-executed",
        }
    if target is not None and not _valid_identifier(target):
        return {
            "schema_version": 1, "request_id": request_id,
            "decision": "rejected", "reason": "invalid-target-identifier",
            "execution": "not-executed",
        }

    if origin == "voice":
        if not isinstance(transcript, str) or not transcript.strip():
            return {
                "schema_version": 1, "request_id": request_id,
                "decision": "needs-clarification",
                "reason": "voice-transcript-required",
                "execution": "not-executed",
            }
        if document.get("transcript_confirmed") is not True:
            return {
                "schema_version": 1, "request_id": request_id,
                "decision": "needs-user-confirmation",
                "reason": "voice-transcript-not-confirmed",
                "execution": "not-executed",
            }

    base = {
        "schema_version": 1,
        "request_id": request_id,
        "action": action,
        "origin": origin,
        "target": target,
        "execution": "not-executed",
        "approval_is_action_scoped": True,
    }
    if action in READ_ONLY:
        return {
            **base,
            "decision": "allow-read-only-planning",
            "required_capability": "system.observe",
            "approval_required": False,
            "reason": "read-only-action",
        }
    if action in REVERSIBLE_USER:
        if target is None:
            return {
                **base,
                "decision": "needs-clarification",
                "reason": "explicit-target-required",
                "approval_required": True,
            }
        return {
            **base,
            "decision": "requires-scoped-authorization",
            "required_capability": "user-session.control",
            "approval_required": True,
            "reason": "reversible-user-session-action",
        }
    if action in PRIVILEGED:
        if target is None:
            return {
                **base,
                "decision": "needs-clarification",
                "reason": "explicit-target-required",
                "approval_required": True,
            }
        return {
            **base,
            "decision": "requires-explicit-privileged-approval",
            "required_capability": "system.admin",
            "approval_required": True,
            "reason": "privileged-system-change",
            "approval_scope": {"action": action, "target": target, "single_use": True},
        }
    # Destructive actions require a second confirmation that is not inferred
    # from voice transcript confirmation or a generic approval.
    if target is None:
        return {
            **base,
            "decision": "needs-clarification",
            "reason": "exact-destructive-target-required",
            "approval_required": True,
        }
    if document.get("destructive_confirmation") != {
        "action": action, "target": target, "confirmed": True
    }:
        return {
            **base,
            "decision": "blocked-pending-separate-confirmation",
            "required_capability": "system.destructive",
            "approval_required": True,
            "reason": "separate-target-bound-destructive-confirmation-required",
        }
    return {
        **base,
        "decision": "requires-explicit-privileged-approval",
        "required_capability": "system.destructive",
        "approval_required": True,
        "reason": "destructive-confirmation-present-but-executor-approval-still-required",
        "approval_scope": {"action": action, "target": target, "single_use": True},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Plan a governed ALPHA command without executing it.")
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args()
    try:
        document = json.load(sys.stdin)
        result = plan_request(document)
        print(json.dumps(result, ensure_ascii=False, indent=2 if args.pretty else None))
        return 0
    except (json.JSONDecodeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
