"""Regression tests for isolated capability recovery policy."""
import importlib.util
from pathlib import Path
import sys
import unittest

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_capability_supervisor.py"
spec = importlib.util.spec_from_file_location("alpha_capability_supervisor", MODULE)
supervisor_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = supervisor_module
spec.loader.exec_module(supervisor_module)

CapabilitySupervisor = supervisor_module.CapabilitySupervisor
RecoveryPolicy = supervisor_module.RecoveryPolicy
SupervisorState = supervisor_module.SupervisorState


class Clock:
    def __init__(self):
        self.now = 0.0
    def __call__(self):
        return self.now
    def advance(self, seconds):
        self.now += seconds


class CapabilitySupervisorTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.supervisor = CapabilitySupervisor(
            {"voice": RecoveryPolicy(max_attempts=2, cooldown_seconds=20, retry_delays=(2, 5))},
            clock=self.clock,
        )

    def test_capabilities_are_isolated(self):
        self.supervisor.report_failure("voice", "microphone disconnected")
        self.assertEqual(self.supervisor.status("voice").state, SupervisorState.DEGRADED)
        self.assertEqual(self.supervisor.status("core").state, SupervisorState.HEALTHY)
        self.assertFalse(self.supervisor.retry_due("voice"))
        self.clock.advance(2)
        self.assertTrue(self.supervisor.retry_due("voice"))

    def test_attempts_are_explicit_and_bounded(self):
        self.supervisor.report_failure("voice", "initial microphone fault")
        self.clock.advance(2)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        self.assertFalse(self.supervisor.begin_attempt("voice"))
        self.supervisor.report_failure("voice", "device still unavailable")
        self.clock.advance(5)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        self.supervisor.report_failure("voice", "second recovery failed")
        self.assertEqual(self.supervisor.status("voice").state, SupervisorState.OPEN)
        self.assertFalse(self.supervisor.retry_due("voice"))
        self.clock.advance(20)
        self.assertTrue(self.supervisor.retry_due("voice"))

    def test_cooldown_probe_is_bounded_again(self):
        self.supervisor.report_failure("voice", "initial microphone fault")
        self.clock.advance(2)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        self.supervisor.report_failure("voice", "failure one")
        self.clock.advance(5)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        self.supervisor.report_failure("voice", "failure two")
        self.clock.advance(20)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        self.assertEqual(self.supervisor.status("voice").attempts, 1)

    def test_success_resets_circuit(self):
        self.supervisor.report_failure("voice", "initial microphone fault")
        self.clock.advance(2)
        self.assertTrue(self.supervisor.begin_attempt("voice"))
        status = self.supervisor.report_success("voice", "microphone restored")
        self.assertEqual(status.state, SupervisorState.HEALTHY)
        self.assertEqual(status.attempts, 0)
        self.assertEqual(status.failures, 0)
        self.assertFalse(self.supervisor.retry_due("voice"))

    def test_unknown_capability_uses_safe_default_policy(self):
        status = self.supervisor.report_failure("memory", "store offline")
        self.assertEqual(status.state, SupervisorState.DEGRADED)
        self.assertEqual(self.supervisor.status("core").state, SupervisorState.HEALTHY)

    def test_invalid_policy_rejected(self):
        invalid = (
            {"max_attempts": 0},
            {"max_attempts": True},
            {"cooldown_seconds": float("inf")},
            {"cooldown_seconds": True},
            {"cooldown_seconds": "30"},
            {"retry_delays": ()},
            {"retry_delays": [1, 2]},
            {"retry_delays": (1, float("nan"))},
            {"retry_delays": (True, 2)},
            {"retry_delays": ("2", 5)},
        )
        for values in invalid:
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    RecoveryPolicy(**values)

    def test_valid_zero_delay_policy_is_supported(self):
        policy = RecoveryPolicy(max_attempts=1, cooldown_seconds=0, retry_delays=(0,))
        supervisor = CapabilitySupervisor({"voice": policy}, clock=self.clock)
        supervisor.report_failure("voice", "test")
        self.assertTrue(supervisor.begin_attempt("voice"))

    def test_invalid_policy_rejected(self):
        with self.assertRaises(ValueError):
            RecoveryPolicy(max_attempts=0)
        with self.assertRaises(ValueError):
            RecoveryPolicy(cooldown_seconds=float("inf"))

    def test_snapshot_is_sorted_and_read_only(self):
        self.supervisor.report_failure("voice", "mic")
        self.supervisor.report_failure("memory", "db")
        snapshot = self.supervisor.snapshot()
        self.assertEqual(list(snapshot), ["memory", "voice"])
        self.assertEqual(self.supervisor.status("voice").failures, 1)


if __name__ == "__main__":
    unittest.main()
