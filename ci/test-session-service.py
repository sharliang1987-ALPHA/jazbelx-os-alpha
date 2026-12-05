#!/usr/bin/env python3
"""Tests for ALPHA refresh orchestration and token rotation."""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from gateway_identity import GatewayAuthenticator
from jwt_hs256 import HS256IdentityVerifier
from session_store import InvalidRefreshToken, SessionStore
from token_issuer import HS256TokenIssuer
from session_service import SessionRefreshService

KEY = b"alpha-refresh-service-test-key-material-32-bytes"


class SessionRefreshServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SessionStore(Path(self.tmp.name) / "refresh.sqlite3")
        import sqlite3
        with sqlite3.connect(self.store.database) as db:
            db.execute(
                "INSERT INTO devices(id,user_id,platform,status,created_at) "
                "VALUES('trusted','user-1','alpha-desktop','active',1)"
            )
        self.now = int(time.time())
        pairing = self.store.issue_pairing_code("user-1", "alpha-mobile", now=self.now)
        self.store.consume_pairing_code(
            pairing["pairing_code"], "mobile", "alpha-mobile", now=self.now + 1
        )
        self.paired = self.store.confirm_pending_device(
            "user-1", "trusted", "mobile", now=self.now + 2
        )
        self.issuer = HS256TokenIssuer(KEY, "https://identity.alpha.test", "alpha-gateway")
        self.verifier = HS256IdentityVerifier(KEY, "https://identity.alpha.test", "alpha-gateway")
        self.service = SessionRefreshService(self.store, self.issuer)

    def test_refresh_rotates_token_and_returns_valid_access_token(self):
        result = self.service.refresh(self.paired["refresh_token"], now=self.now)
        self.assertTrue(result["refresh_token"])
        self.assertEqual(result["expires_in"], 600)
        auth = GatewayAuthenticator(
            self.verifier, self.store,
            "https://identity.alpha.test", "alpha-gateway"
        )
        identity = auth.authenticate("Bearer " + result["access_token"])
        self.assertEqual(identity.session_id, self.paired["session_id"])
        self.assertEqual(identity.device_id, "mobile")

    def test_old_refresh_reuse_revokes_family_and_session(self):
        result = self.service.refresh(self.paired["refresh_token"], now=self.now + 3)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh(self.paired["refresh_token"], now=self.now + 4)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh(result["refresh_token"], now=self.now + 5)

    def test_issuer_failure_rolls_back_refresh_rotation(self):
        class FailingIssuer:
            def issue_access_token(self, *args, **kwargs):
                raise RuntimeError("simulated signing failure")

        failing_service = SessionRefreshService(self.store, FailingIssuer())
        original = self.paired["refresh_token"]
        with self.assertRaisesRegex(RuntimeError, "simulated signing failure"):
            failing_service.refresh(original, now=self.now + 3)

        # Failed issuance must not consume the original refresh token.
        recovered = self.service.refresh(original, now=self.now + 4)
        self.assertTrue(recovered["access_token"])
        self.assertTrue(recovered["refresh_token"])

    def test_revoked_device_cannot_refresh(self):
        self.store.revoke_device("user-1", "mobile", now=self.now + 3)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh(self.paired["refresh_token"], now=self.now + 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
