"""Fail-closed cache for snapshots delivered by an authenticated Guardian transport.

This module is a trust-boundary adapter, not a Guardian daemon or IPC client.
Only the authenticated transport's post-peer-verification callback may call
publish_authenticated(). GuardianVoiceGate remains the final authorization
decision point and independently enforces snapshot freshness and generation.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable

from guardian_voice_gate import GuardianVoiceSnapshot


class GuardianSnapshotProviderError(PermissionError):
    pass


@dataclass(frozen=True)
class GuardianSnapshotReceipt:
    snapshot: GuardianVoiceSnapshot
    peer_uid: int
    peer_pid: int
    sequence: int


class GuardianVoiceSnapshotStore:
    """Store the latest snapshot from one configured Guardian producer."""

    def __init__(
        self,
        *,
        expected_uid: int,
        clock_ms: Callable[[], int],
        max_age_ms: int = 1000,
        expected_pid: int | None = None,
    ):
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if expected_pid is not None and (type(expected_pid) is not int or expected_pid <= 0):
            raise ValueError("expected_pid must be a positive integer")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_age_ms) is not int or max_age_ms <= 0:
            raise ValueError("max_age_ms must be a positive integer")
        self._expected_uid = expected_uid
        self._expected_pid = expected_pid
        self._clock = clock_ms
        self._max_age = max_age_ms
        self._lock = threading.RLock()
        self._receipt: GuardianSnapshotReceipt | None = None
        self._last_sequence = -1
        self._last_generation = -1

    @property
    def last_sequence(self) -> int:
        with self._lock:
            return self._last_sequence

    @property
    def last_generation(self) -> int:
        with self._lock:
            return self._last_generation

    @property
    def available(self) -> bool:
        try:
            self.get_snapshot()
            return True
        except GuardianSnapshotProviderError:
            return False

    def publish_authenticated(
        self,
        snapshot: GuardianVoiceSnapshot,
        *,
        peer_uid: int,
        peer_pid: int,
        sequence: int,
    ) -> None:
        """Accept a snapshot only after the transport authenticates its peer.

        peer_uid and peer_pid MUST come from kernel peer credentials, never
        from fields in the Guardian message. This method does not authenticate
        those values itself.
        """
        if not isinstance(snapshot, GuardianVoiceSnapshot):
            raise GuardianSnapshotProviderError("Guardian snapshot is missing or untyped")
        if type(peer_uid) is not int or peer_uid != self._expected_uid:
            raise GuardianSnapshotProviderError("Guardian snapshot peer UID denied")
        if type(peer_pid) is not int or peer_pid <= 0:
            raise GuardianSnapshotProviderError("Guardian snapshot peer PID is invalid")
        if self._expected_pid is not None and peer_pid != self._expected_pid:
            raise GuardianSnapshotProviderError("Guardian snapshot peer PID denied")
        if type(sequence) is not int or sequence < 0:
            raise GuardianSnapshotProviderError("Guardian snapshot sequence is invalid")
        now = self._clock()
        if type(now) is not int or now < 0:
            raise GuardianSnapshotProviderError("local monotonic clock is invalid")
        if type(snapshot.captured_monotonic_ms) is not int:
            raise GuardianSnapshotProviderError("snapshot timestamp is invalid")
        age = now - snapshot.captured_monotonic_ms
        if age < 0 or age > self._max_age:
            raise GuardianSnapshotProviderError("Guardian snapshot is stale or from the future")
        if type(snapshot.generation) is not int or snapshot.generation < 0:
            raise GuardianSnapshotProviderError("Guardian generation is invalid")

        with self._lock:
            if sequence <= self._last_sequence:
                raise GuardianSnapshotProviderError("Guardian snapshot replay or sequence rollback")
            if snapshot.generation < self._last_generation:
                raise GuardianSnapshotProviderError("Guardian generation rollback")
            if snapshot.generation == self._last_generation and self._receipt is not None:
                if snapshot != self._receipt.snapshot:
                    raise GuardianSnapshotProviderError(
                        "Guardian snapshot changed without a generation increment"
                    )
            self._receipt = GuardianSnapshotReceipt(snapshot, peer_uid, peer_pid, sequence)
            self._last_sequence = sequence
            self._last_generation = snapshot.generation

    def get_snapshot(self) -> GuardianVoiceSnapshot:
        now = self._clock()
        if type(now) is not int or now < 0:
            raise GuardianSnapshotProviderError("local monotonic clock is invalid")
        with self._lock:
            receipt = self._receipt
            if receipt is None:
                raise GuardianSnapshotProviderError("trusted Guardian snapshot is unavailable")
            age = now - receipt.snapshot.captured_monotonic_ms
            if age < 0 or age > self._max_age:
                self._receipt = None
                raise GuardianSnapshotProviderError("trusted Guardian snapshot expired")
            return receipt.snapshot

    def __call__(self) -> GuardianVoiceSnapshot:
        """Callable adapter for AlphaVoiceResponseBridge and session coordinators."""
        return self.get_snapshot()

    def clear(self) -> None:
        """Drop cached state without resetting anti-replay sequence/generation."""
        with self._lock:
            self._receipt = None
