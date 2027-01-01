"""Fail-closed reducer for host-authenticated Guardian lifecycle events.

The caller MUST authenticate the IPC peer and event bytes before invoking
handle_verified_event(). This module validates ordering and policy effects; it
does not implement IPC, cryptographic verification, or OS device discovery.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from guardian_voice_gate import GuardianVoiceGate
from audio_expression_bridge import AudioExpressionBridge
from audio_session_clock import AudioInterruption


class GuardianEventType(str, Enum):
    CONSENT_REVOKED = "consent_revoked"
    MICROPHONE_REVOKED = "microphone_revoked"
    SPEAKER_REVOKED = "speaker_revoked"
    RENDERER_REVOKED = "renderer_revoked"
    DEVICE_LOST = "device_lost"
    GUARDIAN_UNHEALTHY = "guardian_unhealthy"
    CAPABILITIES_CHANGED = "capabilities_changed"


class GuardianEventError(ValueError):
    """Raised when a host event is malformed, stale, or replayed."""


@dataclass(frozen=True)
class VerifiedGuardianEvent:
    source: str
    sequence: int
    generation: int
    captured_monotonic_ms: int
    event_type: GuardianEventType | str
    session_id: str | None = None


class GuardianEventAdapter:
    """Apply already-authenticated Guardian events to the voice policy stack."""

    def __init__(
        self,
        gate: GuardianVoiceGate,
        bridge: AudioExpressionBridge,
        *,
        clock_ms: Callable[[], int],
        expected_source: str,
        max_event_age_ms: int = 1000,
    ):
        if not isinstance(gate, GuardianVoiceGate):
            raise TypeError("gate must be a GuardianVoiceGate")
        if not isinstance(bridge, AudioExpressionBridge):
            raise TypeError("bridge must be an AudioExpressionBridge")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if not isinstance(expected_source, str) or not expected_source or len(expected_source) > 128:
            raise ValueError("expected_source must be a non-empty bounded identifier")
        if type(max_event_age_ms) is not int or max_event_age_ms <= 0:
            raise ValueError("max_event_age_ms must be a positive integer")
        self._gate = gate
        self._bridge = bridge
        self._clock = clock_ms
        self._source = expected_source
        self._max_age = max_event_age_ms
        self._last_sequence = -1
        self._last_generation = -1

    @property
    def last_sequence(self) -> int:
        return self._last_sequence

    @property
    def last_generation(self) -> int:
        return self._last_generation

    def handle_verified_event(self, event: VerifiedGuardianEvent) -> tuple[str, ...]:
        """Consume one event after transport-level peer and message verification.

        The "verified" name is a security boundary contract, not a boolean
        assertion: callers must only invoke this method from the trusted IPC
        receiver after authenticating the peer and validating message integrity.
        """
        if not isinstance(event, VerifiedGuardianEvent):
            raise GuardianEventError("event must be a VerifiedGuardianEvent")
        if event.source != self._source:
            raise GuardianEventError("unexpected Guardian event source")
        if type(event.sequence) is not int or event.sequence < 0:
            raise GuardianEventError("invalid event sequence")
        if type(event.generation) is not int or event.generation < 0:
            raise GuardianEventError("invalid Guardian generation")
        if type(event.captured_monotonic_ms) is not int or event.captured_monotonic_ms < 0:
            raise GuardianEventError("invalid event timestamp")
        try:
            kind = GuardianEventType(event.event_type)
        except (TypeError, ValueError) as exc:
            raise GuardianEventError("unknown Guardian event type") from exc
        now = self._clock()
        if type(now) is not int or now < 0:
            raise GuardianEventError("invalid local monotonic clock")
        age = now - event.captured_monotonic_ms
        if age < 0 or age > self._max_age:
            raise GuardianEventError("event is stale or from the future")
        if event.sequence <= self._last_sequence:
            raise GuardianEventError("replayed or out-of-order Guardian event")
        if event.generation <= max(self._last_generation, self._gate.last_generation):
            raise GuardianEventError("Guardian generation did not advance")
        if event.session_id is not None and (
            not isinstance(event.session_id, str) or not event.session_id or len(event.session_id) > 96
        ):
            raise GuardianEventError("invalid audio session id")

        # Invalidate first: no plan can reuse the previous authorization snapshot.
        self._gate.invalidate()
        reason = {
            GuardianEventType.CONSENT_REVOKED: AudioInterruption.GUARDIAN_REVOKED,
            GuardianEventType.MICROPHONE_REVOKED: AudioInterruption.PERMISSION_REVOKED,
            GuardianEventType.SPEAKER_REVOKED: AudioInterruption.PERMISSION_REVOKED,
            GuardianEventType.RENDERER_REVOKED: AudioInterruption.RENDERER_UNAVAILABLE,
            GuardianEventType.DEVICE_LOST: AudioInterruption.DEVICE_LOST,
            GuardianEventType.GUARDIAN_UNHEALTHY: AudioInterruption.GUARDIAN_REVOKED,
            GuardianEventType.CAPABILITIES_CHANGED: AudioInterruption.PERMISSION_REVOKED,
        }[kind]

        affected: list[str] = []
        sessions = self._bridge.sessions
        if event.session_id is not None:
            sessions = tuple(s for s in sessions if s.session_id == event.session_id)
        for session in sessions:
            if session.interrupt(reason):
                affected.append(session.session_id)

        self._last_sequence = event.sequence
        self._last_generation = event.generation
        return tuple(affected)
