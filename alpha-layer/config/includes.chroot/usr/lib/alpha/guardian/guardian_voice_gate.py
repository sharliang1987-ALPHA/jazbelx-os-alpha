"""Fail-closed policy adapter for ALPHA voice lifecycle.

This module consumes Guardian snapshots; it never grants OS permissions, opens
devices, or manufactures Guardian health. The platform service must authenticate
the snapshot before passing it here.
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
    """Authorize intent only from fresh, typed, monotonic Guardian state."""

    _BOOLEAN_FIELDS = (
        "guardian_healthy", "user_consent",
        "microphone_permission", "microphone_available",
        "speaker_permission", "speaker_available",
        "renderer_permission", "renderer_available",
    )

    def __init__(self, *, clock_ms, max_snapshot_age_ms: int = 1000):
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_snapshot_age_ms) is not int or max_snapshot_age_ms <= 0:
            raise ValueError("max_snapshot_age_ms must be a positive integer")
        self._clock = clock_ms
        self._max_age = max_snapshot_age_ms
        self._last_generation = -1
        self._last_snapshot: GuardianVoiceSnapshot | None = None
        self._requires_new_generation = False

    @property
    def last_generation(self) -> int:
        return self._last_generation

    def invalidate(self) -> None:
        """Invalidate cached authorization after a trusted revocation/event.

        A subsequent authorization requires a strictly newer Guardian
        generation; replaying the previously accepted snapshot is not enough.
        """
        self._last_snapshot = None
        self._requires_new_generation = True

    def _validate_snapshot(self, snapshot: GuardianVoiceSnapshot) -> None:
        if not isinstance(snapshot, GuardianVoiceSnapshot):
            raise VoiceAuthorizationError("missing trusted Guardian snapshot")
        if any(type(getattr(snapshot, field)) is not bool for field in self._BOOLEAN_FIELDS):
            raise VoiceAuthorizationError("invalid Guardian capability types")
        if type(snapshot.captured_monotonic_ms) is not int or snapshot.captured_monotonic_ms < 0:
            raise VoiceAuthorizationError("invalid Guardian snapshot timestamp")
        if type(snapshot.generation) is not int or snapshot.generation < 0:
            raise VoiceAuthorizationError("invalid Guardian snapshot generation")
        now = self._clock()
        if type(now) is not int or now < 0:
            raise VoiceAuthorizationError("invalid local monotonic clock")
        age = now - snapshot.captured_monotonic_ms
        if age < 0 or age > self._max_age:
            raise VoiceAuthorizationError("Guardian snapshot is stale or from the future")
        if snapshot.generation < self._last_generation:
            raise VoiceAuthorizationError("Guardian snapshot generation rollback")
        if self._requires_new_generation and snapshot.generation <= self._last_generation:
            raise VoiceAuthorizationError("Guardian revocation requires a newer generation")
        if (
            snapshot.generation == self._last_generation
            and self._last_snapshot is not None
            and snapshot != self._last_snapshot
        ):
            raise VoiceAuthorizationError("Guardian state changed without a generation increment")

    def authorize(self, action: VoiceAction | str, snapshot: GuardianVoiceSnapshot) -> bool:
        try:
            action = VoiceAction(action)
        except (TypeError, ValueError) as exc:
            raise VoiceAuthorizationError("unknown voice action") from exc
        self._validate_snapshot(snapshot)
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
        self._commit_snapshot(snapshot)
        return True

    def _commit_snapshot(self, snapshot: GuardianVoiceSnapshot) -> None:
        if snapshot.generation > self._last_generation:
            self._last_generation = snapshot.generation
        self._last_snapshot = snapshot
        self._requires_new_generation = False

    def authorize_expression_plan(self, plan: Mapping[str, Any], snapshot: GuardianVoiceSnapshot | None) -> bool:
        """Adapter for AlphaExpressionRuntime's Guardian callback."""
        if not isinstance(plan, Mapping):
            raise VoiceAuthorizationError("invalid expression plan")
        mode = plan.get("mode")
        # A stop command only reduces capability. It must remain available even
        # when Guardian is unhealthy, consent is withdrawn, or devices vanished.
        if mode == "stop":
            return True
        if mode == "speaking":
            return self.authorize(VoiceAction.SPEAK, snapshot)
        if mode == "listening":
            return self.authorize(VoiceAction.LISTEN, snapshot)
        if mode not in {"idle", "thinking", "degraded"}:
            raise VoiceAuthorizationError("unknown expression mode")
        self._validate_snapshot(snapshot)
        if (
            not snapshot.guardian_healthy
            or not snapshot.user_consent
            or not snapshot.renderer_permission
            or not snapshot.renderer_available
        ):
            raise VoiceAuthorizationError("Guardian denied non-voice expression plan")
        self._commit_snapshot(snapshot)
        return True
