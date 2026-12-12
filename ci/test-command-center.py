#!/usr/bin/env python3
"""Unit tests for Alpha Command Center status interpretation."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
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

    @patch.object(MODULE.socket, "create_connection")
    def test_jan_api_reachable(self, connect):
        connect.return_value.__enter__.return_value = object()
        self.assertEqual(MODULE.jan_api_status(), "PUERTO DISPONIBLE")

    @patch.object(MODULE.socket, "create_connection", side_effect=OSError("refused"))
    def test_jan_api_unreachable(self, _connect):
        self.assertEqual(MODULE.jan_api_status(), "DESCONECTADO")

    @patch.object(MODULE.subprocess, "run")
    def test_service_snapshot_uses_read_only_fixed_commands(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "active\\n", "")
        rows = MODULE.service_snapshot()
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(state == "ACTIVO" for _, state in rows))
        self.assertTrue(all(call.args[0][1] == "is-active" for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
