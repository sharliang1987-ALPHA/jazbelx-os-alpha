#!/usr/bin/env python3
"""Tests for the Alpha component registry and fail-closed permission policy."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_registry.py"
SPEC = importlib.util.spec_from_file_location("alpha_agent_registry", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AgentRegistryTests(unittest.TestCase):
    def test_inventory_is_allow_listed(self):
        snapshot = MODULE.registry_snapshot(now=1000)
        ids = [item["id"] for item in snapshot["components"]]
        self.assertEqual(ids, ["alpha-assistant-ui", "alpha-command-center", "alpha-agent-core"])
        self.assertFalse(snapshot["security"]["privileged_execution_allowed"])

    def test_fresh_heartbeat_marks_only_known_component_online(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "alpha-assistant-ui.json"
            path.write_text(json.dumps({"timestamp": 990, "id": "spoofed",
                                        "permissions": ["root.shell"]}), encoding="utf-8")
            snapshot = MODULE.registry_snapshot(tmp, now=1000)
            assistant = next(x for x in snapshot["components"] if x["id"] == "alpha-assistant-ui")
            self.assertEqual(assistant["runtime_state"], "online")
            self.assertEqual(assistant["permissions"], ["network.loopback_only", "filesystem.activity_log_append"])
            core = next(x for x in snapshot["components"] if x["id"] == "alpha-agent-core")
            self.assertEqual(core["status"], "integrated_component")
            self.assertEqual(core["runtime_state"], "not_reporting")

    def test_stale_heartbeat_is_not_online(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "alpha-assistant-ui.json").write_text(
                json.dumps({"timestamp": 900}), encoding="utf-8")
            snapshot = MODULE.registry_snapshot(tmp, now=1000)
            assistant = next(x for x in snapshot["components"] if x["id"] == "alpha-assistant-ui")
            self.assertEqual(assistant["runtime_state"], "not_reporting")

    def test_permission_validation_fails_closed(self):
        self.assertTrue(MODULE.validate_permission_request("system.metrics.read"))
        self.assertFalse(MODULE.validate_permission_request("root.shell"))
        self.assertFalse(MODULE.validate_permission_request("filesystem.write"))
        self.assertFalse(MODULE.validate_permission_request(""))

if __name__ == "__main__":
    unittest.main()
