"""Fail-closed policy adapter for ALPHA voice lifecycle.

This module evaluates a supplied Guardian/device snapshot. It deliberately does
not enumerate devices, request OS permissions, open audio streams, or activate
microphones. A platform integration must provide fresh, authenticated snapshots.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping, Any


class VoiceAction(str, Enum):
    LISTEN = "listen"
    SPEAK = "speak"


class VoiceAuthorizationError(PermissionError):
    pass


@dataclass(frozen=True)
class GuardianVoiceSnapshot:
    guardian_healthy: bool
    user_consent: bool
    microphone_permission: bool
    microphone_available: bool
    speaker_permission: bool
    speaker_available: bool
    renderer_permission: bool
    renderer_available: bool
    captured_monotonic_ms: int
    generation: int


class GuardianVoiceGate:
    """Authorize voice intent only from fresh, explicit Guardian state."""

    def __init__(self, *, clock_ms, max_snapshot_age_ms: int = 1000):
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_snapshot_age_ms) is not int or max_snapshot_age_ms <= 0:
            raise ValueError("max_snapshot_age_ms must be a positive integer")
        self._clock = clock_ms
        self._max_age = max_snapshot_age_ms
        self._last_generation = -1

    def authorize(self, action: VoiceAction | str, snapshot: GuardianVoiceSnapshot) -> bool:
        try:
            action = VoiceAction(action)
        except (TypeError, ValueError) as exc:
            raise VoiceAuthorizationError("unknown voice action") from exc
        if not isinstance(snapshot, GuardianVoiceSnapshot):
            raise VoiceAuthorizationError("missing trusted Guardian snapshot")
        now = self._clock()
        if type(snapshot.captured_monotonic_ms) is not int or type(snapshot.generation) is not int:
            raise VoiceAuthorizationError("invalid Guardian snapshot metadata")
        age = now - snapshot.captured_monotonic_ms
        if age < 0 or age > self._max_age:
            raise VoiceAuthorizationError("Guardian snapshot is stale or from the future")
        if snapshot.generation < self._last_generation:
            raise VoiceAuthorizationError("Guardian snapshot generation rollback")
        if not snapshot.guardian_healthy:
            raise VoiceAuthorizationError("Guardian is not healthy")
        if not snapshot.user_consent:
            raise VoiceAuthorizationError("user consent is absent")
        if not snapshot.renderer_permission or not snapshot.renderer_available:
            raise VoiceAuthorizationError("renderer capability is not permitted and available")
        if action is VoiceAction.LISTEN:
            permitted = snapshot.microphone_permission and snapshot.microphone_available
        else:
            permitted = snapshot.speaker_permission and snapshot.speaker_available
        if not permitted:
            raise VoiceAuthorizationError(f"{action.value} capability is not permitted and available")
        self._last_generation = snapshot.generation
        return True

    def authorize_expression_plan(self, plan: Mapping[str, Any], snapshot: GuardianVoiceSnapshot) -> bool:
        """Callable adapter for AlphaExpressionRuntime's Guardian callback."""
        if not isinstance(plan, Mapping):
            raise VoiceAuthorizationError("invalid expression plan")
        mode = plan.get("mode")
        if mode == "speaking":
            return self.authorize(VoiceAction.SPEAK, snapshot)
        if mode == "listening":
            return self.authorize(VoiceAction.LISTEN, snapshot)
        # Non-voice expression states still require Guardian and renderer health.
        now = self._clock()
        age = now - snapshot.captured_monotonic_ms if isinstance(snapshot, GuardianVoiceSnapshot) else -1
        if (
            not isinstance(snapshot, GuardianVoiceSnapshot)
            or age < 0 or age > self._max_age
            or snapshot.generation < self._last_generation
            or not snapshot.guardian_healthy
            or not snapshot.user_consent
            or not snapshot.renderer_permission
            or not snapshot.renderer_available
        ):
            raise VoiceAuthorizationError("Guardian denied non-voice expression plan")
        self._last_generation = snapshot.generation
        return True
