import unittest

from guardian_authority_lifecycle import GuardianAuthorityLifecycle
from guardian_lifecycle_snapshot_adapter import (
    GuardianLifecycleSnapshotAdapter,
    GuardianOSPermissionEvidence,
)
from pipewire_capability_probe import (
    PipeWireCapabilityProbe,
    PipeWireCapabilityState,
    PipeWireDeviceState,
)


class FixedDeviceProbe(PipeWireCapabilityProbe):
    def __init__(self, state):
        self.state = state

    def inspect(self):
        return self.state


class GuardianLifecycleSnapshotAdapterTests(unittest.TestCase):
    def setUp(self):
        self.lifecycle = GuardianAuthorityLifecycle()
        self.now = 5000
        self.evidence = GuardianOSPermissionEvidence(True, True, True)
        self.devices = PipeWireCapabilityState(
            microphone=PipeWireDeviceState(True, 1),
            speaker=PipeWireDeviceState(True, 1),
        )
        self.adapter = GuardianLifecycleSnapshotAdapter(
            self.lifecycle,
            lambda _snapshot: self.evidence,
            FixedDeviceProbe(self.devices),
            lambda: self.now,
        )

    def authorize(self):
        self.lifecycle.start()
        self.lifecycle.mark_ready()
        self.lifecycle.bind_session("session-1")
        return self.lifecycle.grant_consent(("microphone", "speaker", "renderer"))

    def test_stopped_lifecycle_never_authorizes_voice(self):
        snapshot = self.adapter.build_snapshot()
        self.assertFalse(snapshot.guardian_healthy)
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertFalse(snapshot.speaker_permission)
        self.assertFalse(snapshot.renderer_permission)

    def test_authorized_lifecycle_requires_os_permission_evidence(self):
        self.authorize()
        self.evidence = GuardianOSPermissionEvidence(False, True, False)
        snapshot = self.adapter.build_snapshot()
        self.assertTrue(snapshot.guardian_healthy)
        self.assertTrue(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertTrue(snapshot.speaker_permission)
        self.assertFalse(snapshot.renderer_permission)

    def test_consent_is_scoped_to_each_resource(self):
        self.lifecycle.start()
        self.lifecycle.mark_ready()
        self.lifecycle.bind_session("session-1")
        self.lifecycle.grant_consent(("microphone",))
        snapshot = self.adapter.build_snapshot()
        self.assertFalse(snapshot.user_consent)
        self.assertTrue(snapshot.microphone_permission)
        self.assertFalse(snapshot.speaker_permission)
        self.assertFalse(snapshot.renderer_permission)

    def test_revocation_advances_generation_and_removes_permissions(self):
        authorized = self.authorize()
        first = self.adapter.build_snapshot()
        self.assertTrue(first.microphone_permission)
        revoked = self.lifecycle.revoke_consent()
        second = self.adapter.build_snapshot()
        self.assertGreater(revoked.generation, authorized.generation)
        self.assertGreater(second.generation, first.generation)
        self.assertFalse(second.user_consent)
        self.assertFalse(second.microphone_permission)
        self.assertFalse(second.speaker_permission)
        self.assertFalse(second.renderer_permission)

    def test_health_loss_fails_closed_and_drops_session(self):
        self.authorize()
        self.lifecycle.health_lost("pipewire_lost")
        snapshot = self.adapter.build_snapshot()
        self.assertFalse(snapshot.guardian_healthy)
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)

    def test_invalid_permission_provider_fails_closed(self):
        adapter = GuardianLifecycleSnapshotAdapter(
            self.lifecycle, lambda _snapshot: object(),
            FixedDeviceProbe(self.devices), lambda: self.now,
        )
        with self.assertRaises(TypeError):
            adapter.build_snapshot()

    def test_permission_evidence_requires_strict_booleans(self):
        self.authorize()
        self.evidence = GuardianOSPermissionEvidence(1, True, True)
        with self.assertRaises(ValueError):
            self.adapter.build_snapshot()

    def test_clock_must_be_valid_monotonic_integer(self):
        adapter = GuardianLifecycleSnapshotAdapter(
            self.lifecycle,
            lambda _snapshot: self.evidence,
            FixedDeviceProbe(self.devices),
            lambda: True,
        )
        with self.assertRaises(ValueError):
            adapter.build_snapshot()


if __name__ == "__main__":
    unittest.main()
