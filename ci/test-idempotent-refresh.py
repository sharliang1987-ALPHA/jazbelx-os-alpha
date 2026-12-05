#!/usr/bin/env python3
"""Security tests for encrypted transactional refresh idempotency."""
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALPHA = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"
sys.path.insert(0, str(ALPHA))

from idempotent_refresh import IdempotencyConflict, IdempotentRefreshStore
from response_protector import AESGCMResponseProtector, ResponseProtectionError
from session_store import InvalidRefreshToken
from session_service import SessionRefreshService
from token_issuer import HS256TokenIssuer

SIGNING_KEY = b"alpha-refresh-service-test-key-material-32-bytes"
AEAD_KEY = b"0123456789abcdef0123456789abcdef"


class IdempotentRefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "idempotent.sqlite3"
        protector = AESGCMResponseProtector({"test-v1": AEAD_KEY}, "test-v1")
        self.store = IdempotentRefreshStore(self.db_path, protector)
        with sqlite3.connect(self.store.database) as db:
            db.execute(
                "INSERT INTO devices(id,user_id,platform,status,created_at) "
                "VALUES('trusted','user-1','alpha-desktop','active',1)"
            )
        self.now = int(time.time())
        pairing = self.store.issue_pairing_code("user-1", "alpha-mobile", now=self.now)
        self.store.consume_pairing_code(pairing["pairing_code"], "mobile",
                                         "alpha-mobile", now=self.now + 1)
        self.paired = self.store.confirm_pending_device(
            "user-1", "trusted", "mobile", now=self.now + 2
        )
        issuer = HS256TokenIssuer(SIGNING_KEY, "https://identity.alpha.test", "alpha-gateway")
        self.service = SessionRefreshService(self.store, issuer)
        self.key = "client-generated-idempotency-key-128bits"

    def test_same_key_replays_exact_response_without_second_rotation(self):
        first = self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                                now=self.now + 3)
        replay = self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                                 now=self.now + 4)
        self.assertFalse(first["idempotent_replay"])
        self.assertTrue(replay["idempotent_replay"])
        self.assertEqual({k: v for k, v in first.items() if k != "idempotent_replay"},
                         {k: v for k, v in replay.items() if k != "idempotent_replay"})
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM refresh_tokens").fetchone()[0], 2)

    def test_same_key_different_fingerprint_conflicts_without_revocation(self):
        first = self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                                now=self.now + 3)
        with self.assertRaises(IdempotencyConflict):
            self.service.refresh_idempotent(first["refresh_token"], self.key,
                                            now=self.now + 4)
        self.assertTrue(self.store.is_session_active(
            "user-1", self.paired["session_id"], "mobile", now=self.now + 4
        ))

    def test_different_key_replaying_consumed_token_revokes_family(self):
        self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                        now=self.now + 3)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh_idempotent(self.paired["refresh_token"],
                                            self.key + "-different", now=self.now + 4)
        self.assertFalse(self.store.is_session_active(
            "user-1", self.paired["session_id"], "mobile", now=self.now + 4
        ))

    def test_expired_idempotency_record_falls_back_to_strict_reuse(self):
        self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                        now=self.now + 3)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh_idempotent(
                self.paired["refresh_token"], self.key,
                now=self.now + 3 + self.store.RETENTION_SECONDS
            )

    def test_ciphertext_tampering_fails_closed(self):
        self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                        now=self.now + 3)
        with sqlite3.connect(self.db_path) as db:
            db.execute("UPDATE refresh_idempotency SET response_ciphertext=?",
                       (b"tampered-ciphertext",))
        with self.assertRaises(ResponseProtectionError):
            self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                            now=self.now + 4)

    def test_revoked_device_cannot_replay_cached_response(self):
        self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                        now=self.now + 3)
        self.store.revoke_device("user-1", "mobile", now=self.now + 4)
        with self.assertRaises(InvalidRefreshToken):
            self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                            now=self.now + 5)

    def test_same_key_concurrent_requests_return_one_identical_response(self):
        barrier = threading.Barrier(3)
        results, errors = [], []

        def worker():
            barrier.wait()
            try:
                results.append(self.service.refresh_idempotent(
                    self.paired["refresh_token"], self.key, now=self.now + 3
                ))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "Concurrent idempotent refresh timed out")
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["refresh_token"], results[1]["refresh_token"])
        self.assertEqual(results[0]["access_token"], results[1]["access_token"])
        self.assertEqual(sum(not item["idempotent_replay"] for item in results), 1)

    def test_missing_protector_fails_closed(self):
        self.store.response_protector = None
        with self.assertRaises(ResponseProtectionError):
            self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                            now=self.now + 3)



    def test_issuer_failure_rolls_back_and_same_request_can_retry(self):
        original = self.service._issue_access
        self.service._issue_access = lambda *args: (_ for _ in ()).throw(RuntimeError("issuer unavailable"))
        try:
            with self.assertRaises(RuntimeError):
                self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                                now=self.now + 3)
        finally:
            self.service._issue_access = original
        with sqlite3.connect(self.db_path) as db:
            consumed = db.execute(
                "SELECT consumed_at FROM refresh_tokens WHERE token_hash=?",
                (self.store._hash(self.paired["refresh_token"]),)
            ).fetchone()[0]
            self.assertIsNone(consumed)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM refresh_idempotency").fetchone()[0], 0)
        retried = self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                                  now=self.now + 4)
        self.assertFalse(retried["idempotent_replay"])

    def test_retired_aead_key_cannot_decrypt_cached_response(self):
        self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                        now=self.now + 3)
        self.store.response_protector = AESGCMResponseProtector(
            {"replacement-v2": b"abcdef0123456789abcdef0123456789"},
            "replacement-v2",
        )
        with self.assertRaises(ResponseProtectionError):
            self.service.refresh_idempotent(self.paired["refresh_token"], self.key,
                                            now=self.now + 4)

    def test_distinct_key_concurrency_triggers_reuse_revocation(self):
        barrier = threading.Barrier(3)
        results, errors = [], []

        def worker(key):
            barrier.wait()
            try:
                results.append(self.service.refresh_idempotent(
                    self.paired["refresh_token"], key, now=self.now + 3
                ))
            except Exception as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(self.key + "-A",)),
            threading.Thread(target=worker, args=(self.key + "-B",)),
        ]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "Distinct-key concurrent refresh timed out")
        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], InvalidRefreshToken)
        self.assertFalse(self.store.is_session_active(
            "user-1", self.paired["session_id"], "mobile", now=self.now + 4
        ))
\nif __name__ == "__main__":
    unittest.main(verbosity=2)
