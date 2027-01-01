"""Compose trusted Guardian policy inputs with read-only PipeWire observations.

This module is deliberately not a consent or permission authority. The caller
must supply GuardianVoiceAuthorityState only from the authenticated Guardian
service. PipeWire observations can affect availability, never authorization.
"""
from __future__ import annotations

from dataclasses import dataclass

from guardian_voice_gate import GuardianVoiceSnapshot
from pipewire_capability_probe import PipeWireCapabilityState


class GuardianVoiceAggregationError(ValueError):
    """Raised when an input cannot safely produce a voice snapshot."""


@dataclass(frozen=True)
class GuardianVoiceAuthorityState:
    guardian_healthy: bool
    user_consent: bool
    microphone_permission: bool
    speaker_permission: bool
    renderer_permission: bool
    renderer_available: bool


class GuardianVoiceCapabilityAggregator:
    """Build the existing snapshot contract without inventing authority."""

    _AUTHORITY_FIELDS = (
        "guardian_healthy",
        "user_consent",
        "microphone_permission",
        "speaker_permission",
        "renderer_permission",
        "renderer_available",
    )

    def aggregate(
        self,
        authority: GuardianVoiceAuthorityState,
        devices: PipeWireCapabilityState,
        *,
        captured_monotonic_ms: int,
        generation: int,
    ) -> GuardianVoiceSnapshot:
        if not isinstance(authority, GuardianVoiceAuthorityState):
            raise GuardianVoiceAggregationError(
                "authenticated Guardian authority state is required"
            )
        if any(type(getattr(authority, name)) is not bool for name in self._AUTHORITY_FIELDS):
            raise GuardianVoiceAggregationError("Guardian authority fields must be booleans")
        if not isinstance(devices, PipeWireCapabilityState):
            raise GuardianVoiceAggregationError("valid PipeWire capability state is required")
        for device in (devices.microphone, devices.speaker):
            if type(device.available) is not bool or type(device.node_count) is not int or device.node_count < 0:
                raise GuardianVoiceAggregationError("invalid PipeWire device state")
            if device.available != (device.node_count > 0):
                raise GuardianVoiceAggregationError("inconsistent PipeWire device state")
        if type(captured_monotonic_ms) is not int or captured_monotonic_ms < 0:
            raise GuardianVoiceAggregationError("invalid monotonic capture timestamp")
        if type(generation) is not int or generation < 0:
            raise GuardianVoiceAggregationError("invalid Guardian generation")

        return GuardianVoiceSnapshot(
            guardian_healthy=authority.guardian_healthy,
            user_consent=authority.user_consent,
            microphone_permission=authority.microphone_permission,
            microphone_available=devices.microphone.available,
            speaker_permission=authority.speaker_permission,
            speaker_available=devices.speaker.available,
            renderer_permission=authority.renderer_permission,
            renderer_available=authority.renderer_available,
            captured_monotonic_ms=captured_monotonic_ms,
            generation=generation,
        )
