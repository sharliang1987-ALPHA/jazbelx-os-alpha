"""Explicit one-step workflow execution; never starts a background worker."""
from __future__ import annotations

from datetime import datetime, timezone

from .config import Settings
from .runtime import build_worker
from .task_queue import Task
from .workflow_store import WorkflowStore
from .workflow_verifier import verify_workflow_result


def run_workflow_step(
    settings: Settings, *, workflow_id: str, step_id: int,
    owner_id: str, worker_id: str,
) -> dict:
    """Run exactly one approved workflow step; sandbox only capabilities that spawn processes."""
    store = WorkflowStore(settings.task_database_path)
    claimed = store.claim_step(workflow_id, step_id, owner_id, worker_id)
    try:
        # workspace_list invokes an OS process and must fail closed without Bubblewrap.
        # File read/analyze use descriptor-relative no-follow reads and do not spawn processes.
        worker = build_worker(
            settings,
            worker_id=worker_id,
            require_sandbox=(claimed["task_type"] == "workspace_list"),
        )
        now = datetime.now(timezone.utc).isoformat()
        task = Task(
            task_id=f"{workflow_id}:{step_id}",
            owner_id=owner_id,
            task_type=claimed["task_type"],
            payload={"path": claimed["path"]},
            status="running",
            attempts=claimed["attempts"],
            max_attempts=3,
            worker_id=worker_id,
            lease_until=None,
            result=None,
            error=None,
            created_at=now,
            updated_at=now,
        )
        result = worker.execute_workflow_task(task)
        verified = verify_workflow_result(claimed["task_type"], claimed["path"], result)
        return store.complete_step(workflow_id, step_id, owner_id, worker_id, verified)
    except Exception as exc:
        # Persist a bounded, non-sensitive failure reason; never return host details.
        try:
            store.fail_step(
                workflow_id, step_id, owner_id, worker_id,
                f"Execution failed: {type(exc).__name__}",
            )
        except ValueError:
            pass
        raise
