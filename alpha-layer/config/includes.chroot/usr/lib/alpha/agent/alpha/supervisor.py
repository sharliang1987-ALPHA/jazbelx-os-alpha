"""Persistent, single-worker supervisor for ALPHA AGENT.

This module coordinates polling only. Authorization, task ownership and process
isolation remain in the existing queue, PermissionBroker and SandboxRunner.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from typing import Callable

from .worker import SandboxWorker, WorkerOutcome


@dataclass(frozen=True)
class SupervisorResult:
    state: str
    polls: int
    completed: int
    failed: int
    lease_lost: int
    last_task_id: str | None


class WorkerSupervisor:
    """Run one worker serially until a stop event is set."""

    def __init__(
        self,
        worker: SandboxWorker,
        *,
        poll_interval_seconds: float = 2.0,
        lease_seconds: int = 60,
        on_state: Callable[[str], None] | None = None,
    ):
        if not 0.25 <= poll_interval_seconds <= 60:
            raise ValueError("poll_interval_seconds must be between 0.25 and 60")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        self.worker = worker
        self.poll_interval_seconds = poll_interval_seconds
        self.lease_seconds = lease_seconds
        self.on_state = on_state

    def _state(self, value: str) -> None:
        if self.on_state is not None:
            try:
                self.on_state(value)
            except Exception:
                # Observability must never change task execution or ownership.
                pass

    def run(self, stop_event: Event) -> SupervisorResult:
        """Poll approved work until stopped; never spawn extra workers."""
        polls = completed = failed = lease_lost = 0
        last_task_id: str | None = None
        state = "STARTING"
        self._state(state)
        backoff = self.poll_interval_seconds

        while not stop_event.is_set():
            try:
                outcome: WorkerOutcome = self.worker.run_once(
                    lease_seconds=self.lease_seconds,
                    on_state=self._state,
                )
                polls += 1
                last_task_id = outcome.task_id or last_task_id
            except Exception:
                # A queue/database/runtime exception must not cause host fallback
                # or a tight restart loop. Keep the process alive but degraded.
                state = "DEGRADED"
                self._state(state)
                stop_event.wait(backoff)
                backoff = min(max(backoff * 2, self.poll_interval_seconds), max(30.0, self.poll_interval_seconds))
                continue

            if outcome.status == "idle":
                state = "READY"
                self._state(state)
                stop_event.wait(self.poll_interval_seconds)
                backoff = self.poll_interval_seconds
            elif outcome.status in {"lease_lost", "pending"}:
                if outcome.status == "lease_lost":
                    lease_lost += 1
                else:
                    failed += 1
                state = "DEGRADED"
                self._state(state)
                stop_event.wait(backoff)
                backoff = min(max(backoff * 2, self.poll_interval_seconds), max(30.0, self.poll_interval_seconds))
            elif outcome.status == "succeeded":
                completed += 1
                state = "READY"
                self._state(state)
                backoff = self.poll_interval_seconds
            else:
                failed += 1
                state = "READY"
                self._state(state)
                backoff = self.poll_interval_seconds

        state = "STOPPED"
        self._state(state)
        return SupervisorResult(
            state=state,
            polls=polls,
            completed=completed,
            failed=failed,
            lease_lost=lease_lost,
            last_task_id=last_task_id,
        )
