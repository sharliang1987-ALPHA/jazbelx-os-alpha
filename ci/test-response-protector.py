#!/usr/bin/env python3
"""Tests for AES-256-GCM response protection and fail-closed defaults."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))

from response_protector import (
    AESGCMResponseProtector,
    ResponseProtectionError,
    UnavailableResponseProtector,
    require_protected_response,
)


class ResponseProtectorTests(unittest.TestCase):
    def setUp(self):
        self.old_key = b"O" * 32
        self.new_key = b"N" * 32
        self.aad = b"refresh|session-1|device-1|family-1"
        self.secret = b'{"access_token":"secret","refresh_token":"secret2"}'

    def test_missing_and_default_protector_fail_closed(self):
        with self.assertRaises(ResponseProtectionError):
            require_protected_response(None, self.secret, self.aad)
        with self.assertRaises(ResponseProtectionError):
            UnavailableResponseProtector().seal(self.secret, self.aad)

    def test_aes_gcm_round_trip_and_ciphertext_not_plaintext(self):
        protector = AESGCMResponseProtector({"k1": self.old_key}, "k1")
        key_id, ciphertext = require_protected_response(protector, self.secret, self.aad)
        self.assertEqual(key_id, "k1")
        self.assertNotEqual(ciphertext, self.secret)
        self.assertEqual(protector.open(ciphertext, self.aad), self.secret)

    def test_fresh_nonce_produces_distinct_ciphertexts(self):
        protector = AESGCMResponseProtector({"k1": self.old_key}, "k1")
        first = protector.seal(self.secret, self.aad)
        second = protector.seal(self.secret, self.aad)
        self.assertNotEqual(first, second)
        self.assertEqual(protector.open(first, self.aad), self.secret)
        self.assertEqual(protector.open(second, self.aad), self.secret)

    def test_tampering_and_wrong_associated_data_fail_authentication(self):
        protector = AESGCMResponseProtector({"k1": self.old_key}, "k1")
        ciphertext = protector.seal(self.secret, self.aad)
        tampered = ciphertext[:-1] + bytes((ciphertext[-1] ^ 1,))
        with self.assertRaises(ResponseProtectionError):
            protector.open(tampered, self.aad)
        with self.assertRaises(ResponseProtectionError):
            protector.open(ciphertext, b"other-session")

    def test_previous_key_can_decrypt_during_rotation_overlap(self):
        old = AESGCMResponseProtector({"k1": self.old_key}, "k1")
        ciphertext = old.seal(self.secret, self.aad)
        overlap = AESGCMResponseProtector({"k1": self.old_key, "k2": self.new_key}, "k2")
        self.assertEqual(overlap.key_id, "k2")
        self.assertEqual(overlap.open(ciphertext, self.aad), self.secret)
        self.assertEqual(overlap.open(overlap.seal(self.secret, self.aad), self.aad),
                         self.secret)

    def test_retired_or_unknown_key_fails_closed(self):
        old = AESGCMResponseProtector({"k1": self.old_key}, "k1")
        ciphertext = old.seal(self.secret, self.aad)
        retired = AESGCMResponseProtector({"k2": self.new_key}, "k2")
        with self.assertRaises(ResponseProtectionError):
            retired.open(ciphertext, self.aad)

    def test_invalid_key_material_rejected(self):
        with self.assertRaises(ResponseProtectionError):
            AESGCMResponseProtector({"weak": b"short"}, "weak")
        with self.assertRaises(ResponseProtectionError):
            AESGCMResponseProtector({"k1": self.old_key}, "missing")


if __name__ == "__main__":
    unittest.main(verbosity=2)
