#!/usr/bin/env python3
"""Dependency-free tests for ALPHA's multi-evidence voice-auth coordinator."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"
sys.path.insert(0, str(LIB))
identity_spec = importlib.util.spec_from_file_location("alpha_voice_identity", LIB / "alpha_voice_identity.py")
identity = importlib.util.module_from_spec(identity_spec)
sys.modules[identity_spec.name] = identity
identity_spec.loader.exec_module(identity)
spec = importlib.util.spec_from_file_location("alpha_voice_auth", LIB / "alpha_voice_auth.py")
auth = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = auth
spec.loader.exec_module(auth)

class VoiceAuthTests(unittest.TestCase):
    def setUp(self):
        self.template = identity.build_template(
            [[1.0, 0.0, 0.0], [0.99, 0.01, 0.0], [0.98, 0.02, 0.0]],
            owner_label="Shar", model_id="embedder-v1")
        self.challenge = auth.ChallengeResult(True, "ok")
        self.anti = auth.AntiSpoofAssessment("trusted-adapter-v1", True, 0.98, 0.8, 100.0)

    def run_auth(self, **overrides):
        values = dict(candidate_embedding=[1.0, 0.0, 0.0], template=self.template,
                      model_id="embedder-v1", similarity_threshold=0.8,
                      challenge=self.challenge, anti_spoof=self.anti, now=100.5)
        values.update(overrides)
        return auth.authenticate_voice(**values)

    def test_all_independent_evidence_passes(self):
        self.assertTrue(self.run_auth().authenticated)

    def test_challenge_failure_denies(self):
        result = self.run_auth(challenge=auth.ChallengeResult(False, "wrong phrase"))
        self.assertFalse(result.authenticated)
        self.assertIn("desafío", result.reason)

    def test_missing_anti_spoof_denies(self):
        self.assertFalse(self.run_auth(anti_spoof=None).authenticated)

    def test_failed_anti_spoof_denies(self):
        bad = auth.AntiSpoofAssessment("adapter", False, 0.2, 0.8, 100.0)
        self.assertFalse(self.run_auth(anti_spoof=bad).authenticated)

    def test_stale_or_future_anti_spoof_denies(self):
        self.assertFalse(self.run_auth(anti_spoof=auth.AntiSpoofAssessment(
            "adapter", True, 0.99, 0.8, 90.0, 2.0)).authenticated)
        self.assertFalse(self.run_auth(anti_spoof=auth.AntiSpoofAssessment(
            "adapter", True, 0.99, 0.8, 101.0, 2.0)).authenticated)

    def test_wrong_speaker_denies(self):
        self.assertFalse(self.run_auth(candidate_embedding=[0.0, 1.0, 0.0]).authenticated)

    def test_missing_template_denies(self):
        self.assertFalse(self.run_auth(template=None).authenticated)

    def test_sensitive_action_requires_second_factor_and_confirmation(self):
        decision = self.run_auth()
        self.assertFalse(auth.authorize_action(
            decision, explicit_confirmation=True, second_factor_verified=False)[0])
        self.assertFalse(auth.authorize_action(
            decision, explicit_confirmation=False, second_factor_verified=True)[0])
        self.assertTrue(auth.authorize_action(
            decision, explicit_confirmation=True, second_factor_verified=True)[0])

    def test_untrusted_or_malformed_anti_spoof_data_denies(self):
        bad = auth.AntiSpoofAssessment("", True, 0.99, 0.8, 100.0)
        self.assertFalse(self.run_auth(anti_spoof=bad).authenticated)
        bad = auth.AntiSpoofAssessment("adapter", True, float("nan"), 0.8, 100.0)
        self.assertFalse(self.run_auth(anti_spoof=bad).authenticated)

if __name__ == "__main__":
    unittest.main(verbosity=2)
