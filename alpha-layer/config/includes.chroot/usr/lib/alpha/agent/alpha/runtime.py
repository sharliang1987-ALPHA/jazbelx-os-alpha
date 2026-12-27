"""Explicit and persistent ALPHA AGENT worker runtime.

The default CLI mode remains one-shot. Persistent mode is opt-in and is intended
for a separately supervised, unprivileged Linux service. It never starts from
the API process.
"""
from __future__ import annotations

import os
import shutil
import fcntl
import stat
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Settings
from .permissions import PermissionBroker
from .sandbox import SandboxRunner, SandboxUnavailable
from .task_queue import TaskQueue
from .worker import SandboxWorker, WorkerOutcome
from .supervisor import SupervisorResult, WorkerSupervisor


@contextmanager
def _worker_instance_lock(database_path: str):
    """Serialize one-shot and persistent workers for the same task database.

    The lock file is intentionally retained after exit. Removing a live lock
    file would permit a second process to lock a different inode.
    """
    database = Path(database_path).resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    lock_path = database.with_name(database.name + ".worker.lock")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise RuntimeError("Worker lock path is not a regular file.")
        os.fchmod(descriptor, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Another ALPHA worker already owns this task database.") from exc
        try:
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
    finally:
        os.close(descriptor)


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
) -> SandboxWorker:
    """Build the only currently supported worker; no process is started here."""
    if os.name != "posix" or not Path("/proc").is_dir():
        raise SandboxUnavailable("ALPHA AGENT runtime requires Linux.")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise SandboxUnavailable("ALPHA AGENT worker must run as an unprivileged user.")
    workspace = Path(settings.workspace_path).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    bwrap = (
        _executable(bwrap_path or shutil.which("bwrap"), "bubblewrap")
        if require_sandbox else None
    )
    find = _executable(find_path or shutil.which("find"), "find")
    queue = TaskQueue(settings.task_database_path)
    broker = PermissionBroker(workspace, settings.approval_database_path)
    sandbox = SandboxRunner(workspace, {"find": find}, bwrap_path=bwrap)
    return SandboxWorker(queue, broker, sandbox, worker_id=worker_id)


def run_once(
    settings: Settings,
    *,
    worker_id: str,
    bwrap_path: str | None = None,
    find_path: str | None = None,
) -> WorkerOutcome:
    """Process at most one approved task; retained for operators and tests."""
    with _worker_instance_lock(settings.task_database_path):
        worker = build_worker(
            settings, worker_id=worker_id, bwrap_path=bwrap_path, find_path=find_path
        )
        return worker.run_once()


def run_forever(
    settings: Settings,
    *,
    worker_id: str,
    stop_event: Event,
    bwrap_path: str | None = None,
    find_path: str | None = None,
    poll_interval_seconds: float = 2.0,
    lease_seconds: int = 60,
    on_state: Callable[[str], None] | None = None,
) -> SupervisorResult:
    """Run one persistent worker until the caller requests a graceful stop."""
    with _worker_instance_lock(settings.task_database_path):
        worker = build_worker(
            settings, worker_id=worker_id, bwrap_path=bwrap_path, find_path=find_path
        )
        supervisor = WorkerSupervisor(
            worker,
            poll_interval_seconds=poll_interval_seconds,
            lease_seconds=lease_seconds,
            on_state=on_state,
        )
        return supervisor.run(stop_event)


def main() -> int:
    """CLI: one-shot by default; persistent mode must be explicitly requested."""
    from .config import Settings
    import argparse
    import json
    import signal
    from dataclasses import asdict

    parser = argparse.ArgumentParser(description="Run ALPHA AGENT approved tasks.")
    parser.add_argument("--worker-id", required=True, help="Stable identifier for this worker process.")
    parser.add_argument("--bwrap", default=None, help="Optional absolute bubblewrap executable path.")
    parser.add_argument("--find", dest="find_path", default=None, help="Optional absolute find executable path.")
    parser.add_argument(
        "--persistent", action="store_true",
        help="Poll the approved task queue until SIGTERM or SIGINT.",
    )
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--lease-seconds", type=int, default=60)
    args = parser.parse_args()

    if not args.persistent:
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

    stop_event = Event()

    def request_stop(_signum, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    def report_state(state: str) -> None:
        print(json.dumps({"event": "worker_state", "state": state}), flush=True)

    result = run_forever(
        Settings(),
        worker_id=args.worker_id,
        stop_event=stop_event,
        bwrap_path=args.bwrap,
        find_path=args.find_path,
        poll_interval_seconds=args.poll_interval,
        lease_seconds=args.lease_seconds,
        on_state=report_state,
    )
    print(json.dumps(asdict(result), ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
