#!/usr/bin/env python3
"""ALPHA task intake and routing planner. It registers work but never executes it."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
REGISTRY_PATH = BASE / "alpha-job-registry.py"
TASK_TYPES = {
    "system-observation": {
        "agent": "system-observer", "scope": "local", "approval_required": False,
        "description": "Read-only collection of system health and inventory."
    },
    "process-observation": {
        "agent": "process-observer", "scope": "local", "approval_required": False,
        "description": "Read-only process inventory; no command lines or environment data."
    },
    "service-observation": {
        "agent": "service-observer", "scope": "local", "approval_required": False,
        "description": "Read-only service inventory; no service state changes."
    },
    "resource-observation": {
        "agent": "resource-observer", "scope": "local", "approval_required": False,
        "description": "Read-only resource sampling and recommendations."
    },
    "cloud-coordination": {
        "agent": "cloud-coordinator", "scope": "cloud", "approval_required": False,
        "description": "Cloud-compatible coordination request; requires a connected cloud worker."
    },
    "system-change": {
        "agent": "alpha-agent", "scope": "local", "approval_required": True,
        "description": "Privileged system change; remains blocked pending a separate approval and executor."
    },
    "destructive-change": {
        "agent": "alpha-agent", "scope": "local", "approval_required": True,
        "description": "Destructive operation; requires exact-target confirmation and privileged approval."
    },
}
SAFE_CORRELATION = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")


def _load_registry():
    spec = importlib.util.spec_from_file_location("alpha_orchestrator_registry", REGISTRY_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Job registry cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_plan(task_type, title, correlation_id=None):
    if task_type not in TASK_TYPES:
        raise ValueError("unsupported task_type; no task was registered")
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 120:
        raise ValueError("title must contain 1 to 120 characters")
    if correlation_id is not None and not SAFE_CORRELATION.fullmatch(correlation_id):
        raise ValueError("invalid correlation_id")
    route = TASK_TYPES[task_type]
    return {
        "accepted_for_registration": True,
        "task_type": task_type,
        "title": " ".join(title.split()),
        "agent_id": route["agent"],
        "scope": route["scope"],
        "approval_required": route["approval_required"],
        "execution_allowed": False,
        "executor_connected": False,
        "description": route["description"],
        "correlation_id": correlation_id,
        "next_state": "queued",
    }


def submit_task(task_type, title, correlation_id=None, ledger=None):
    plan = build_plan(task_type, title, correlation_id)
    registry = _load_registry()
    job = registry.create_job(
        title=plan["title"],
        agent_id=plan["agent_id"],
        scope=plan["scope"],
        correlation_id=plan["correlation_id"],
        approval_required=plan["approval_required"],
        path=ledger,
    )
    return {
        "plan": plan,
        "job": job,
        "execution_started": False,
        "message": "Tarea registrada; ningún agente ni proceso fue ejecutado.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger")
    sub = parser.add_subparsers(dest="action", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("--type", choices=sorted(TASK_TYPES), required=True)
    plan.add_argument("--title", required=True)
    plan.add_argument("--correlation-id")
    submit = sub.add_parser("submit")
    submit.add_argument("--type", choices=sorted(TASK_TYPES), required=True)
    submit.add_argument("--title", required=True)
    submit.add_argument("--correlation-id")
    args = parser.parse_args()
    try:
        if args.action == "plan":
            result = build_plan(args.type, args.title, args.correlation_id)
        else:
            result = submit_task(args.type, args.title, args.correlation_id, args.ledger)
        print(json.dumps(result, ensure_ascii=True, indent=2))
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc), "execution_started": False}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
