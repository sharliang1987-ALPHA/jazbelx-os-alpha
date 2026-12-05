#!/usr/bin/env python3
"""Security and concurrency tests for the ALPHA SQLite rate limiter."""
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha"))
from rate_limiter import RateLimitConfigurationError, SQLiteRateLimiter

KEY = b"alpha-rate-limit-test-key-material-at-least-32-bytes"


class RateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "limits.sqlite3"
        self.limiter = SQLiteRateLimiter(self.path, KEY)

    def test_limit_and_window_reset(self):
        first = self.limiter.consume("account", "user-1", 2, 60, now=121)
        second = self.limiter.consume("account", "user-1", 2, 60, now=122)
        third = self.limiter.consume("account", "user-1", 2, 60, now=123)
        reset = self.limiter.consume("account", "user-1", 2, 60, now=180)
        self.assertTrue(first["allowed"])
        self.assertTrue(second["allowed"])
        self.assertFalse(third["allowed"])
        self.assertEqual(third["remaining"], 0)
        self.assertEqual(third["retry_after"], 57)
        self.assertTrue(reset["allowed"])

    def test_all_dimensions_are_charged_atomically(self):
        buckets = [
            ("account", "user-1", 1, 60),
            ("device", "device-1", 5, 60),
            ("source", "trusted-source-1", 5, 60),
        ]
        self.assertTrue(self.limiter.consume_many(buckets, now=120)["allowed"])
        denied = self.limiter.consume_many(buckets, now=121)
        self.assertFalse(denied["allowed"])
        self.assertEqual(len(denied["buckets"]), 3)
        self.assertEqual(denied["buckets"][0]["remaining"], 0)
        # The device bucket was charged on the denied request as well.
        self.assertEqual(denied["buckets"][1]["remaining"], 3)

    def test_concurrent_consumption_is_serialized(self):
        errors = []
        barrier = threading.Barrier(5)

        def worker():
            try:
                barrier.wait()
                for _ in range(20):
                    self.limiter.consume("source", "shared-source", 100, 60, now=120)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        with sqlite3.connect(self.path) as db:
            count = db.execute("SELECT attempts FROM rate_limit_windows").fetchone()[0]
        self.assertEqual(count, 80)

    def test_identifiers_are_not_stored_in_plaintext(self):
        self.limiter.consume_many([
            ("account", "private-account-id", 5, 60),
            ("source", "private-source-address", 5, 60),
        ], now=120)
        with sqlite3.connect(self.path) as db:
            stored = repr(db.execute(
                "SELECT bucket_hash FROM rate_limit_windows"
            ).fetchall())
        self.assertNotIn("private-account-id", stored)
        self.assertNotIn("private-source-address", stored)

    def test_rejects_missing_or_invalid_policy(self):
        with self.assertRaises(RateLimitConfigurationError):
            SQLiteRateLimiter(self.path, b"short")
        with self.assertRaises(RateLimitConfigurationError):
            self.limiter.consume("unknown", "x", 1, 60)
        with self.assertRaises(RateLimitConfigurationError):
            self.limiter.consume("account", "", 1, 60)
        with self.assertRaises(RateLimitConfigurationError):
            self.limiter.consume("account", "x", 0, 60)
        with self.assertRaises(RateLimitConfigurationError):
            self.limiter.consume_many([])


if __name__ == "__main__":
    unittest.main(verbosity=2)
