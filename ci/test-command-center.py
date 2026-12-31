#!/usr/bin/env python3
"""Unit tests for Alpha Command Center status interpretation."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/command_center.py"
SPEC = importlib.util.spec_from_file_location("alpha_command_center", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CommandCenterStatusTests(unittest.TestCase):
    def test_systemd_active(self):
        self.assertEqual(MODULE.classify_unit_result(0, "active"), "ACTIVO")

    def test_systemd_inactive(self):
        self.assertEqual(MODULE.classify_unit_result(3, "inactive"), "INACTIVO")

    def test_systemd_unknown_unit(self):
        self.assertEqual(MODULE.classify_unit_result(4, ""), "NO DISPONIBLE")

    def test_unexpected_systemd_result(self):
        self.assertEqual(MODULE.classify_unit_result(1, "failed"), "ERROR")

    def test_native_agent_health_is_reported_with_worker_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            data = home / ".local/share/alpha/agent"
            data.mkdir(parents=True)
            (data / "runtime.json").write_text(json.dumps({
                "pid": 1234, "port": 8765, "engine": "alpha-symbolic-0.1"
            }), encoding="utf-8")
            response = type("Response", (), {
                "__enter__": lambda self: self,
                "__exit__": lambda self, *args: None,
                "read": lambda self, size: json.dumps({
                    "status": "ready", "engine": "alpha-symbolic-0.1",
                    "components": {"worker": {"state": "running"}}
                }).encode("utf-8")
            })()
            with patch.object(MODULE.Path, "home", return_value=home), \
                 patch.object(MODULE.urllib.request, "urlopen", return_value=response):
                self.assertEqual(MODULE.alpha_agent_status(), "ALPHA nativo: ACTIVO\\nWorker: running")

    def test_missing_native_agent_descriptor_is_not_reported_as_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(MODULE.Path, "home", return_value=Path(tmp)):
                self.assertEqual(MODULE.alpha_agent_status(), "ALPHA nativo: NO INICIADO")

    @patch.object(MODULE.subprocess, "run")
    def test_service_snapshot_uses_read_only_fixed_commands(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "active\\n", "")
        rows = MODULE.service_snapshot()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(state == "ACTIVO" for _, state in rows))
        self.assertTrue(all(call.args[0][1] == "is-active" for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
