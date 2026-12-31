"""Independent, bounded recovery policy for ALPHA capabilities.

This module decides when a capability may be retried. It never executes
restarts, signals, subprocesses, or desktop-session operations.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import Callable, Mapping


class SupervisorState(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    COOLDOWN = "cooldown"
    OPEN = "open"


def _finite_non_negative(value: object) -> bool:
    """Accept only real int/float values; bool is deliberately excluded."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
        and value >= 0
    )


@dataclass(frozen=True)
class RecoveryPolicy:
    max_attempts: int = 3
    cooldown_seconds: float = 30.0
    retry_delays: tuple[float, ...] = (2.0, 5.0, 10.0)

    def __post_init__(self) -> None:
        if not isinstance(self.max_attempts, int) or isinstance(self.max_attempts, bool) or self.max_attempts < 1:
            raise ValueError("max_attempts must be a positive integer")
        if not _finite_non_negative(self.cooldown_seconds):
            raise ValueError("cooldown_seconds must be a finite non-negative number")
        if not isinstance(self.retry_delays, tuple) or not self.retry_delays:
            raise ValueError("retry_delays must be a non-empty tuple")
        if any(not _finite_non_negative(delay) for delay in self.retry_delays):
            raise ValueError("retry_delays must contain finite non-negative numbers")


@dataclass(frozen=True)
class RecoveryStatus:
    capability: str
    state: SupervisorState
    failures: int
    attempts: int
    next_retry_at: float | None
    reason: str


@dataclass
class _Record:
    failures: int = 0
    attempts: int = 0
    next_retry_at: float | None = None
    state: SupervisorState = SupervisorState.HEALTHY
    reason: str = "healthy"


class CapabilitySupervisor:
    """Tracks each capability independently; callers own actual recovery."""

    def __init__(
        self,
        policies: Mapping[str, RecoveryPolicy] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._policies = dict(policies or {})
        self._clock = clock or __import__("time").monotonic
        self._records: dict[str, _Record] = {}

    def _policy(self, capability: str) -> RecoveryPolicy:
        if not isinstance(capability, str) or not capability.strip():
            raise ValueError("capability must be a non-empty string")
        return self._policies.get(capability, RecoveryPolicy())

    def _record(self, capability: str) -> _Record:
        self._policy(capability)
        return self._records.setdefault(capability, _Record())

    def report_failure(self, capability: str, reason: str) -> RecoveryStatus:
        record = self._record(capability)
        policy = self._policy(capability)
        record.failures += 1
        record.reason = str(reason)[:500]
        if record.attempts >= policy.max_attempts:
            record.state = SupervisorState.OPEN
            record.next_retry_at = self._clock() + policy.cooldown_seconds
        else:
            delay_index = min(record.attempts, len(policy.retry_delays) - 1)
            record.state = SupervisorState.DEGRADED
            record.next_retry_at = self._clock() + policy.retry_delays[delay_index]
        return self.status(capability)

    def retry_due(self, capability: str) -> bool:
        record = self._record(capability)
        if record.state is SupervisorState.HEALTHY or record.next_retry_at is None:
            return False
        if self._clock() < record.next_retry_at:
            return False
        if record.state is SupervisorState.OPEN:
            # A cooldown permits one controlled probe, not an unlimited retry loop.
            record.attempts = 0
            record.state = SupervisorState.DEGRADED
        return record.attempts < self._policy(capability).max_attempts

    def begin_attempt(self, capability: str) -> bool:
        if not self.retry_due(capability):
            return False
        record = self._record(capability)
        record.attempts += 1
        record.state = SupervisorState.COOLDOWN
        record.next_retry_at = None
        record.reason = "recovery attempt in progress"
        return True

    def report_success(self, capability: str, detail: str = "recovered") -> RecoveryStatus:
        record = self._record(capability)
        record.failures = 0
        record.attempts = 0
        record.next_retry_at = None
        record.state = SupervisorState.HEALTHY
        record.reason = str(detail)[:500]
        return self.status(capability)

    def status(self, capability: str) -> RecoveryStatus:
        record = self._record(capability)
        return RecoveryStatus(
            capability, record.state, record.failures, record.attempts,
            record.next_retry_at, record.reason,
        )

    def snapshot(self) -> dict[str, RecoveryStatus]:
        return {name: self.status(name) for name in sorted(self._records)}
