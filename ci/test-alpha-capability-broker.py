#!/usr/bin/env python3
"""Tests for the approved-capability to workspace Permission Broker bridge."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

AGENT_ROOT = Path(__file__).resolve().parents[1] / (
    "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
)
sys.path.insert(0, str(AGENT_ROOT))

from alpha.capability_broker import (  # noqa: E402
    CapabilityAuthorizationError,
    authorize_registered_capability,
)
from alpha.permissions import Action, Operation, PermissionBroker  # noqa: E402
from alpha.capability_registry import CapabilityManifest, CapabilityState  # noqa: E402


def manifest(state="available", effects=("read", "write", "delete"), capability_id="workspace.editor"):
    return CapabilityManifest(
        capability_id=capability_id,
        name="Workspace editor",
        category="files",
        version="1.0.0",
        description="Bounded workspace file operations.",
        inputs=(("path", "relative_path"),),
        effects=tuple(effects),
        state=CapabilityState(state),
        source_digest="a" * 64,
        validation_digest="b" * 64,
        sandbox_profile="isolated-python-v1",
        reviewer_id="reviewer-1",
        review_ref="review-001",
        permission_ref="broker-grant-ref-001",
        runtime_profile="alpha-isolated-v1",
    )


class CapabilityBrokerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.workspace = root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "notes.txt").write_text("hello", encoding="utf-8")
        self.broker = PermissionBroker(self.workspace, root / "approvals.sqlite")
        self.addCleanup(self.temp.cleanup)

    def test_available_read_capability_uses_broker(self):
        result = authorize_registered_capability(
            self.broker, manifest(effects=("read",)),
            owner_id="owner-1", operation="read", path="notes.txt",
        )
        self.assertEqual(result.authorization.decision.value, "allow")
        self.assertEqual(result.action.capability_id, "workspace.editor")

    def test_write_capability_requires_exact_broker_approval(self):
        result = authorize_registered_capability(
            self.broker, manifest(effects=("write",)),
            owner_id="owner-1", operation="write", path="new.txt",
            content_sha256="a" * 64,
        )
        self.assertEqual(result.authorization.decision.value, "approval_required")
        self.assertTrue(result.authorization.approval_id)

    def test_non_available_capability_is_rejected(self):
        with self.assertRaises(CapabilityAuthorizationError):
            authorize_registered_capability(
                self.broker, manifest(state="proposed"),
                owner_id="owner-1", operation="read", path="notes.txt",
            )

    def test_undeclared_effect_is_rejected(self):
        with self.assertRaises(CapabilityAuthorizationError):
            authorize_registered_capability(
                self.broker, manifest(effects=("read",)),
                owner_id="owner-1", operation="delete", path="notes.txt",
            )

    def test_unsupported_operations_are_rejected(self):
        with self.assertRaises(CapabilityAuthorizationError):
            authorize_registered_capability(
                self.broker, manifest(),
                owner_id="owner-1", operation="execute", path="notes.txt",
            )

    def test_resource_escape_is_rejected(self):
        with self.assertRaises(CapabilityAuthorizationError):
            authorize_registered_capability(
                self.broker, manifest(),
                owner_id="owner-1", operation="read", path="../outside.txt",
            )

    def test_approval_digest_is_bound_to_capability_identity(self):
        first = Action("owner-1", Operation.WRITE, "new.txt", "a" * 64,
                       capability_id="workspace.editor")
        second = Action("owner-1", Operation.WRITE, "new.txt", "a" * 64,
                        capability_id="workspace.other")
        self.assertNotEqual(self.broker._digest(first), self.broker._digest(second))


if __name__ == "__main__":
    unittest.main()
