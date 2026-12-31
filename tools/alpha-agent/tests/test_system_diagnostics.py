"""Unit tests for the installed ALPHA system diagnostics helper."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DIAGNOSTICS_PATH = (
    REPOSITORY_ROOT
    / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_diagnostics.py"
)
SPEC = importlib.util.spec_from_file_location("alpha_system_diagnostics", DIAGNOSTICS_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"Cannot load diagnostics module from {DIAGNOSTICS_PATH}")
diagnostics = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnostics)


class SystemDiagnosticsCommandTests(unittest.TestCase):
    @patch.object(diagnostics.subprocess, "run")
    @patch.object(diagnostics.shutil, "which", return_value=None)
    def test_missing_command_is_reported_without_execution(self, which, run):
        result = diagnostics.command(["pw-dump"])

        self.assertEqual(result, "No instalado: pw-dump")
        which.assert_called_once_with("pw-dump")
        run.assert_not_called()

    @patch.object(diagnostics.subprocess, "run")
    @patch.object(diagnostics.shutil, "which", return_value="/usr/bin/pw-dump")
    def test_command_uses_argument_vector_without_shell(self, which, run):
        run.return_value = subprocess.CompletedProcess(
            ["pw-dump"], 0, stdout='{"nodes":[]}', stderr=""
        )

        result = diagnostics.command(["pw-dump"], timeout=3, limit=100)

        self.assertEqual(result, '{"nodes":[]}')
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["pw-dump"])
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["timeout"], 3)
        self.assertFalse(kwargs["check"])

    @patch.object(diagnostics.subprocess, "run", side_effect=subprocess.TimeoutExpired("pw-dump", 2))
    @patch.object(diagnostics.shutil, "which", return_value="/usr/bin/pw-dump")
    def test_timeout_returns_bounded_diagnostic_error(self, which, run):
        result = diagnostics.command(["pw-dump"], timeout=2)

        self.assertIn("No disponible:", result)
        self.assertIn("timed out", result)

    @patch.object(diagnostics.subprocess, "run")
    @patch.object(diagnostics.shutil, "which", return_value="/usr/bin/pw-dump")
    def test_output_is_truncated_to_configured_limit(self, which, run):
        run.return_value = subprocess.CompletedProcess(
            ["pw-dump"], 0, stdout="x" * 25, stderr=""
        )

        result = diagnostics.command(["pw-dump"], limit=10)

        self.assertTrue(result.startswith("x" * 10))
        self.assertIn("[Salida truncada por límite del diagnóstico]", result)
        self.assertLess(len(result), 100)


if __name__ == "__main__":
    unittest.main()
