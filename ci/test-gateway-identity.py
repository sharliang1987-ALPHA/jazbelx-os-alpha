#!/usr/bin/env python3
"""Tests for ALPHA fail-closed authentication and scope authorization."""
import sys
import unittest
import tempfile
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from gateway_identity import (
    GatewayAuthenticator, VerifiedIdentity, AuthenticationError,
    AuthorizationError, require_scope, require_project_access,
)
from session_store import SessionStore
from jwt_hs256 import HS256IdentityVerifier


class FakeVerifier:
    def __init__(self, identity=None, error=None):
        self.identity, self.error = identity, error

    def verify_access_token(self, token):
        if self.error:
            raise self.error
        return self.identity


class FakeSessions:
    def __init__(self, active=True, scopes=None):
        self.active = active
        self.scopes = frozenset(scopes or {"projects:read"})

    def is_session_active(self, user_id, session_id, device_id, now=None):
        return self.active

    def get_session_scopes(self, user_id, session_id, device_id):
        return self.scopes


def identity(**changes):
    values = dict(subject="user-1", issuer="https://identity.example",
                  audience="alpha-gateway", expires_at=2000, not_before=900,
                  session_id="session-1", device_id="device-1",
                  scopes=frozenset({"projects:read"}))
    values.update(changes)
    return VerifiedIdentity(**values)



def signed_hs256_token(key, claims):
    def segment(value):
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    header = segment({"alg": "HS256", "typ": "JWT"})
    payload = segment(claims)
    signing_input = (header + "." + payload).encode("ascii")
    signature = hmac.new(key, signing_input, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return header + "." + payload + "." + encoded_signature


class GatewayIdentityTests(unittest.TestCase):
    def test_missing_verifier_fails_closed(self):
        auth = GatewayAuthenticator(None, FakeSessions(), "https://identity.example",
                                    "alpha-gateway")
        with self.assertRaises(AuthenticationError):
            auth.authenticate("Bearer anything", now=1000)

    def test_missing_bearer_rejected(self):
        auth = GatewayAuthenticator(FakeVerifier(identity()), FakeSessions(),
                                    "https://identity.example", "alpha-gateway")
        with self.assertRaises(AuthenticationError):
            auth.authenticate(None, now=1000)

    def test_valid_verified_identity_accepted(self):
        auth = GatewayAuthenticator(FakeVerifier(identity()), FakeSessions(),
                                    "https://identity.example", "alpha-gateway")
        result = auth.authenticate("Bearer signed-token", now=1000)
        self.assertEqual(result.subject, "user-1")

    def test_token_cannot_expand_persisted_session_scopes(self):
        auth = GatewayAuthenticator(
            FakeVerifier(identity(scopes=frozenset({"projects:read", "approvals:decide"}))),
            FakeSessions(scopes={"projects:read"}), "https://identity.example",
            "alpha-gateway")
        with self.assertRaises(AuthenticationError):
            auth.authenticate("Bearer signed-token", now=1000)


    def test_gateway_uses_real_session_store_persisted_scopes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "gateway-integration.sqlite3")
            import sqlite3
            with sqlite3.connect(store.database) as db:
                db.execute(
                    "INSERT INTO devices(id,user_id,platform,status,created_at) "
                    "VALUES('trusted-device','user-1','alpha-desktop','active',900)"
                )
            issued = store.issue_pairing_code("user-1", "alpha-mobile", now=1000)
            store.consume_pairing_code(
                issued["pairing_code"], "mobile-device", "alpha-mobile", now=1001
            )
            paired = store.confirm_pending_device(
                "user-1", "trusted-device", "mobile-device", now=1002
            )
            elevated = identity(
                session_id=paired["session_id"], device_id=paired["device_id"],
                scopes=frozenset({"projects:read", "approvals:decide"}),
            )
            auth = GatewayAuthenticator(
                FakeVerifier(elevated), store,
                "https://identity.example", "alpha-gateway"
            )
            with self.assertRaises(AuthenticationError):
                auth.authenticate("Bearer signed-token", now=1003)
            limited = identity(
                session_id=paired["session_id"], device_id=paired["device_id"],
                scopes=frozenset({"projects:read"}),
            )
            accepted = GatewayAuthenticator(
                FakeVerifier(limited), store,
                "https://identity.example", "alpha-gateway"
            ).authenticate("Bearer signed-token", now=1003)
            self.assertEqual(accepted.session_id, paired["session_id"])


    def test_gateway_end_to_end_with_hs256_verifier_and_real_session_store(self):
        key = b"alpha-integration-test-key-at-least-32-bytes"
        now = int(time.time())
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "gateway-hs256.sqlite3")
            import sqlite3
            with sqlite3.connect(store.database) as db:
                db.execute(
                    "INSERT INTO devices(id,user_id,platform,status,created_at) "
                    "VALUES('trusted-hs','user-1','alpha-desktop','active',?)",
                    (now - 10,),
                )
            issued = store.issue_pairing_code("user-1", "alpha-mobile", now=now)
            store.consume_pairing_code(
                issued["pairing_code"], "mobile-hs", "alpha-mobile", now=now + 1
            )
            paired = store.confirm_pending_device(
                "user-1", "trusted-hs", "mobile-hs", now=now + 2
            )
            claims = {
                "iss": "https://identity.example", "aud": "alpha-gateway",
                "sub": "user-1", "sid": paired["session_id"],
                "did": paired["device_id"], "exp": now + 300,
                "nbf": now, "scope": ["projects:read"],
            }
            bearer = "Bearer " + signed_hs256_token(key, claims)
            verifier = HS256IdentityVerifier(
                key, "https://identity.example", "alpha-gateway"
            )
            auth = GatewayAuthenticator(
                verifier, store, "https://identity.example", "alpha-gateway"
            )
            result = auth.authenticate(bearer, now=now + 3)
            self.assertEqual(result.subject, "user-1")
            self.assertEqual(result.scopes, frozenset({"projects:read"}))

            claims["scope"] = ["projects:read", "approvals:decide"]
            elevated = "Bearer " + signed_hs256_token(key, claims)
            with self.assertRaises(AuthenticationError):
                auth.authenticate(elevated, now=now + 3)

    def test_wrong_audience_rejected(self):
        auth = GatewayAuthenticator(FakeVerifier(identity(audience="other")),
                                    FakeSessions(), "https://identity.example",
                                    "alpha-gateway")
        with self.assertRaises(AuthenticationError):
            auth.authenticate("Bearer signed-token", now=1000)

    def test_revoked_session_rejected(self):
        auth = GatewayAuthenticator(FakeVerifier(identity()), FakeSessions(False),
                                    "https://identity.example", "alpha-gateway")
        with self.assertRaises(AuthenticationError):
            auth.authenticate("Bearer signed-token", now=1000)

    def test_scope_and_project_owner_are_both_required(self):
        principal = identity()
        require_scope(principal, "projects:read")
        with self.assertRaises(AuthorizationError):
            require_scope(principal, "projects:write")
        with self.assertRaises(AuthorizationError):
            require_project_access(principal, "different-user", "projects:read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
