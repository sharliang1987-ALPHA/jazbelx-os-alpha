#!/usr/bin/env python3
"""Dependency-free tests for ALPHA's expiring spoken challenge-response."""
import importlib.util
import pathlib
import sys
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_voice_challenge.py"
spec = importlib.util.spec_from_file_location("alpha_voice_challenge", MODULE)
challenge_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = challenge_module
spec.loader.exec_module(challenge_module)


class VoiceChallengeTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.manager = challenge_module.VoiceChallengeManager(
            ttl_seconds=8,
            max_attempts=2,
            phrases=("luna azul siete", "rio claro cuatro", "nube verde nueve", "sol dorado dos"),
            clock=lambda: self.now,
            chooser=lambda phrases: phrases[0],
        )

    def test_dynamic_phrase_is_accepted_and_consumed(self):
        challenge = self.manager.begin()
        result = self.manager.verify(challenge.challenge_id, "Luna azul, siete.")
        self.assertTrue(result.passed)
        self.assertFalse(self.manager.verify(challenge.challenge_id, challenge.phrase).passed)

    def test_wrong_phrase_uses_bounded_attempts(self):
        challenge = self.manager.begin()
        first = self.manager.verify(challenge.challenge_id, "otra frase")
        self.assertFalse(first.passed)
        self.assertIn("1 intentos", first.reason)
        second = self.manager.verify(challenge.challenge_id, "otra frase")
        self.assertFalse(second.passed)
        self.assertIn("bloqueado", second.reason)
        self.assertFalse(self.manager.verify(challenge.challenge_id, challenge.phrase).passed)

    def test_expired_challenge_is_rejected(self):
        challenge = self.manager.begin()
        self.now += 9
        result = self.manager.verify(challenge.challenge_id, challenge.phrase)
        self.assertFalse(result.passed)
        self.assertIn("expiró", result.reason)

    def test_old_challenge_is_invalidated_by_new_one(self):
        old = self.manager.begin()
        new = self.manager.begin()
        self.assertFalse(self.manager.verify(old.challenge_id, old.phrase).passed)
        self.assertTrue(self.manager.verify(new.challenge_id, new.phrase).passed)

    def test_challenge_id_must_match(self):
        challenge = self.manager.begin()
        self.assertFalse(self.manager.verify("wrong-id", challenge.phrase).passed)

    def test_cancel_invalidates_challenge(self):
        challenge = self.manager.begin()
        self.manager.cancel()
        self.assertFalse(self.manager.verify(challenge.challenge_id, challenge.phrase).passed)

    def test_invalid_configuration_is_rejected(self):
        with self.assertRaises(challenge_module.VoiceChallengeError):
            challenge_module.VoiceChallengeManager(ttl_seconds=1)
        with self.assertRaises(challenge_module.VoiceChallengeError):
            challenge_module.VoiceChallengeManager(max_attempts=4)
        with self.assertRaises(challenge_module.VoiceChallengeError):
            challenge_module.VoiceChallengeManager(phrases=("same", "same", "same", "same"))

    def test_selector_cannot_return_unapproved_phrase(self):
        manager = challenge_module.VoiceChallengeManager(
            phrases=("luna azul siete", "rio claro cuatro", "nube verde nueve", "sol dorado dos"),
            chooser=lambda _phrases: "frase no autorizada",
        )
        with self.assertRaises(challenge_module.VoiceChallengeError):
            manager.begin()


if __name__ == "__main__":
    unittest.main(verbosity=2)
