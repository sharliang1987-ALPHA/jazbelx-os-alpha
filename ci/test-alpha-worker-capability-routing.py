#!/usr/bin/env python3
"""Worker routing tests for registry-backed workspace reads."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

AGENT_ROOT = Path(__file__).resolve().parents[1] / (
    "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
)
sys.path.insert(0, str(AGENT_ROOT))

from alpha.capability_registry import CapabilityManifest, CapabilityState  # noqa: E402
from alpha.permissions import PermissionBroker  # noqa: E402
from alpha.task_queue import Task  # noqa: E402
from alpha.worker import SandboxWorker  # noqa: E402


class SandboxStub:
    def __init__(self, workspace):
        self.workspace = Path(workspace)


def available_manifest():
    return CapabilityManifest(
        capability_id="workspace.reader",
        name="Workspace reader",
        category="files",
        version="1.0.0",
        description="Read bounded UTF-8 workspace files.",
        inputs=(("path", "relative_path"),),
        effects=("read",),
        state=CapabilityState.AVAILABLE,
        source_digest="a" * 64,
        validation_digest="b" * 64,
        sandbox_profile="isolated-python-v1",
        reviewer_id="reviewer-1",
        review_ref="review-001",
        permission_ref="broker-grant-ref-001",
        runtime_profile="alpha-isolated-v1",
    )


def task(payload):
    now = datetime.now(timezone.utc).isoformat()
    return Task(
        task_id="task-1", owner_id="owner-1",
        task_type="workspace_read_file", payload=payload,
        status="running", attempts=1, max_attempts=1,
        worker_id="worker-1", lease_until=None, result=None, error=None,
        created_at=now, updated_at=now,
    )


class WorkerCapabilityRoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "readme.txt").write_text("ALPHA capability route", encoding="utf-8")
        self.broker = PermissionBroker(self.workspace, root / "approvals.sqlite")
        self.addCleanup(self.temp.cleanup)

    def worker(self, resolver=None):
        return SandboxWorker(
            queue=None, permissions=self.broker, sandbox=SandboxStub(self.workspace),
            worker_id="worker-1", capability_resolver=resolver,
        )

    def test_capability_tagged_read_uses_resolved_manifest(self):
        manifest = available_manifest()
        worker = self.worker(lambda capability_id: manifest if capability_id == manifest.capability_id else None)
        result = worker._read_workspace_file(task({
            "path": "readme.txt", "capability_id": "workspace.reader",
        }))
        self.assertEqual(result["content"], "ALPHA capability route")

    def test_capability_tagged_read_fails_without_resolver(self):
        worker = self.worker()
        with self.assertRaises(PermissionError):
            worker._read_workspace_file(task({
                "path": "readme.txt", "capability_id": "workspace.reader",
            }))

    def test_capability_tagged_read_rejects_unknown_manifest(self):
        worker = self.worker(lambda _capability_id: None)
        with self.assertRaises(PermissionError):
            worker._read_workspace_file(task({
                "path": "readme.txt", "capability_id": "workspace.reader",
            }))

    def test_legacy_fixed_read_path_remains_compatible(self):
        worker = self.worker()
        result = worker._read_workspace_file(task({"path": "readme.txt"}))
        self.assertEqual(result["content"], "ALPHA capability route")


if __name__ == "__main__":
    unittest.main()
