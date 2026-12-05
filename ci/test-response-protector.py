#!/usr/bin/env python3
"""Contract tests only; TestProtector is NOT cryptography and is never production-safe."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))

from response_protector import (
    ResponseProtectionError,
    UnavailableResponseProtector,
    require_protected_response,
)


class TestProtector:
    """Deterministic test double; intentionally provides no confidentiality."""
    key_id = "test-only"

    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes:
        return b"TEST-ONLY:" + len(associated_data).to_bytes(2, "big") + plaintext

    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes:
        prefix = b"TEST-ONLY:" + len(associated_data).to_bytes(2, "big")
        if not ciphertext.startswith(prefix):
            raise ValueError("test fixture authentication mismatch")
        return ciphertext[len(prefix):]


class ResponseProtectorContractTests(unittest.TestCase):
    def test_missing_protector_fails_closed(self):
        with self.assertRaises(ResponseProtectionError):
            require_protected_response(None, b'{"access_token":"secret"}', b"refresh")

    def test_default_protector_fails_closed(self):
        protector = UnavailableResponseProtector()
        with self.assertRaises(ResponseProtectionError):
            require_protected_response(protector, b"secret", b"session")

    def test_protector_output_is_not_plaintext(self):
        plaintext = b'{"access_token":"secret","refresh_token":"secret2"}'
        key_id, ciphertext = require_protected_response(
            TestProtector(), plaintext, b"session-id|device-id|refresh"
        )
        self.assertEqual(key_id, "test-only")
        self.assertNotEqual(ciphertext, plaintext)
        self.assertEqual(
            TestProtector().open(ciphertext, b"session-id|device-id|refresh"),
            plaintext,
        )

    def test_invalid_key_identifier_rejected(self):
        class BadProtector(TestProtector):
            key_id = ""

        with self.assertRaises(ResponseProtectionError):
            require_protected_response(BadProtector(), b"secret", b"aad")

    def test_plaintext_output_rejected(self):
        class PlaintextProtector(TestProtector):
            def seal(self, plaintext, associated_data):
                return plaintext

        with self.assertRaises(ResponseProtectionError):
            require_protected_response(PlaintextProtector(), b"secret", b"aad")


if __name__ == "__main__":
    unittest.main(verbosity=2)
