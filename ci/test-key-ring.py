#!/usr/bin/env python3
"""Key-ring rotation and retired-key rejection tests."""
import base64
import hashlib
import hmac
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from gateway_identity import AuthenticationError
from jwt_hs256 import HS256IdentityVerifier
from key_ring import HS256KeyRing, KeyRingConfigurationError

OLD = b"alpha-old-signing-key-material-at-least-32-bytes"
NEW = b"alpha-new-signing-key-material-at-least-32-bytes"


def make_token(kid, key):
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT", "kid": kid}
    claims = {"iss": "https://identity.alpha.test", "aud": "alpha-gateway",
              "sub": "user-1", "sid": "session-1", "did": "device-1",
              "iat": now, "nbf": now - 1, "exp": now + 300,
              "scope": ["projects:read"]}
    def enc(value):
        raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    signing = enc(header) + "." + enc(claims)
    signature = hmac.new(key, signing.encode("ascii"), hashlib.sha256).digest()
    return signing + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode()


class KeyRingTests(unittest.TestCase):
    def test_rotation_accepts_old_and_new_during_overlap(self):
        initial = HS256KeyRing({"key-old": OLD}, "key-old")
        rotated = initial.rotate("key-new", NEW)
        verifier = HS256IdentityVerifier(
            None, "https://identity.alpha.test", "alpha-gateway", key_ring=rotated
        )
        self.assertEqual(verifier.verify_access_token(make_token("key-old", OLD)).subject, "user-1")
        self.assertEqual(verifier.verify_access_token(make_token("key-new", NEW)).subject, "user-1")

    def test_retired_key_is_rejected(self):
        rotated = HS256KeyRing({"key-old": OLD}, "key-old").rotate("key-new", NEW)
        retired = rotated.retire("key-old")
        verifier = HS256IdentityVerifier(
            None, "https://identity.alpha.test", "alpha-gateway", key_ring=retired
        )
        with self.assertRaises(AuthenticationError):
            verifier.verify_access_token(make_token("key-old", OLD))
        self.assertEqual(verifier.verify_access_token(make_token("key-new", NEW)).subject, "user-1")

    def test_active_key_cannot_be_retired(self):
        ring = HS256KeyRing({"key-old": OLD}, "key-old")
        with self.assertRaises(KeyRingConfigurationError):
            ring.retire("key-old")

    def test_duplicate_key_id_and_weak_key_rejected(self):
        ring = HS256KeyRing({"key-old": OLD}, "key-old")
        with self.assertRaises(KeyRingConfigurationError):
            ring.rotate("key-old", NEW)
        with self.assertRaises(KeyRingConfigurationError):
            ring.rotate("key-new", b"short")


if __name__ == "__main__":
    unittest.main(verbosity=2)
