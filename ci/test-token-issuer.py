#!/usr/bin/env python3
"""Tests for server-derived ALPHA HS256 access-token issuance."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from gateway_identity import GatewayAuthenticator, AuthenticationError
from jwt_hs256 import HS256IdentityVerifier
from session_store import SessionStore
from token_issuer import HS256TokenIssuer, TokenIssuanceError

KEY = b"alpha-token-issuer-test-key-material-32-bytes-minimum"


class TokenIssuerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SessionStore(Path(self.tmp.name) / "issuer.sqlite3")
        import sqlite3
        with sqlite3.connect(self.store.database) as db:
            db.execute(
                "INSERT INTO devices(id,user_id,platform,status,created_at) "
                "VALUES('trusted','user-1','alpha-desktop','active',1)"
            )
        pending = self.store.issue_pairing_code("user-1", "alpha-mobile", now=10)
        self.store.consume_pairing_code(
            pending["pairing_code"], "mobile", "alpha-mobile", now=11
        )
        self.paired = self.store.confirm_pending_device(
            "user-1", "trusted", "mobile", now=12
        )
        self.test_now = int(time.time())
        self.issuer = HS256TokenIssuer(
            KEY, "https://identity.alpha.test", "alpha-gateway"
        )
        self.verifier = HS256IdentityVerifier(
            KEY, "https://identity.alpha.test", "alpha-gateway"
        )

    def test_issued_token_verifies_and_authenticates_with_real_store(self):
        issued = self.issuer.issue_access_token(
            self.store, "user-1", self.paired["session_id"], "mobile", now=self.test_now
        )
        self.assertEqual(issued["token_type"], "Bearer")
        self.assertEqual(issued["expires_in"], 600)
        auth = GatewayAuthenticator(
            self.verifier, self.store,
            "https://identity.alpha.test", "alpha-gateway"
        )
        identity = auth.authenticate("Bearer " + issued["access_token"], now=self.test_now + 1)
        self.assertEqual(identity.subject, "user-1")
        self.assertEqual(identity.device_id, "mobile")
        self.assertEqual(
            identity.scopes,
            frozenset({"device:read", "projects:read", "conversations:read", "events:read"})
        )

    def test_inactive_session_cannot_receive_access_token(self):
        self.store.revoke_device("user-1", "mobile", now=50)
        with self.assertRaises(TokenIssuanceError):
            self.issuer.issue_access_token(
                self.store, "user-1", self.paired["session_id"], "mobile", now=100
            )

    def test_wrong_user_or_device_cannot_receive_token(self):
        for user, device in (("other-user", "mobile"), ("user-1", "other-device")):
            with self.subTest(user=user, device=device):
                with self.assertRaises(TokenIssuanceError):
                    self.issuer.issue_access_token(
                        self.store, user, self.paired["session_id"], device, now=self.test_now
                    )

    def test_lifetime_is_capped_at_ten_minutes(self):
        with self.assertRaises(ValueError):
            HS256TokenIssuer(KEY, "issuer", "audience", lifetime_seconds=601)
        with self.assertRaises(ValueError):
            HS256TokenIssuer(KEY, "issuer", "audience", lifetime_seconds=0)

    def test_weak_key_rejected(self):
        with self.assertRaises(ValueError):
            HS256TokenIssuer(b"weak", "issuer", "audience")

    def test_client_cannot_supply_or_expand_scopes(self):
        issued = self.issuer.issue_access_token(
            self.store, "user-1", self.paired["session_id"], "mobile", now=self.test_now
        )
        identity = self.verifier.verify_access_token(issued["access_token"])
        self.assertNotIn("approvals:decide", identity.scopes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
