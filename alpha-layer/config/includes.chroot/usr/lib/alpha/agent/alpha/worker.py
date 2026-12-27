"""Controlled worker connecting TaskQueue, PermissionBroker and SandboxRunner.

Only server-defined task handlers are executable. Client payloads never select
an executable or provide a shell command.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path
from typing import Any

from .permissions import Action, Decision, Operation, PermissionBroker
from .capability_broker import authorize_registered_capability, CapabilityAuthorizationError
from .sandbox import SandboxRunner, SandboxUnavailable
from .task_queue import Task, TaskQueue


@dataclass(frozen=True)
class WorkerOutcome:
    task_id: str | None
    status: str
    detail: str


class SandboxWorker:
    """Execute one approved task using a fixed server-side handler registry."""

    def __init__(
        self,
        queue: TaskQueue,
        permissions: PermissionBroker,
        sandbox: SandboxRunner,
        *,
        worker_id: str,
        capability_resolver=None,
    ):
        if not worker_id or len(worker_id) > 128:
            raise ValueError("A valid worker_id is required")
        if sandbox.workspace != permissions.workspace:
            raise ValueError("Sandbox and PermissionBroker must use the same workspace")
        self.queue = queue
        self.permissions = permissions
        self.sandbox = sandbox
        self.worker_id = worker_id
        self.capability_resolver = capability_resolver

    def run_once(self) -> WorkerOutcome:
        task = self.queue.claim(self.worker_id)
        if task is None:
            return WorkerOutcome(None, "idle", "No approved pending tasks.")
        try:
            result = self._dispatch(task)
            completed = self.queue.complete(task.task_id, self.worker_id, result)
            return WorkerOutcome(completed.task_id, completed.status, "Task completed.")
        except SandboxUnavailable as exc:
            # Keep the task retryable; never fall back to host execution.
            failed = self.queue.fail(task.task_id, self.worker_id, str(exc), retry=True)
            return WorkerOutcome(failed.task_id, failed.status, "Sandbox unavailable; task left retryable.")
        except (ValueError, PermissionError) as exc:
            failed = self.queue.fail(task.task_id, self.worker_id, str(exc), retry=False)
            return WorkerOutcome(failed.task_id, failed.status, "Task rejected by worker policy.")
        except Exception as exc:
            failed = self.queue.fail(task.task_id, self.worker_id, f"Worker error: {type(exc).__name__}", retry=False)
            return WorkerOutcome(failed.task_id, failed.status, "Task failed; internal details withheld.")

    def _read_workspace_file(self, task: Task) -> dict[str, Any]:
        allowed_fields = {"path", "capability_id"}
        if set(task.payload) - allowed_fields or "path" not in task.payload:
            raise ValueError("workspace_read_file accepts only path and optional capability_id.")
        requested = task.payload["path"]
        if not isinstance(requested, str):
            raise ValueError("path must be a relative workspace file path.")
        capability_id = task.payload.get("capability_id")
        if capability_id is not None:
            if not isinstance(capability_id, str) or self.capability_resolver is None:
                raise CapabilityAuthorizationError("Capability resolver is unavailable.")
            manifest = self.capability_resolver(capability_id)
            result = authorize_registered_capability(
                self.permissions, manifest, owner_id=task.owner_id,
                operation="read", path=requested,
            )
            action = result.action
            authorization = result.authorization
        else:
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
