"""Connect audio-session clock events to ALPHA expression-plan cancellation."""
from __future__ import annotations

from typing import Callable

from alpha_expression_runtime import AlphaExpressionRuntime
from audio_session_clock import AudioSessionClock


class AudioExpressionBridge:
    """In-process bridge; host adapters remain responsible for device events."""

    def __init__(
        self,
        runtime: AlphaExpressionRuntime,
        *,
        clock_ms: Callable[[], int],
        max_drift_ms: int = 45,
        max_sample_age_ms: int = 250,
    ):
        if not isinstance(runtime, AlphaExpressionRuntime):
            raise TypeError("runtime must be an AlphaExpressionRuntime")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        self._runtime = runtime
        self._clock = clock_ms
        self._max_drift = max_drift_ms
        self._max_age = max_sample_age_ms
        self._sessions: dict[str, AudioSessionClock] = {}

    @property
    def sessions(self) -> tuple[AudioSessionClock, ...]:
        return tuple(self._sessions.values())

    def create_session(self, session_id: str) -> AudioSessionClock:
        if session_id in self._sessions:
            raise ValueError("audio session id already exists in bridge")
        session = AudioSessionClock(
            session_id,
            clock_ms=self._clock,
            max_drift_ms=self._max_drift,
            max_sample_age_ms=self._max_age,
            on_cancel=self._on_session_cancel,
        )
        self._sessions[session_id] = session
        return session

    def _on_session_cancel(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        failed = session is not None and session.state.value == "failed"
        self._runtime.cancel_audio_session(session_id, degraded=failed)
