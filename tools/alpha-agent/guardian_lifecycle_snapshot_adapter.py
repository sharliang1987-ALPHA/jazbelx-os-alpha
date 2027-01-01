"""Translate trusted Guardian lifecycle and OS permission evidence into voice snapshots.

This is an in-process adapter for the future Guardian service. It does not
authenticate callers, inspect logind, grant OS permissions, or publish IPC.
The permission provider must be implemented by the trusted platform authority.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from guardian_authority_lifecycle import (
    GuardianAuthorityLifecycle,
    GuardianLifecycleSnapshot,
    GuardianLifecycleState,
)
from guardian_voice_capability_aggregator import (
    GuardianVoiceAuthorityState,
    GuardianVoiceCapabilityAggregator,
)
from guardian_voice_gate import GuardianVoiceSnapshot
from pipewire_capability_probe import PipeWireCapabilityProbe


@dataclass(frozen=True)
class GuardianOSPermissionEvidence:
    """Permission facts supplied by a trusted OS-enforcement adapter."""

    microphone: bool
    speaker: bool
    renderer: bool


class GuardianLifecycleSnapshotAdapter:
    """Build fail-closed voice snapshots from lifecycle plus trusted evidence."""

    def __init__(
        self,
        lifecycle: GuardianAuthorityLifecycle,
        permission_provider: Callable[[GuardianLifecycleSnapshot], GuardianOSPermissionEvidence],
        device_probe: PipeWireCapabilityProbe,
        clock_ms: Callable[[], int],
        aggregator: GuardianVoiceCapabilityAggregator | None = None,
    ) -> None:
        if not isinstance(lifecycle, GuardianAuthorityLifecycle):
            raise TypeError("lifecycle must be a GuardianAuthorityLifecycle")
        if not callable(permission_provider):
            raise TypeError("permission_provider must be callable")
        if not isinstance(device_probe, PipeWireCapabilityProbe):
            raise TypeError("device_probe must be a PipeWireCapabilityProbe")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        self._lifecycle = lifecycle
        self._permission_provider = permission_provider
        self._device_probe = device_probe
        self._clock = clock_ms
        self._aggregator = aggregator or GuardianVoiceCapabilityAggregator()

    def build_snapshot(self) -> GuardianVoiceSnapshot:
        lifecycle = self._lifecycle.snapshot()
        now = self._clock()
        if type(now) is not int or now < 0:
            raise ValueError("monotonic clock must return a non-negative integer")

        active = lifecycle.state in {
            GuardianLifecycleState.READY,
            GuardianLifecycleState.SESSION_BOUND,
            GuardianLifecycleState.AUTHORIZED,
        }
        authorized = (
            lifecycle.state is GuardianLifecycleState.AUTHORIZED
            and lifecycle.session_id is not None
        )
        consent = set(lifecycle.consent_resources) if authorized else set()

        evidence = self._permission_provider(lifecycle)
        if not isinstance(evidence, GuardianOSPermissionEvidence):
            raise TypeError("trusted OS permission evidence is required")
        if any(type(value) is not bool for value in (
            evidence.microphone, evidence.speaker, evidence.renderer
        )):
            raise ValueError("OS permission evidence must contain strict booleans")

        # Consent is necessary but never sufficient for OS permission.
        authority = GuardianVoiceAuthorityState(
            guardian_healthy=active,
            user_consent=authorized and {"microphone", "speaker", "renderer"}.issubset(consent),
            microphone_permission=authorized and "microphone" in consent and evidence.microphone,
            speaker_permission=authorized and "speaker" in consent and evidence.speaker,
            renderer_permission=authorized and "renderer" in consent and evidence.renderer,
            renderer_available=evidence.renderer,
        )
        devices = self._device_probe.inspect()
        return self._aggregator.aggregate(
            authority,
            devices,
            captured_monotonic_ms=now,
            generation=lifecycle.generation,
        )
