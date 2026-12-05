#!/usr/bin/env python3
"""ALPHA persistent rate-limit primitive.

Standalone SQLite prototype. Callers must derive account/device/session identifiers
from authenticated server context and source identifiers from trusted transport
metadata; never pass client-controlled forwarding headers directly.
"""
from __future__ import annotations

import hashlib
import hmac
import sqlite3
import time
from pathlib import Path


class RateLimitError(Exception):
    """Base error for rate-limit configuration or persistence failures."""


class RateLimitConfigurationError(RateLimitError):
    pass


class SQLiteRateLimiter:
    ALLOWED_BUCKETS = frozenset({"account", "device", "source", "session"})

    def __init__(self, database: str | Path, key: bytes):
        if not isinstance(key, bytes) or len(key) < 32:
            raise RateLimitConfigurationError("Rate-limit key must contain at least 32 bytes")
        self.database = str(database)
        self._key = key
        self._initialize()

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout = 10000")
        return db

    def _initialize(self):
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS rate_limit_windows (
                    bucket_hash TEXT NOT NULL,
                    window_start INTEGER NOT NULL,
                    attempts INTEGER NOT NULL CHECK(attempts > 0),
                    PRIMARY KEY(bucket_hash, window_start)
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_rate_limit_window_start "
                "ON rate_limit_windows(window_start)"
            )

    def _bucket_hash(self, bucket_type: str, identifier: str) -> str:
        if bucket_type not in self.ALLOWED_BUCKETS:
            raise RateLimitConfigurationError("Unsupported rate-limit bucket type")
        if not isinstance(identifier, str) or not identifier or len(identifier) > 512:
            raise RateLimitConfigurationError("Bucket identifier must be a non-empty string")
        material = (bucket_type + ":" + identifier).encode("utf-8")
        return hmac.new(self._key, material, hashlib.sha256).hexdigest()

    def consume_many(self, buckets, *, now: int | None = None):
        """Charge all supplied buckets atomically and return aggregate decision.

        Each bucket is (type, identifier, limit, window_seconds). All buckets are
        charged even when one is already over limit, preventing weaker dimensions
        from being skipped by an exhausted dimension.
        """
        if not buckets:
            raise RateLimitConfigurationError("At least one rate-limit bucket is required")
        now = int(time.time()) if now is None else int(now)
        prepared = []
        seen = set()
        for item in buckets:
            if len(item) != 4:
                raise RateLimitConfigurationError("Each bucket needs type, identifier, limit and window")
            bucket_type, identifier, limit, window_seconds = item
            if (not isinstance(limit, int) or isinstance(limit, bool) or limit < 1
                    or not isinstance(window_seconds, int) or isinstance(window_seconds, bool)
                    or window_seconds < 1):
                raise RateLimitConfigurationError("Limit and window must be positive integers")
            bucket_hash = self._bucket_hash(bucket_type, identifier)
            window_start = (now // window_seconds) * window_seconds
            identity = (bucket_hash, window_start)
            if identity in seen:
                raise RateLimitConfigurationError("Duplicate bucket in one rate-limit decision")
            seen.add(identity)
            prepared.append((bucket_hash, window_start, limit, window_seconds))

        decisions = []
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            # Remove expired windows opportunistically; retain a two-day safety
            # horizon for supported windows without keeping raw identifiers.
            db.execute("DELETE FROM rate_limit_windows WHERE window_start < ?",
                       (now - 2 * 86400,))
            for bucket_hash, window_start, limit, window_seconds in prepared:
                db.execute(
                    """INSERT INTO rate_limit_windows(bucket_hash,window_start,attempts)
                       VALUES(?,?,1)
                       ON CONFLICT(bucket_hash,window_start)
                       DO UPDATE SET attempts=attempts+1""",
                    (bucket_hash, window_start),
                )
                row = db.execute(
                    "SELECT attempts FROM rate_limit_windows WHERE bucket_hash=? AND window_start=?",
                    (bucket_hash, window_start),
                ).fetchone()
                attempts = int(row["attempts"])
                decisions.append({
                    "allowed": attempts <= limit,
                    "remaining": max(0, limit - attempts),
                    "retry_after": max(0, window_start + window_seconds - now),
                })
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        allowed = all(item["allowed"] for item in decisions)
        return {
            "allowed": allowed,
            "remaining": min(item["remaining"] for item in decisions),
            "retry_after": max((item["retry_after"] for item in decisions
                                if not item["allowed"]), default=0),
            "buckets": decisions,
        }

    def consume(self, bucket_type: str, identifier: str, limit: int,
                window_seconds: int, *, now: int | None = None):
        return self.consume_many(
            [(bucket_type, identifier, limit, window_seconds)], now=now
        )
