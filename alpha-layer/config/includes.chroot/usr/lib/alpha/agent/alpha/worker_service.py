"""Bounded persistent worker supervisor for ALPHA AGENT.

The worker never falls back to host execution. If bubblewrap or required
executables are unavailable, the service reports degraded and remains idle.
"""
from __future__ import annotations

import threading
import time
from dataclasses import asdict
from typing import Any

from .config import Settings
from .runtime import build_worker
from .sandbox import SandboxUnavailable


class WorkerService:
    def __init__(self, settings: Settings, *, poll_interval: float = 2.0):
        if not 0.25 <= poll_interval <= 60:
            raise ValueError("poll_interval must be between 0.25 and 60 seconds")
        self.settings = settings
        self.poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._state = "stopped"
        self._last_outcome: dict[str, Any] | None = None
        self._last_error: str | None = None
        self._worker = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            try:
                self._worker = build_worker(self.settings, worker_id="alpha-agent-worker-1")
            except (SandboxUnavailable, OSError, ValueError) as exc:
                self._state = "degraded"
                self._last_error = type(exc).__name__
                return
            self._stop.clear()
            self._state = "running"
            self._thread = threading.Thread(
                target=self._run, name="alpha-agent-worker", daemon=True
            )
            self._thread.start()

    def _run(self) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                outcome = self._worker.run_once()
                with self._lock:
                    self._last_outcome = asdict(outcome)
                    self._last_error = None
                    self._state = "running"
                failures = 0
                delay = self.poll_interval if outcome.status == "idle" else 0.05
            except Exception as exc:
                failures += 1
                with self._lock:
                    self._last_error = type(exc).__name__
                    self._state = "degraded"
                delay = min(30.0, self.poll_interval * (2 ** min(failures, 4)))
            self._stop.wait(delay)
        with self._lock:
            self._state = "stopped"

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(0.1, timeout))
        with self._lock:
            if thread is None or not thread.is_alive():
                self._thread = None
                self._worker = None
                self._state = "stopped"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            alive = self._thread is not None and self._thread.is_alive()
            return {
                "state": "running" if alive and self._state == "running" else self._state,
                "worker_id": "alpha-agent-worker-1",
                "last_outcome": dict(self._last_outcome) if self._last_outcome else None,
                "last_error_type": self._last_error,
                "sandbox_required": True,
                "host_execution_fallback": False,
            }
