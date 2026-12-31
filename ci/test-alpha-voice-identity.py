#!/usr/bin/env python3
"""Dependency-free tests for ALPHA's fail-closed speaker identity primitives."""
import importlib.util
import pathlib
import sys
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_voice_identity.py"
spec = importlib.util.spec_from_file_location("alpha_voice_identity", MODULE)
identity = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = identity
spec.loader.exec_module(identity)


class VoiceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.template = identity.build_template(
            [[1.0, 0.0, 0.0], [0.99, 0.01, 0.0], [0.98, 0.02, 0.0]],
            owner_label="Shar",
            model_id="ecapa-test-v1",
        )

    def test_enrollment_requires_three_samples(self):
        with self.assertRaisesRegex(identity.VoiceIdentityError, "al menos 3"):
            identity.build_template([[1.0, 0.0]], owner_label="Shar", model_id="test")

    def test_enrollment_rejects_mixed_embedding_dimensions(self):
        with self.assertRaisesRegex(identity.VoiceIdentityError, "mismo espacio"):
            identity.build_template([[1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0]],
                                    owner_label="Shar", model_id="test")

    def test_enrollment_rejects_non_finite_and_zero_vectors(self):
        for sample in ([[float("nan"), 1.0]], [[0.0, 0.0]]):
            with self.subTest(sample=sample), self.assertRaises(identity.VoiceIdentityError):
                identity.build_template(sample * 3, owner_label="Shar", model_id="test")

    def test_matching_speaker_passes_calibrated_threshold(self):
        result = identity.verify_embedding([1.0, 0.0, 0.0], self.template,
                                            model_id="ecapa-test-v1", threshold=0.8,
                                            liveness_passed=True)
        self.assertTrue(result.authenticated)
        self.assertGreaterEqual(result.score, 0.8)

    def test_nonmatching_speaker_is_rejected(self):
        result = identity.verify_embedding([0.0, 1.0, 0.0], self.template,
                                            model_id="ecapa-test-v1", threshold=0.8,
                                            liveness_passed=True)
        self.assertFalse(result.authenticated)

    def test_liveness_is_mandatory(self):
        result = identity.verify_embedding([1.0, 0.0, 0.0], self.template,
                                            model_id="ecapa-test-v1", threshold=0.8,
                                            liveness_passed=False)
        self.assertFalse(result.authenticated)
        self.assertIsNone(result.score)

    def test_model_version_must_match(self):
        result = identity.verify_embedding([1.0, 0.0, 0.0], self.template,
                                            model_id="different-model", threshold=0.8,
                                            liveness_passed=True)
        self.assertFalse(result.authenticated)

    def test_missing_enrollment_fails_closed(self):
        result = identity.verify_embedding([1.0, 0.0], None, model_id="test",
                                            threshold=0.8, liveness_passed=True)
        self.assertFalse(result.authenticated)

    def test_sensitive_action_requires_identity_confirmation_and_second_factor(self):
        verified = identity.VerificationResult(True, 0.99, True, "verified")
        self.assertFalse(identity.authorize_sensitive_action(
            verified, explicit_confirmation=False, second_factor_verified=True)[0])
        self.assertFalse(identity.authorize_sensitive_action(
            verified, explicit_confirmation=True, second_factor_verified=False)[0])
        self.assertTrue(identity.authorize_sensitive_action(
            verified, explicit_confirmation=True, second_factor_verified=True)[0])

    def test_sensitive_action_rejects_voice_only_authentication(self):
        voice_only = identity.VerificationResult(True, 0.99, True, "verified")
        allowed, _ = identity.authorize_sensitive_action(
            voice_only, explicit_confirmation=True, second_factor_verified=False)
        self.assertFalse(allowed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
