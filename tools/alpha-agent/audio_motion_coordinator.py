"""Coordinate audio-clocked viseme and body-motion frame selection.

The host playback loop calls tick() with the current media position. This
module performs no audio I/O, rendering, threading, or device discovery.
"""
from __future__ import annotations

from dataclasses import dataclass

from alpha_motion_contract import (
    AlphaMotionPlanner,
    BodyMotionPlan,
    MotionExecutionGuard,
    MotionFrame,
)
from alpha_presentation_adapter import PresentationCommand, VisemeEvent
from audio_session_clock import AudioInterruption, AudioSessionClock, AudioSessionError, AudioSessionState


class AudioMotionError(RuntimeError):
    """Raised when synchronized presentation cannot safely continue."""


@dataclass(frozen=True)
class AudioPresentationFrame:
    """One synchronized output selection for a single media-clock position."""

    session_id: str
    plan_id: str
    turn_id: str
    media_time_ms: int
    monotonic_time_ms: int
    viseme: VisemeEvent | None
    motion: MotionFrame


class AudioMotionCoordinator:
    """Select viseme and body pose from the same validated audio clock sample."""

    def __init__(
        self,
        command: PresentationCommand,
        session: AudioSessionClock,
        motion_plan: BodyMotionPlan,
        *,
        planner: AlphaMotionPlanner,
        execution_guard: MotionExecutionGuard,
    ):
        if not isinstance(command, PresentationCommand):
            raise TypeError("command must be a PresentationCommand")
        if not isinstance(session, AudioSessionClock):
            raise TypeError("session must be an AudioSessionClock")
        if not isinstance(motion_plan, BodyMotionPlan):
            raise TypeError("motion_plan must be a BodyMotionPlan")
        if not isinstance(planner, AlphaMotionPlanner):
            raise TypeError("planner must be an AlphaMotionPlanner")
        if not isinstance(execution_guard, MotionExecutionGuard):
            raise TypeError("execution_guard must be a MotionExecutionGuard")
        if command.mode != "speaking" or not command.audio_session_id:
            raise AudioMotionError("synchronized output requires a speaking command")
        if command.audio_session_id != session.session_id:
            raise AudioMotionError("presentation command is bound to another audio session")
        if motion_plan.plan_id != command.plan_id or motion_plan.turn_id != command.turn_id:
            raise AudioMotionError("motion plan identity does not match presentation command")
        if not motion_plan.frames:
            raise AudioMotionError("motion plan has no frames")
        if any(not isinstance(item, VisemeEvent) for item in command.visemes):
            raise AudioMotionError("invalid viseme event sequence")
        if any(
            command.visemes[index].at_ms > command.visemes[index + 1].at_ms
            for index in range(len(command.visemes) - 1)
        ):
            raise AudioMotionError("viseme events are not time ordered")
        self._command = command
        self._session = session
        self._motion_plan = motion_plan
        self._planner = planner
        self._guard = execution_guard

    def tick(
        self,
        media_time_ms: int,
        *,
        monotonic_time_ms: int | None = None,
    ) -> AudioPresentationFrame:
        """Return the current synchronized pose/viseme or fail closed.

        Call once per renderer update using the playback engine's media
        position. The clock validates drift and freshness; Guardian is checked
        immediately before a frame is returned to the renderer adapter.
        """
        if self._session.state is not AudioSessionState.ACTIVE:
            raise AudioMotionError("audio session is not active")
        try:
            sample = self._session.sample(media_time_ms, monotonic_time_ms)
        except AudioSessionError as exc:
            raise AudioMotionError("audio clock rejected the presentation tick") from exc

        motion = self._latest_motion(sample.media_time_ms)
        if not self._guard.authorize(self._motion_plan, motion):
            self._session.interrupt(AudioInterruption.GUARDIAN_REVOKED)
            raise AudioMotionError("Guardian denied synchronized presentation")

        viseme = self._latest_viseme(sample.media_time_ms)
        return AudioPresentationFrame(
            session_id=sample.session_id,
            plan_id=self._command.plan_id,
            turn_id=self._command.turn_id,
            media_time_ms=sample.media_time_ms,
            monotonic_time_ms=sample.monotonic_time_ms,
            viseme=viseme,
            motion=motion,
        )

    def _latest_viseme(self, media_time_ms: int) -> VisemeEvent | None:
        selected = None
        for event in self._command.visemes:
            if event.at_ms > media_time_ms:
                break
            selected = event
        return selected

    def _latest_motion(self, media_time_ms: int) -> MotionFrame:
        selected = self._motion_plan.frames[0]
        for frame in self._motion_plan.frames:
            if frame.offset_ms > media_time_ms:
                break
            selected = frame
        return selected
