#!/usr/bin/env python3
"""Offline tests for the ALPHA SessionStore prototype."""
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from session_store import SessionStore, InvalidPairingCode, InvalidRefreshToken


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = SessionStore(Path(self.tmp.name) / "sessions.sqlite3")

    def pair(self, now=1000):
        issued = self.store.issue_pairing_code("user-a", "alpha-mobile", now=now)
        result = self.store.consume_pairing_code(
            issued["pairing_code"], "device-a", "alpha-mobile", now=now + 1)
        return issued, result

    def test_pairing_code_is_one_time_and_refresh_is_rotated(self):
        issued, paired = self.pair()
        with self.assertRaises(InvalidPairingCode):
            self.store.consume_pairing_code(
                issued["pairing_code"], "device-b", "alpha-mobile", now=1002)
        rotated = self.store.rotate_refresh_token(paired["refresh_token"], now=1003)
        self.assertNotEqual(rotated["refresh_token"], paired["refresh_token"])
        self.store.rotate_refresh_token(rotated["refresh_token"], now=1004)

    def test_expired_pairing_code_is_rejected(self):
        issued = self.store.issue_pairing_code("user-a", "alpha-mobile",
                                               ttl_seconds=5, now=1000)
        with self.assertRaises(InvalidPairingCode):
            self.store.consume_pairing_code(
                issued["pairing_code"], "device-a", "alpha-mobile", now=1005)

    def test_reuse_of_rotated_refresh_revokes_token_family_and_device(self):
        _, paired = self.pair()
        rotated = self.store.rotate_refresh_token(paired["refresh_token"], now=1003)
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(paired["refresh_token"], now=1004)
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(rotated["refresh_token"], now=1005)

    def test_device_revocation_invalidates_refresh(self):
        _, paired = self.pair()
        self.assertTrue(self.store.revoke_device("user-a", "device-a", now=1003))
        with self.assertRaises(InvalidRefreshToken):
            self.store.rotate_refresh_token(paired["refresh_token"], now=1004)

    def test_device_cannot_be_reassigned_to_another_user(self):
        self.pair()
        issued = self.store.issue_pairing_code("user-b", "alpha-mobile", now=1002)
        with self.assertRaises(Exception):
            self.store.consume_pairing_code(
                issued["pairing_code"], "device-a", "alpha-mobile", now=1003)


if __name__ == "__main__":
    unittest.main(verbosity=2)
