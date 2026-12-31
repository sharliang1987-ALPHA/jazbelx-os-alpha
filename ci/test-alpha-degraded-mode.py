#!/usr/bin/env python3
"""Fault-isolation policy tests for ALPHA; no external dependencies."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_degraded_mode.py"
spec = importlib.util.spec_from_file_location("alpha_degraded_mode", MODULE)
mode = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = mode
spec.loader.exec_module(mode)


class DegradedModeTests(unittest.TestCase):
    def snapshot(self):
        H = mode.CapabilityHealth
        return {
            "core": H.healthy(),
            "voice": H.healthy(),
            "authorization": H.healthy(),
            "guardian": H.healthy(),
            "memory": H.healthy(),
            "network": H.healthy(),
        }

    def test_voice_failure_does_not_block_text_or_core(self):
        state = self.snapshot()
        state["voice"] = mode.CapabilityHealth.unavailable("mic disconnected")
        self.assertTrue(mode.system_operational(state))
        self.assertTrue(mode.can_handle_text(state).allowed)
        self.assertFalse(mode.can_handle_voice(state).allowed)

    def test_authorization_failure_blocks_sensitive_but_not_text(self):
        state = self.snapshot()
        state["authorization"] = mode.CapabilityHealth.unavailable("auth provider down")
        self.assertTrue(mode.can_handle_text(state).allowed)
        self.assertFalse(mode.can_execute_sensitive(state).allowed)

    def test_guardian_failure_blocks_sensitive_but_not_core(self):
        state = self.snapshot()
        state["guardian"] = mode.CapabilityHealth.degraded("monitor delayed")
        self.assertTrue(mode.can_handle_text(state).allowed)
        self.assertFalse(mode.can_execute_sensitive(state).allowed)

    def test_optional_memory_and_network_failures_are_isolated(self):
        state = self.snapshot()
        state["memory"] = mode.CapabilityHealth.unavailable()
        state["network"] = mode.CapabilityHealth.unavailable()
        self.assertTrue(mode.can_handle_text(state).allowed)
        self.assertTrue(mode.can_handle_voice(state).allowed)

    def test_core_failure_stops_all_execution_paths(self):
        state = self.snapshot()
        state["core"] = mode.CapabilityHealth.unavailable("runtime crashed")
        self.assertFalse(mode.system_operational(state))
        self.assertFalse(mode.can_handle_text(state).allowed)
        self.assertFalse(mode.can_handle_voice(state).allowed)
        self.assertFalse(mode.can_execute_sensitive(state).allowed)

    def test_missing_or_invalid_health_fails_closed_for_required_services(self):
        self.assertFalse(mode.can_handle_text({}).allowed)
        state = self.snapshot()
        del state["authorization"]
        self.assertFalse(mode.can_execute_sensitive(state).allowed)

    def test_summary_is_stable_and_does_not_mutate_input(self):
        state = self.snapshot()
        state["voice"] = mode.CapabilityHealth.degraded("intermittent")
        before = dict(state)
        summary = mode.capability_summary(state)
        self.assertEqual(summary["voice"], "degraded")
        self.assertEqual(state, before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
