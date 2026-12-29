#!/usr/bin/env python3
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/guardian/guardian.py"
SPEC = importlib.util.spec_from_file_location("alpha_guardian", MODULE)
guardian = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guardian)


class GuardianPolicyTests(unittest.TestCase):
    def test_policy_accepts_only_service_units(self):
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.json"
            policy.write_text(json.dumps({
                "units": ["lightdm.service", "NetworkManager.service"],
                "max_restarts_per_hour": 2,
            }))
            self.assertEqual(len(guardian.load_policy(policy)["units"]), 2)

    def test_policy_rejects_non_service_and_shell_metacharacters(self):
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.json"
            for unit in ["bash", "bad.service;touch /tmp/pwned", "../x.service"]:
                policy.write_text(json.dumps({"units": [unit], "max_restarts_per_hour": 2}))
                with self.assertRaises(ValueError):
                    guardian.load_policy(policy)

    def test_policy_bounds_restart_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.json"
            policy.write_text(json.dumps({"units": ["lightdm.service"], "max_restarts_per_hour": 99}))
            with self.assertRaises(ValueError):
                guardian.load_policy(policy)

    def test_inactive_or_active_service_is_not_restarted(self):
        with patch.object(guardian, "unit_state", return_value="not-failed"), \
             patch.object(guardian, "_run_systemctl") as command:
            self.assertEqual(guardian.repair_failed_unit("lightdm.service", 2, now=1000), "healthy-or-not-failed")
            command.assert_not_called()

    def test_restart_budget_blocks_third_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            guardian.STATE_DIR = Path(directory)
            guardian._write_attempts("lightdm.service", [100.0, 200.0])
            with patch.object(guardian, "unit_state", return_value="failed"), \
                 patch.object(guardian, "_run_systemctl") as command:
                result = guardian.repair_failed_unit("lightdm.service", 2, now=300.0)
                self.assertEqual(result, "restart-limit-reached")
                command.assert_not_called()

    def test_systemctl_uses_argument_vector_not_shell(self):
        with patch.object(guardian.subprocess, "run") as run:
            guardian._run_systemctl("is-failed", "lightdm.service")
            args, kwargs = run.call_args
            self.assertEqual(args[0], ["/usr/bin/systemctl", "is-failed", "lightdm.service"])
            self.assertFalse(kwargs.get("shell", False))

    def test_failed_service_restart_is_recorded_and_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            previous_state_dir = guardian.STATE_DIR
            guardian.STATE_DIR = Path(directory)
            try:
                with patch.object(guardian, "unit_state", side_effect=["failed", "not-failed"]), \
                     patch.object(guardian, "_run_systemctl", return_value=type("Result", (), {"returncode": 0, "stderr": ""})()) as command, \
                     patch.object(guardian.time, "sleep"):
                    result = guardian.repair_failed_unit("lightdm.service", 2, now=1000.0)
                self.assertEqual(result, "restart-requested")
                command.assert_called_once_with("restart", "lightdm.service")
                self.assertEqual(guardian._read_attempts("lightdm.service", 1001.0), [1000.0])
            finally:
                guardian.STATE_DIR = previous_state_dir

    def test_restart_failure_is_not_reported_as_recovered(self):
        with tempfile.TemporaryDirectory() as directory:
            previous_state_dir = guardian.STATE_DIR
            guardian.STATE_DIR = Path(directory)
            try:
                failed = type("Result", (), {"returncode": 1, "stderr": "unit failed"})()
                with patch.object(guardian, "unit_state", return_value="failed"), \
                     patch.object(guardian, "_run_systemctl", return_value=failed):
                    result = guardian.repair_failed_unit("lightdm.service", 2, now=2000.0)
                self.assertEqual(result, "restart-failed")
                self.assertEqual(guardian._read_attempts("lightdm.service", 2001.0), [2000.0])
            finally:
                guardian.STATE_DIR = previous_state_dir

    def test_invalid_json_policy_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "policy.json"
            policy.write_text("{invalid")
            with self.assertRaises(json.JSONDecodeError):
                guardian.load_policy(policy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
