"""Fail-closed, renderer-neutral adapter for approved ALPHA expression plans.

This module does not render, animate, access devices, or load model assets.
It converts an active runtime plan into a small immutable command contract.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Mapping, Any

from alpha_expression_runtime import AlphaExpressionRuntime, AcceptedPlan, RuntimeState


class PresentationError(RuntimeError):
    """Raised when a plan cannot safely be delivered to the renderer."""


@dataclass(frozen=True)
class VisemeEvent:
    at_ms: int
    value: str


@dataclass(frozen=True)
class PresentationCommand:
    plan_id: str
    turn_id: str
    mode: str
    emotion: str
    gaze: str
    gesture: str
    expires_monotonic_ms: int
    audio_session_id: str | None
    visemes: tuple[VisemeEvent, ...]


class RendererPort(Protocol):
    """Minimal capability surface expected from a future renderer adapter."""

    def submit(self, command: PresentationCommand) -> bool:
        ...

    def neutralize(self, reason: str) -> None:
        ...


_ALLOWED_MODES = {"idle", "listening", "thinking", "speaking"}
_ALLOWED_EMOTIONS = {
    "neutral", "warm", "focused", "concerned", "curious", "joyful", "surprised",
}
_ALLOWED_GAZES = {"forward", "user", "display", "down", "neutral"}
_ALLOWED_GESTURES = {"none", "small_nod", "open_hand", "subtle_shrug"}
_ALLOWED_VISEMES = {
    "sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR",
    "aa", "E", "I", "O", "U",
}


class AlphaPresentationAdapter:
    """Validate active plans again and submit only bounded symbolic commands."""

    def __init__(
        self,
        runtime: AlphaExpressionRuntime,
        renderer: RendererPort,
        *,
        clock_ms,
    ):
        if not isinstance(runtime, AlphaExpressionRuntime):
            raise TypeError("runtime must be an AlphaExpressionRuntime")
        if not callable(getattr(renderer, "submit", None)):
            raise TypeError("renderer must provide submit(command)")
        if not callable(getattr(renderer, "neutralize", None)):
            raise TypeError("renderer must provide neutralize(reason)")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        self._runtime = runtime
        self._renderer = renderer
        self._clock = clock_ms

    def present(self, plan_id: str) -> PresentationCommand:
        """Submit one currently active plan; stale/cancelled plans are rejected."""
        if not isinstance(plan_id, str) or not plan_id:
            raise PresentationError("invalid plan id")
        active = {plan.plan_id: plan for plan in self._runtime.active_plans}
        plan = active.get(plan_id)
        if plan is None:
            raise PresentationError("plan is not active or has expired")
        if self._runtime.state in {RuntimeState.STOPPED, RuntimeState.DEGRADED}:
            raise PresentationError("runtime is not available for presentation")

        try:
            command = self._build_command(plan)
            if self._renderer.submit(command) is not True:
                raise PresentationError("renderer rejected the command")
            return command
        except Exception as exc:
            self._fail_closed("presentation_failure")
            if isinstance(exc, PresentationError):
                raise
            raise PresentationError("renderer submission failed closed") from exc

    def neutralize(self, reason: str = "requested") -> None:
        """Request a neutral presentation state without changing dialogue state."""
        if not isinstance(reason, str) or not reason or len(reason) > 96:
            raise PresentationError("invalid neutralization reason")
        try:
            self._renderer.neutralize(reason)
        except Exception as exc:
            self._fail_closed("neutralization_failure")
            raise PresentationError("renderer could not be neutralized") from exc

    def _build_command(self, plan: AcceptedPlan) -> PresentationCommand:
        payload = plan.payload
        if not isinstance(payload, Mapping):
            raise PresentationError("accepted plan payload is not a mapping")
        now = self._clock()
        if type(now) is not int or now < 0 or plan.expires_monotonic_ms <= now:
            raise PresentationError("plan expired before renderer submission")
        if payload.get("plan_id") != plan.plan_id or payload.get("turn_id") != plan.turn_id:
            raise PresentationError("plan identity changed after runtime acceptance")
        if payload.get("expires_monotonic_ms") != plan.expires_monotonic_ms:
            raise PresentationError("plan expiry changed after runtime acceptance")

        mode = payload.get("mode")
        if mode not in _ALLOWED_MODES:
            raise PresentationError("unsupported presentation mode")
        emotion = payload.get("emotion", "neutral")
        gaze = payload.get("gaze", "neutral")
        gesture = payload.get("gesture", "none")
        if emotion not in _ALLOWED_EMOTIONS or gaze not in _ALLOWED_GAZES or gesture not in _ALLOWED_GESTURES:
            raise PresentationError("expression contains an unsupported symbolic control")

        audio_session_id = None
        visemes: tuple[VisemeEvent, ...] = ()
        speech = payload.get("speech")
        if mode == "speaking":
            if not isinstance(speech, Mapping) or set(speech) != {"audio_session_id", "visemes"}:
                raise PresentationError("speaking plan has an invalid speech payload")
            audio_session_id = speech.get("audio_session_id")
            raw_visemes = speech.get("visemes")
            if not isinstance(audio_session_id, str) or not audio_session_id or len(audio_session_id) > 96:
                raise PresentationError("invalid audio session id")
            if not isinstance(raw_visemes, list) or len(raw_visemes) > 2048:
                raise PresentationError("invalid viseme sequence")
            events = []
            previous = -1
            for item in raw_visemes:
                if not isinstance(item, Mapping) or set(item) != {"at_ms", "value"}:
                    raise PresentationError("invalid viseme event")
                at_ms, value = item.get("at_ms"), item.get("value")
                if type(at_ms) is not int or at_ms < previous or at_ms < 0 or value not in _ALLOWED_VISEMES:
                    raise PresentationError("viseme event is outside the approved contract")
                events.append(VisemeEvent(at_ms, value))
                previous = at_ms
            visemes = tuple(events)
        elif speech is not None:
            raise PresentationError("non-speaking plan cannot carry speech data")

        return PresentationCommand(
            plan_id=plan.plan_id,
            turn_id=plan.turn_id,
            mode=mode,
            emotion=emotion,
            gaze=gaze,
            gesture=gesture,
            expires_monotonic_ms=plan.expires_monotonic_ms,
            audio_session_id=audio_session_id,
            visemes=visemes,
        )

    def _fail_closed(self, reason: str) -> None:
        if self._runtime.state not in {RuntimeState.STOPPED, RuntimeState.DEGRADED}:
            try:
                self._runtime.transition(RuntimeState.DEGRADED)
            except Exception:
                # Renderer isolation must not mask the original presentation error.
                pass
        try:
            self._renderer.neutralize(reason)
        except Exception:
            # The caller receives the presentation failure; renderer health is degraded.
            pass
