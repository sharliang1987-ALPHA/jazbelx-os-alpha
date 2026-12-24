"""Controlled worker connecting TaskQueue, PermissionBroker and SandboxRunner.

Only server-defined task handlers are executable. Client payloads never select
an executable or provide a shell command.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path
import threading
from typing import Any, Callable

from .permissions import Action, Decision, Operation, PermissionBroker
from .sandbox import SandboxRunner, SandboxUnavailable
from .task_queue import Task, TaskQueue


@dataclass(frozen=True)
class WorkerOutcome:
    task_id: str | None
    status: str
    detail: str


class _LeaseLost(RuntimeError):
    """The worker can no longer prove ownership of its active task."""


class SandboxWorker:
    """Execute approved tasks through a fixed server-side handler registry."""

    def __init__(
        self,
        queue: TaskQueue,
        permissions: PermissionBroker,
        sandbox: SandboxRunner,
        *,
        worker_id: str,
    ):
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 128:
            raise ValueError("A valid worker_id is required")
        if sandbox.workspace != permissions.workspace:
            raise ValueError("Sandbox and PermissionBroker must use the same workspace")
        self.queue = queue
        self.permissions = permissions
        self.sandbox = sandbox
        self.worker_id = worker_id

    def _dispatch_with_heartbeat(self, task: Task, *, lease_seconds: int) -> dict[str, Any]:
        """Renew the queue lease while dispatch is active; fail closed on any renewal error."""
        stop_heartbeat = threading.Event()
        lease_lost = threading.Event()
        interval = max(1.0, lease_seconds / 3.0)

        def renew() -> None:
            while not stop_heartbeat.wait(interval):
                try:
                    self.queue.renew_lease(
                        task.task_id, self.worker_id, lease_seconds=lease_seconds
                    )
                except Exception:
                    # A failed renewal is treated as loss of ownership. Do not
                    # guess whether the database or another worker still owns it.
                    lease_lost.set()
                    return

        heartbeat = threading.Thread(
            target=renew,
            name=f"alpha-lease-{task.task_id[:8]}",
            daemon=True,
        )
        heartbeat.start()
        try:
            result = self._dispatch(task)
        finally:
            stop_heartbeat.set()
            # SQLite calls have a bounded busy timeout. Do not wait indefinitely
            # for a heartbeat thread if the database is unavailable.
            heartbeat.join(timeout=11.0)

        if heartbeat.is_alive() or lease_lost.is_set():
            raise _LeaseLost("Worker lease renewal failed; task completion was withheld.")
        return result

    def run_once(
        self, *, lease_seconds: int = 60, on_state: Callable[[str], None] | None = None
    ) -> WorkerOutcome:
        """Process at most one approved task while maintaining its queue lease."""
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        task = self.queue.claim(self.worker_id, lease_seconds=lease_seconds)
        if task is None:
            return WorkerOutcome(None, "idle", "No approved pending tasks.")
        if on_state is not None:
            on_state("BUSY")

        try:
            result = self._dispatch_with_heartbeat(task, lease_seconds=lease_seconds)
        except _LeaseLost:
            # Do not complete or fail a task after ownership becomes uncertain.
            return WorkerOutcome(task.task_id, "lease_lost", "Lease ownership lost; completion withheld.")
        except SandboxUnavailable as exc:
            failed = self.queue.fail(task.task_id, self.worker_id, str(exc), retry=True)
            return WorkerOutcome(failed.task_id, failed.status, "Sandbox unavailable; task left retryable.")
        except (ValueError, PermissionError) as exc:
            failed = self.queue.fail(task.task_id, self.worker_id, str(exc), retry=False)
            return WorkerOutcome(failed.task_id, failed.status, "Task rejected by worker policy.")
        except Exception as exc:
            failed = self.queue.fail(
                task.task_id, self.worker_id,
                f"Worker error: {type(exc).__name__}", retry=False,
            )
            return WorkerOutcome(failed.task_id, failed.status, "Task failed; internal details withheld.")

        try:
            completed = self.queue.complete(task.task_id, self.worker_id, result)
        except ValueError:
            # The lease may have expired between the final heartbeat and commit.
            return WorkerOutcome(task.task_id, "lease_lost", "Lease expired before completion; result not committed.")
        return WorkerOutcome(completed.task_id, completed.status, "Task completed.")

    def _read_workspace_file(self, task: Task) -> dict[str, Any]:
        if set(task.payload) != {"path"}:
            raise ValueError("workspace_read_file accepts only the path field.")
        requested = task.payload["path"]
        if not isinstance(requested, str):
            raise ValueError("path must be a relative workspace file path.")
        action = Action(owner_id=task.owner_id, operation=Operation.READ, path=requested)
        authorization = self.permissions.authorize(action)
        if authorization.decision is not Decision.ALLOW:
            raise PermissionError(authorization.reason)

        max_bytes = 256 * 1024
        descriptor = self.permissions.open_workspace_file(requested)
        try:
            metadata = os.fstat(descriptor)
            if metadata.st_size > max_bytes:
                raise ValueError("File exceeds the 256 KiB read limit.")
            chunks: list[bytes] = []
            remaining = max_bytes + 1
            while remaining:
                chunk = os.read(descriptor, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) > max_bytes:
                raise ValueError("File grew beyond the 256 KiB read limit.")
            try:
                content = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("Only UTF-8 text files are supported.") from exc
        finally:
            os.close(descriptor)
        return {
            "operation": "workspace_read_file",
            "path": requested,
            "content": content,
            "bytes_read": len(raw),
        }

    def _analyze_workspace_text(self, task: Task) -> dict[str, Any]:
        read_result = self._read_workspace_file(task)
        content = read_result["content"]
        source_lines = content.splitlines()
        headings = [
            match.group(1).strip()
            for line in source_lines
            if (match := re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line))
        ][:50]
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", content) if part.strip()]
        words = re.findall(r"\b[\w]+(?:[’'-][\w]+)*\b", content, flags=re.UNICODE)
        suffix = Path(task.payload["path"]).suffix.lower()
        return {
            "operation": "workspace_analyze_text",
            "path": read_result["path"],
            "format": "markdown" if suffix in {".md", ".markdown"} else "plain_text",
            "encoding": "utf-8",
            "bytes_read": read_result["bytes_read"],
            "characters": len(content),
            "lines": len(source_lines),
            "words": len(words),
            "paragraphs": len(paragraphs),
            "headings": headings,
            "preview": content[:1200],
            "preview_truncated": len(content) > 1200,
        }

    def execute_workflow_task(self, task: Task) -> dict[str, Any]:
        """Dispatch one pre-authorized workflow step through the fixed handler registry."""
        return self._dispatch(task)

    def _dispatch(self, task: Task) -> dict[str, Any]:
        if task.task_type == "workspace_read_file":
            return self._read_workspace_file(task)
        if task.task_type == "workspace_analyze_text":
            return self._analyze_workspace_text(task)
        if task.task_type != "workspace_list":
            raise PermissionError("Task type is not registered with this worker.")
        if set(task.payload) - {"path"}:
            raise ValueError("workspace_list accepts only the path field.")
        requested = task.payload.get("path", ".")
        if not isinstance(requested, str):
            raise ValueError("path must be a relative workspace path.")
        resolved = self.permissions.resolve_workspace_path(requested)
        action = Action(
            owner_id=task.owner_id,
            operation=Operation.READ,
            path=requested,
        )
        authorization = self.permissions.authorize(action)
        if authorization.decision is not Decision.ALLOW:
            raise PermissionError(authorization.reason)
        relative = resolved.relative_to(self.permissions.workspace).as_posix()
        sandbox_path = "/workspace" if relative == "." else f"/workspace/{relative}"
        # find receives a fixed argument vector; the client cannot inject flags,
        # expressions, executables, or shell syntax.
        result = self.sandbox.run(
            "find",
            ["-P", sandbox_path, "-maxdepth", "2", "-type", "f", "-printf", "%P\n"],
        )
        if result.timed_out:
            raise ValueError("Workspace listing exceeded its execution time limit.")
        if result.returncode != 0:
            raise ValueError("Workspace listing failed inside the sandbox.")
        entries = [line for line in result.stdout.splitlines() if line]
        prefix = "" if relative in {"", "."} else f"{relative.rstrip('/')}/"
        files = [(prefix + entry) for entry in entries[:1000]]
        return {
            "operation": "workspace_list",
            "path": requested,
            "files": files,
            "truncated": len(entries) > 1000,
        }
