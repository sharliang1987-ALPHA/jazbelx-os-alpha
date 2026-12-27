"""Explicit, one-shot ALPHA AGENT worker runtime.

This module does not start background threads, daemons, or API-triggered workers.
An operator must invoke run_once explicitly on a Linux host with bubblewrap.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import Settings
from .permissions import PermissionBroker
from .sandbox import SandboxRunner, SandboxUnavailable
from .task_queue import TaskQueue
from .worker import SandboxWorker, WorkerOutcome
from .capability_store import PersistentCapabilityRegistry


def _executable(candidate: str | None, label: str) -> str:
    if not candidate:
        raise SandboxUnavailable(f"{label} is unavailable; refusing to run without isolation.")
    path = Path(candidate)
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise SandboxUnavailable(f"{label} is not an executable file.")
    return str(path.resolve())


def build_worker(
    settings: Settings,
    *,
    worker_id: str,
    bwrap_path: str | None = None,
    find_path: str | None = None,
    require_sandbox: bool = True,
    capability_resolver=None,
) -> SandboxWorker:
    """Build the only currently supported worker; no process is started here."""
    if os.name != "posix" or not Path("/proc").is_dir():
        raise SandboxUnavailable("ALPHA AGENT runtime requires Linux.")
    workspace = Path(settings.workspace_path).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    bwrap = (
        _executable(bwrap_path or shutil.which("bwrap"), "bubblewrap")
        if require_sandbox else None
    )
    find = _executable(find_path or shutil.which("find"), "find")
    queue = TaskQueue(settings.task_database_path)
    broker = PermissionBroker(workspace, settings.approval_database_path)
    capability_registry = PersistentCapabilityRegistry(settings.capability_database_path)
    sandbox = SandboxRunner(workspace, {"find": find}, bwrap_path=bwrap)
    return SandboxWorker(
        queue, broker, sandbox, worker_id=worker_id,
        capability_resolver=capability_resolver or capability_registry.get,
    )


def run_once(
    settings: Settings,
    *,
    worker_id: str,
    bwrap_path: str | None = None,
    find_path: str | None = None,
) -> WorkerOutcome:
    """Process at most one approved task. Safe to call from an explicit operator command."""
    worker = build_worker(
        settings, worker_id=worker_id, bwrap_path=bwrap_path, find_path=find_path
    )
    return worker.run_once()

def main() -> int:
    """CLI entry point: one task maximum; never starts a daemon."""
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Run one approved ALPHA AGENT task.")
    parser.add_argument("--worker-id", required=True, help="Stable identifier for this worker process.")
    parser.add_argument("--bwrap", default=None, help="Optional absolute bubblewrap executable path.")
    parser.add_argument("--find", dest="find_path", default=None, help="Optional absolute find executable path.")
    args = parser.parse_args()
    outcome = run_once(
        Settings(),
        worker_id=args.worker_id,
        bwrap_path=args.bwrap,
        find_path=args.find_path,
    )
    print(json.dumps({
        "task_id": outcome.task_id,
        "status": outcome.status,
        "detail": outcome.detail,
    }, ensure_ascii=False))
    return 0 if outcome.status in {"idle", "succeeded", "pending"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
