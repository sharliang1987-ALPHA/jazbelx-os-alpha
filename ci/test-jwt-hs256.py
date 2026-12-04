#!/usr/bin/env python3
"""Abuse-case tests for ALPHA's strict HS256 JWT verifier."""
import base64
import hashlib
import hmac
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from gateway_identity import AuthenticationError
from jwt_hs256 import HS256IdentityVerifier

KEY = b"alpha-test-key-material-at-least-32-bytes-long"


def enc(value):
    raw = value if isinstance(value, bytes) else json.dumps(
        value, separators=(",", ":")
    ).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def token(claims=None, header=None, key=KEY):
    now = int(time.time())
    body = {
        "iss": "https://identity.alpha.test", "aud": "alpha-gateway",
        "sub": "user-1", "sid": "session-1", "did": "device-1",
        "exp": now + 300, "nbf": now - 1,
        "scope": ["projects:read"],
    }
    body.update(claims or {})
    head = {"alg": "HS256", "typ": "JWT"}
    head.update(header or {})
    signing = (enc(head) + "." + enc(body)).encode("ascii")
    signature = hmac.new(key, signing, hashlib.sha256).digest()
    return signing.decode() + "." + enc(signature)


class HS256VerifierTests(unittest.TestCase):
    def setUp(self):
        self.verifier = HS256IdentityVerifier(
            KEY, "https://identity.alpha.test", "alpha-gateway"
        )

    def test_valid_token_returns_verified_identity(self):
        identity = self.verifier.verify_access_token(token())
        self.assertEqual(identity.subject, "user-1")
        self.assertEqual(identity.scopes, frozenset({"projects:read"}))

    def test_tampered_signature_rejected(self):
        signed = token()
        tampered = signed[:-1] + ("A" if signed[-1] != "A" else "B")
        with self.assertRaises(AuthenticationError):
            self.verifier.verify_access_token(tampered)

    def test_none_and_unapproved_algorithms_rejected(self):
        for algorithm in ("none", "HS512", "RS256"):
            with self.subTest(algorithm=algorithm):
                with self.assertRaises(AuthenticationError):
                    self.verifier.verify_access_token(token(header={"alg": algorithm}))

    def test_unexpected_header_parameters_rejected(self):
        with self.assertRaises(AuthenticationError):
            self.verifier.verify_access_token(token(header={"kid": "attacker-key"}))

    def test_expired_and_future_not_before_rejected(self):
        now = int(time.time())
        for claims in ({"exp": now - 1}, {"nbf": now + 120}):
            with self.subTest(claims=claims):
                with self.assertRaises(AuthenticationError):
                    self.verifier.verify_access_token(token(claims))

    def test_wrong_issuer_and_audience_rejected(self):
        for claims in ({"iss": "https://evil.invalid"}, {"aud": "other-service"}):
            with self.subTest(claims=claims):
                with self.assertRaises(AuthenticationError):
                    self.verifier.verify_access_token(token(claims))

    def test_missing_identity_and_malformed_scopes_rejected(self):
        for claims in ({"sub": ""}, {"sid": None}, {"scope": [1]}):
            with self.subTest(claims=claims):
                with self.assertRaises(AuthenticationError):
                    self.verifier.verify_access_token(token(claims))

    def test_short_signing_key_rejected(self):
        with self.assertRaises(ValueError):
            HS256IdentityVerifier(b"short", "issuer", "audience")


if __name__ == "__main__":
    unittest.main(verbosity=2)
