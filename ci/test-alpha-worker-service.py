"""Tests for ALPHA's persistent worker supervisor and fail-closed sandbox policy."""
import sys
import threading
import time
import unittest
from pathlib import Path
from dataclasses import dataclass
from unittest.mock import patch

AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(AGENT_ROOT))

from alpha.config import Settings
from alpha.sandbox import SandboxUnavailable
from alpha.worker_service import WorkerService


@dataclass
class FakeOutcome:
    task_id: str | None
    status: str
    detail: str


class FakeWorker:
    def __init__(self):
        self.calls = 0
        self.called = threading.Event()

    def run_once(self):
        self.calls += 1
        self.called.set()
        return FakeOutcome(task_id=None, status="idle", detail="idle")


class WorkerServiceTests(unittest.TestCase):
    def test_worker_starts_polls_and_stops_cleanly(self):
        worker = FakeWorker()
        with patch("alpha.worker_service.build_worker", return_value=worker):
            service = WorkerService(Settings(api_token="x" * 48), poll_interval=0.25)
            service.start()
            self.assertTrue(worker.called.wait(1))
            self.assertEqual(service.snapshot()["state"], "running")
            service.stop()
            self.assertEqual(service.snapshot()["state"], "stopped")
            self.assertGreaterEqual(worker.calls, 1)

    def test_missing_sandbox_reports_degraded_without_host_fallback(self):
        with patch("alpha.worker_service.build_worker", side_effect=SandboxUnavailable("no bwrap")):
            service = WorkerService(Settings(api_token="x" * 48))
            service.start()
            snapshot = service.snapshot()
            self.assertEqual(snapshot["state"], "degraded")
            self.assertTrue(snapshot["sandbox_required"])
            self.assertFalse(snapshot["host_execution_fallback"])
            self.assertEqual(snapshot["last_error_type"], "SandboxUnavailable")

    def test_start_is_idempotent(self):
        worker = FakeWorker()
        with patch("alpha.worker_service.build_worker", return_value=worker) as build:
            service = WorkerService(Settings(api_token="x" * 48), poll_interval=0.25)
            service.start()
            service.start()
            self.assertEqual(build.call_count, 1)
            service.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
