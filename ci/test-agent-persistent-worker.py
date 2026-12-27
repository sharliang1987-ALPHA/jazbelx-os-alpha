#!/usr/bin/env python3
"""Persistent ALPHA worker and lease-heartbeat tests; no OS services are started."""
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace

AGENT_ROOT = (
    Path(__file__).resolve().parents[1]
    / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
)
sys.path.insert(0, str(AGENT_ROOT))

from alpha.supervisor import WorkerSupervisor
from alpha.worker import SandboxWorker, WorkerOutcome
from alpha.runtime import _worker_instance_lock, build_worker
from alpha.sandbox import SandboxUnavailable
from unittest.mock import patch


class FakeQueue:
    def __init__(self, *, lose_lease: bool = False):
        self.task = SimpleNamespace(
            task_id="task-heartbeat-001",
            owner_id="owner-test",
            task_type="workspace_list",
            payload={"path": "."},
        )
        self.lose_lease = lose_lease
        self.renewals = 0
        self.completed = 0
        self.failed = 0

    def claim(self, worker_id, *, lease_seconds=60):
        return self.task

    def renew_lease(self, task_id, worker_id, *, lease_seconds=60):
        self.renewals += 1
        if self.lose_lease:
            raise ValueError("lease lost")

    def complete(self, task_id, worker_id, result):
        self.completed += 1
        return SimpleNamespace(task_id=task_id, status="succeeded")

    def fail(self, task_id, worker_id, error, *, retry=False):
        self.failed += 1
        return SimpleNamespace(task_id=task_id, status="failed")


class PersistentWorkerTests(unittest.TestCase):
    def make_worker(self, queue):
        workspace = Path(tempfile.gettempdir())
        permissions = SimpleNamespace(workspace=workspace)
        sandbox = SimpleNamespace(workspace=workspace)
        return SandboxWorker(queue, permissions, sandbox, worker_id="worker-test")

    def test_long_dispatch_renews_lease_before_completion(self):
        queue = FakeQueue()
        worker = self.make_worker(queue)
        def slow_dispatch(_task):
            time.sleep(2.5)
            return {"operation": "test"}
        worker._dispatch = slow_dispatch
        outcome = worker.run_once(lease_seconds=5)
        self.assertEqual(outcome.status, "succeeded")
        self.assertGreaterEqual(queue.renewals, 1)
        self.assertEqual(queue.completed, 1)

    def test_lease_renewal_failure_withholds_completion(self):
        queue = FakeQueue(lose_lease=True)
        worker = self.make_worker(queue)
        def slow_dispatch(_task):
            time.sleep(2.5)
            return {"operation": "test"}
        worker._dispatch = slow_dispatch
        outcome = worker.run_once(lease_seconds=5)
        self.assertEqual(outcome.status, "lease_lost")
        self.assertEqual(queue.completed, 0)
        self.assertEqual(queue.failed, 0)

    def test_supervisor_stops_on_external_event_and_reports_state(self):
        stop = Event()
        states = []

        class IdleWorker:
            calls = 0
            def run_once(self, *, lease_seconds, on_state=None):
                self.calls += 1
                if self.calls >= 2:
                    stop.set()
                return WorkerOutcome(None, "idle", "idle")

        supervisor = WorkerSupervisor(
            IdleWorker(),
            poll_interval_seconds=0.25,
            lease_seconds=5,
            on_state=states.append,
        )
        result = supervisor.run(stop)
        self.assertEqual(result.state, "STOPPED")
        self.assertEqual(result.polls, 2)
        self.assertEqual(states[0], "STARTING")
        self.assertEqual(states[-1], "STOPPED")

    def test_worker_startup_rejects_root_before_readiness(self):
        with patch("alpha.runtime.os.geteuid", return_value=0):
            with self.assertRaises(SandboxUnavailable):
                build_worker(SimpleNamespace(), worker_id="worker-root-test")

    def test_worker_lock_rejects_a_second_process_lock_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            database = str(Path(tmp) / "tasks.sqlite3")
            with _worker_instance_lock(database):
                with self.assertRaises(RuntimeError):
                    with _worker_instance_lock(database):
                        self.fail("second worker lock unexpectedly acquired")

    def test_supervisor_rejects_unsafe_intervals(self):
        with self.assertRaises(ValueError):
            WorkerSupervisor(object(), poll_interval_seconds=0.01)
        with self.assertRaises(ValueError):
            WorkerSupervisor(object(), lease_seconds=4)


if __name__ == "__main__":
    unittest.main()
