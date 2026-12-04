#!/usr/bin/env python3
"""Offline tests for ALPHA SessionStore trusted pairing and token lifecycle."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from session_store import SessionStore, InvalidPairingCode, InvalidRefreshToken, SessionStoreError


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SessionStore(Path(self.tmp.name) / "sessions.sqlite3")
        # Simulate a first device enrolled by the external identity/bootstrap process.
        with sqlite3.connect(self.store.database) as db:
            db.execute(
                "INSERT INTO devices(id,user_id,platform,status,created_at) "
                "VALUES('trusted-a','user-a','alpha-desktop','active',900)"
            )

    def request_pairing(self, now=1000, user="user-a", device="device-a"):
        issued = self.store.issue_pairing_code(user, "alpha-mobile", now=now)
        pending = self.store.consume_pairing_code(
            issued["pairing_code"], device, "alpha-mobile", now=now + 1)
        return issued, pending

    def confirm(self, pending, now=1002):
        return self.store.confirm_pending_device(
            "user-a", "trusted-a", pending["device_id"], now=now)

    def test_pairing_requires_trusted_device_confirmation(self):
        _, pending = self.request_pairing()
        self.assertEqual(pending["status"], "pending_trusted_confirmation")
        with sqlite3.connect(self.store.database) as db:
            status = db.execute("SELECT status FROM devices WHERE id='device-a'").fetchone()[0]
        self.assertEqual(status, "pending")
        with self.assertRaises(SessionStoreError):
            self.store.confirm_pending_device("user-a", "device-a", "device-a", now=1002)
        paired = self.confirm(pending)
        self.assertTrue(paired["refresh_token"])

    def test_pairing_code_is_one_time_and_refresh_is_rotated(self):
        issued, pending = self.request_pairing()
        with self.assertRaises(InvalidPairingCode):
            self.store.consume_pairing_code(
                issued["pairing_code"], "device-b", "alpha-mobile", now=1002)
        paired = self.confirm(pending)
        rotated = self.store.rotate_refresh_token(paired["refresh_token"], now=1003)
        self.assertNotEqual(rotated["refresh_token"], paired["refresh_token"])
        self.store.rotate_refresh_token(rotated["refresh_token"], now=1004)

    def test_expired_pairing_code_is_rejected(self):
        issued = self.store.issue_pairing_code("user-a", "alpha-mobile",
                                               ttl_seconds=5, now=1000)
        with self.assertRaises(InvalidPairingCode):
            self.store.consume_pairing_code(
                issued["pairing_code"], "device-a", "alpha-mobile", now=1005)

    def test_reuse_of_rotated_refresh_revokes_session_family(self):
        _, pending = self.request_pairing()
        paired = self.confirm(pending)
        rotated = self.store.rotate_refresh_token(paired["refresh_token"], now=1003)
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(paired["refresh_token"], now=1004)
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(rotated["refresh_token"], now=1005)

    def test_device_revocation_invalidates_refresh(self):
        _, pending = self.request_pairing()
        paired = self.confirm(pending)
        self.assertTrue(self.store.revoke_device("user-a", "device-a", now=1003))
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(paired["refresh_token"], now=1004)

    def test_device_cannot_be_reassigned_to_another_user(self):
        issued = self.store.issue_pairing_code("user-b", "alpha-mobile", now=1000)
        with self.assertRaises(SessionStoreError):
            self.store.consume_pairing_code(
                issued["pairing_code"], "trusted-a", "alpha-mobile", now=1001)


if __name__ == "__main__":
    unittest.main(verbosity=2)
