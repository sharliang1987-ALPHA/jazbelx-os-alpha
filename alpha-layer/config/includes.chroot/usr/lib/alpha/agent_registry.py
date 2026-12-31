#!/usr/bin/env python3
"""ALPHA Agent Registry: explicit component inventory and permission boundaries.

This module is deliberately descriptive and read-only. It does not execute tools,
grant permissions, launch agents, or treat a component as online without a fresh
heartbeat supplied by that component.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

REGISTRY_VERSION = 1
DEFAULT_HEARTBEAT_DIR = Path("/run/alpha/agents")
HEARTBEAT_TTL_SECONDS = 30

# The inventory is allow-listed in code. A heartbeat can update liveness only;
# it cannot add capabilities, change permissions, or replace component identity.
COMPONENTS = (
    {
        "id": "alpha-assistant-ui",
        "name": "Alpha Assistant",
        "kind": "interface",
        "install_path": "/usr/lib/alpha/assistant_app.py",
        "capabilities": ["chat.local_model", "models.list"],
        "permissions": ["network.loopback_only", "filesystem.activity_log_append"],
        "status": "installed_component",
    },
    {
        "id": "alpha-command-center",
        "name": "Alpha Command Center",
        "kind": "system_observer",
        "install_path": "/usr/lib/alpha/command_center.py",
        "capabilities": ["system.metrics.read", "services.status.read", "activity.read"],
        "permissions": ["procfs.read", "systemd.status_query", "activity_log.read"],
        "status": "installed_component",
    },
    {
        "id": "alpha-agent-core",
        "name": "Alpha Agent Core",
        "kind": "orchestrator",
        "install_path": "/usr/lib/alpha/agent/alpha/main.py",
        "capabilities": [
            "chat.local_model", "conversation.sqlite_memory",
            "task.plan_preview", "workflow.approval_gated",
            "workspace.read",
        ],
        "permissions": [
            "network.loopback_only", "filesystem.workspace_scoped",
            "permission_broker.approval_gated",
        ],
        "status": "integrated_component",\n        "reasoning_engine": "alpha-symbolic-0.1",\n        "external_model_required": False,
    },
)

FORBIDDEN_PERMISSION_PREFIXES = (
    "shell.", "root.", "sudo.", "filesystem.write",
    "network.listen_public", "credentials.read",
)


def _read_heartbeat(path: Path, now: float, ttl: int) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
        if len(raw.encode("utf-8")) > 4096:
            return None
        item = json.loads(raw)
        if not isinstance(item, dict):
            return None
        timestamp = item.get("timestamp")
        if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool):
            return None
        age = now - timestamp
        if age < -5 or age > ttl:
            return None
        return {"last_seen": int(timestamp), "age_seconds": max(0, int(age))}
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return None


def registry_snapshot(
    heartbeat_dir: str | Path = DEFAULT_HEARTBEAT_DIR,
    now: float | None = None,
    ttl: int = HEARTBEAT_TTL_SECONDS,
) -> dict[str, Any]:
    """Return a safe snapshot; only known IDs and fresh timestamps affect liveness."""
    current = time.time() if now is None else now
    directory = Path(heartbeat_dir)
    components = []
    for definition in COMPONENTS:
        component = dict(definition)
        heartbeat = _read_heartbeat(directory / (component["id"] + ".json"), current, ttl)
        if heartbeat:
            component["runtime_state"] = "online"
            component["heartbeat"] = heartbeat
        elif component["status"] == "not_implemented":
            component["runtime_state"] = "not_implemented"
            component["heartbeat"] = None
        else:
            component["runtime_state"] = "not_reporting"
            component["heartbeat"] = None
        component["permissions"] = list(component["permissions"])
        component["capabilities"] = list(component["capabilities"])
        components.append(component)
    return {
        "registry_version": REGISTRY_VERSION,
        "generated_at": int(current),
        "components": components,
        "security": {
            "mode": "inventory_only",
            "permission_changes_allowed": False,
            "unknown_components_allowed": False,
            "privileged_execution_allowed": False,
        },
    }


def validate_permission_request(permission: str) -> bool:
    """Fail closed: this registry never authorizes permission escalation."""
    if not isinstance(permission, str) or not permission or len(permission) > 128:
        return False
    return not any(permission.startswith(prefix) for prefix in FORBIDDEN_PERMISSION_PREFIXES)


if __name__ == "__main__":
    print(json.dumps(registry_snapshot(), ensure_ascii=False, indent=2))
