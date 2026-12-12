"""Tests for ALPHA's read-only systemd service inventory."""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

MODULE_PATH = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-service-inventory.py"
SPEC = importlib.util.spec_from_file_location("alpha_service_inventory", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ServiceInventoryTests(unittest.TestCase):
    def test_returns_unavailable_when_systemd_is_not_running(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "systemd"
            runtime.mkdir()
            pid1 = root / "comm"
            pid1.write_text("init\n", encoding="utf-8")
            result = MODULE.inventory(runtime, pid1, "/usr/bin/systemctl")
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(result["reason"], "systemd-not-running")

    def test_parses_allowlisted_service_metadata_read_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "systemd"
            runtime.mkdir()
            pid1 = root / "comm"
            pid1.write_text("systemd\n", encoding="utf-8")
            binary = root / "systemctl"
            binary.write_text("", encoding="utf-8")
            calls = []
            def runner(args, **kwargs):
                calls.append((args, kwargs))
                return SimpleNamespace(
                    returncode=0,
                    stdout="ssh.service loaded active running OpenSSH server\n"
                           "broken row\n"
                           "bad name.service loaded active running Ignore me\n"
                           "failed.service loaded failed failed A failed service\n",
                )
            result = MODULE.inventory(runtime, pid1, str(binary), runner)
            self.assertEqual(result["status"], "observed")
            self.assertEqual(result["service_count"], 2)
            self.assertEqual(result["failed_count"], 1)
            self.assertEqual(result["services"][0]["unit"], "ssh.service")
            self.assertEqual(result["malformed_rows"], 2)
            self.assertEqual(calls[0][1]["timeout"], MODULE.TIMEOUT_SECONDS)
            self.assertEqual(calls[0][1]["stdin"], subprocess.DEVNULL)
            self.assertEqual(calls[0][1]["env"], {"PATH": "/usr/bin:/bin", "LANG": "C"})

    def test_reports_timeout_without_fabricating_empty_healthy_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "systemd"
            runtime.mkdir()
            pid1 = root / "comm"
            pid1.write_text("systemd\n", encoding="utf-8")
            binary = root / "systemctl"
            binary.write_text("", encoding="utf-8")
            def runner(*args, **kwargs):
                raise subprocess.TimeoutExpired("systemctl", MODULE.TIMEOUT_SECONDS)
            result = MODULE.inventory(runtime, pid1, str(binary), runner)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["reason"], "systemctl-timeout")
            self.assertFalse(result["available"])

    def test_rejects_missing_systemctl(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "systemd"
            runtime.mkdir()
            pid1 = root / "comm"
            pid1.write_text("systemd\n", encoding="utf-8")
            result = MODULE.inventory(runtime, pid1, str(root / "missing"))
            self.assertEqual(result["reason"], "systemctl-not-found")


if __name__ == "__main__":
    unittest.main()
