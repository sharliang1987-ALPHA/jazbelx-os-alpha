#!/usr/bin/env python3
"""Tests for the non-executing ALPHA command policy planner."""
import importlib.util
from pathlib import Path
import unittest

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-command-policy.py"
SPEC = importlib.util.spec_from_file_location("alpha_command_policy", MODULE)
POLICY = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(POLICY)


class CommandPolicyTests(unittest.TestCase):
    def request(self, **overrides):
        data = {"request_id": "req-001", "action": "system.status", "origin": "text"}
        data.update(overrides)
        return POLICY.plan_request(data)

    def test_read_only_status_needs_no_approval(self):
        result = self.request()
        self.assertEqual(result["decision"], "allow-read-only-planning")
        self.assertFalse(result["approval_required"])
        self.assertEqual(result["execution"], "not-executed")

    def test_unknown_action_is_rejected_not_shell_executed(self):
        result = self.request(action="shell.exec")
        self.assertEqual(result["decision"], "rejected")
        self.assertEqual(result["reason"], "action-not-in-allowlist")

    def test_voice_requires_transcript(self):
        result = self.request(origin="voice")
        self.assertEqual(result["reason"], "voice-transcript-required")

    def test_voice_requires_transcript_confirmation(self):
        result = self.request(origin="voice", transcript="Abre el navegador")
        self.assertEqual(result["decision"], "needs-user-confirmation")

    def test_confirmed_voice_read_only_can_be_planned(self):
        result = self.request(
            origin="voice", transcript="Alpha, informa el estado",
            transcript_confirmed=True,
        )
        self.assertEqual(result["decision"], "allow-read-only-planning")

    def test_reversible_action_requires_target_and_authorization(self):
        missing = self.request(action="application.open")
        self.assertEqual(missing["reason"], "explicit-target-required")
        planned = self.request(action="application.open", target="browser")
        self.assertEqual(planned["decision"], "requires-scoped-authorization")
        self.assertTrue(planned["approval_required"])

    def test_privileged_action_requires_explicit_scoped_approval(self):
        result = self.request(action="service.restart", target="network-manager")
        self.assertEqual(result["decision"], "requires-explicit-privileged-approval")
        self.assertEqual(result["approval_scope"]["single_use"], True)

    def test_destructive_action_requires_separate_exact_confirmation(self):
        result = self.request(action="storage.format", target="disk-serial-123")
        self.assertEqual(result["decision"], "blocked-pending-separate-confirmation")
        self.assertEqual(result["execution"], "not-executed")

    def test_destructive_confirmation_does_not_execute_by_itself(self):
        result = self.request(
            action="storage.format", target="disk-serial-123",
            destructive_confirmation={
                "action": "storage.format", "target": "disk-serial-123",
                "confirmed": True,
            },
        )
        self.assertEqual(result["decision"], "requires-explicit-privileged-approval")
        self.assertEqual(result["execution"], "not-executed")

    def test_invalid_target_identifier_is_rejected(self):
        result = self.request(action="application.open", target="../../etc/passwd")
        self.assertEqual(result["reason"], "invalid-target-identifier")

    def test_invalid_request_id_raises(self):
        with self.assertRaises(ValueError):
            self.request(request_id="")

if __name__ == "__main__":
    unittest.main()
