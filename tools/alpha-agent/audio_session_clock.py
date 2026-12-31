"""Clock and lifecycle gate for audio-linked ALPHA expression output.

No device I/O is performed here. A platform adapter supplies monotonic
timestamps and forwards authenticated interruption events.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable


class AudioSessionState(str, Enum):
    CREATED = "created"
    ACTIVE = "active"
    PAUSED = "paused"
    STOPPED = "stopped"
    FAILED = "failed"
    COMPLETED = "completed"


class AudioSessionError(ValueError):
    pass


class AudioInterruption(str, Enum):
    DEVICE_LOST = "device_lost"
    PERMISSION_REVOKED = "permission_revoked"
    GUARDIAN_REVOKED = "guardian_revoked"
    RENDERER_UNAVAILABLE = "renderer_unavailable"


@dataclass(frozen=True)
class ClockSample:
    session_id: str
    media_time_ms: int
    monotonic_time_ms: int
    expected_monotonic_time_ms: int
    drift_ms: int


class AudioSessionClock:
    """Validate session ordering and measure media-clock drift."""

    def __init__(
        self,
        session_id: str,
        *,
        clock_ms: Callable[[], int],
        max_drift_ms: int = 45,
        max_sample_age_ms: int = 250,
        on_cancel: Callable[[str], None] | None = None,
    ):
        if not isinstance(session_id, str) or not session_id or len(session_id) > 96:
            raise ValueError("invalid audio session id")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_drift_ms) is not int or max_drift_ms < 0:
            raise ValueError("max_drift_ms must be a non-negative integer")
        if type(max_sample_age_ms) is not int or max_sample_age_ms <= 0:
            raise ValueError("max_sample_age_ms must be a positive integer")
        if on_cancel is not None and not callable(on_cancel):
            raise TypeError("on_cancel must be callable")
        self.session_id = session_id
        self._clock = clock_ms
        self._max_drift = max_drift_ms
        self._max_age = max_sample_age_ms
        self._on_cancel = on_cancel
        self._state = AudioSessionState.CREATED
        self._anchor_media: int | None = None
        self._anchor_monotonic: int | None = None
        self._last_media = -1
        self._last_monotonic = -1
        self._cancel_notified = False
        self._failure_reason: str | None = None

    @property
    def state(self) -> AudioSessionState:
        return self._state

    @property
    def failure_reason(self) -> str | None:
        return self._failure_reason

    def start(self, media_time_ms: int = 0) -> None:
        if self._state is not AudioSessionState.CREATED:
            raise AudioSessionError("session can only start once")
        now = self._clock()
        self._validate_time(media_time_ms, "media time")
        self._anchor_media = media_time_ms
        self._anchor_monotonic = now
        self._last_media = media_time_ms
        self._last_monotonic = now
        self._state = AudioSessionState.ACTIVE

    def sample(self, media_time_ms: int, monotonic_time_ms: int | None = None) -> ClockSample:
        if self._state is not AudioSessionState.ACTIVE:
            raise AudioSessionError("clock samples require an active session")
        now = self._clock() if monotonic_time_ms is None else monotonic_time_ms
        self._validate_time(media_time_ms, "media time")
        self._validate_time(now, "monotonic time")
        if media_time_ms < self._last_media or now < self._last_monotonic:
            self.interrupt(AudioInterruption.RENDERER_UNAVAILABLE)
            raise AudioSessionError("out-of-order clock sample; session failed closed")
        if self._clock() - now > self._max_age or now > self._clock():
            self.interrupt(AudioInterruption.RENDERER_UNAVAILABLE)
            raise AudioSessionError("stale or future clock sample; session failed closed")
        expected = self._anchor_monotonic + (media_time_ms - self._anchor_media)
        drift = now - expected
        if abs(drift) > self._max_drift:
            self.interrupt(AudioInterruption.RENDERER_UNAVAILABLE)
            raise AudioSessionError("audio clock drift exceeded tolerance")
        self._last_media = media_time_ms
        self._last_monotonic = now
        return ClockSample(self.session_id, media_time_ms, now, expected, drift)

    def pause(self) -> None:
        if self._state is not AudioSessionState.ACTIVE:
            raise AudioSessionError("only an active session can pause")
        self._state = AudioSessionState.PAUSED

    def resume(self, media_time_ms: int) -> None:
        if self._state is not AudioSessionState.PAUSED:
            raise AudioSessionError("only a paused session can resume")
        self._validate_time(media_time_ms, "media time")
        now = self._clock()
        if media_time_ms < self._last_media:
            self.interrupt(AudioInterruption.RENDERER_UNAVAILABLE)
            raise AudioSessionError("media clock moved backwards during pause")
        self._anchor_media = media_time_ms
        self._anchor_monotonic = now
        self._last_media = media_time_ms
        self._last_monotonic = now
        self._state = AudioSessionState.ACTIVE

    def complete(self) -> bool:
        if self._state in {AudioSessionState.STOPPED, AudioSessionState.FAILED, AudioSessionState.COMPLETED}:
            return False
        self._state = AudioSessionState.COMPLETED
        self._notify_cancel()
        return True

    def stop(self) -> bool:
        if self._state in {AudioSessionState.STOPPED, AudioSessionState.FAILED, AudioSessionState.COMPLETED}:
            return False
        self._state = AudioSessionState.STOPPED
        self._notify_cancel()
        return True

    def interrupt(self, reason: AudioInterruption | str) -> bool:
        try:
            reason = AudioInterruption(reason)
        except (TypeError, ValueError) as exc:
            raise AudioSessionError("unknown interruption reason") from exc
        if self._state in {AudioSessionState.STOPPED, AudioSessionState.FAILED, AudioSessionState.COMPLETED}:
            return False
        self._failure_reason = reason.value
        self._state = AudioSessionState.FAILED
        self._notify_cancel()
        return True

    def _notify_cancel(self) -> None:
        if not self._cancel_notified:
            self._cancel_notified = True
            if self._on_cancel is not None:
                self._on_cancel(self.session_id)

    @staticmethod
    def _validate_time(value: int, label: str) -> None:
        if type(value) is not int or value < 0:
            raise AudioSessionError(f"{label} must be a non-negative integer")
