import os
import tempfile
import threading
import unittest
from pathlib import Path

from guardian_authority_lifecycle import GuardianAuthorityLifecycle
from guardian_lifecycle_snapshot_adapter import (
    GuardianLifecycleSnapshotAdapter,
    GuardianOSPermissionEvidence,
)
from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_snapshot_publication_service import GuardianSnapshotPublicationService
from guardian_snapshot_sequence_store import FileGuardianSequenceProvider
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore
from pipewire_capability_probe import (
    PipeWireCapabilityProbe,
    PipeWireCapabilityState,
    PipeWireDeviceState,
)


class FixedDeviceProbe(PipeWireCapabilityProbe):
    def inspect(self):
        return PipeWireCapabilityState(
            microphone=PipeWireDeviceState(True, 1),
            speaker=PipeWireDeviceState(True, 1),
        )


class GuardianSnapshotPublicationServiceIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 12000
        self.temp = tempfile.TemporaryDirectory()
        self.sequence_path = Path(self.temp.name) / "sequence.json"
        self.generation_path = Path(self.temp.name) / "generation.json"
        # Reserve a fresh, durable generation floor once per daemon boot.
        generation_floor = FileGuardianSequenceProvider(self.generation_path)() * (2**32)
        self.lifecycle = GuardianAuthorityLifecycle(initial_generation=generation_floor)
        self.path = Path(self.temp.name) / "guardian.sock"
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(),
            expected_pid=os.getpid(),
            clock_ms=lambda: self.now,
            max_age_ms=1000,
        )
        self.server = GuardianSnapshotUnixIPCServer(
            self.path, self.store, expected_uid=os.getuid()
        )
        self.server.bind()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.adapter = GuardianLifecycleSnapshotAdapter(
            self.lifecycle,
            lambda _snapshot: GuardianOSPermissionEvidence(True, True, True),
            FixedDeviceProbe(),
            lambda: self.now,
        )
        self.service = GuardianSnapshotPublicationService.from_persistent_state(
            self.adapter, self.path, self.sequence_path
        )

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=1)
        self.temp.cleanup()

    def authorize(self):
        self.lifecycle.start()
        self.lifecycle.mark_ready()
        self.lifecycle.bind_session("session-42")
        return self.lifecycle.grant_consent(("microphone", "speaker", "renderer"))

    def test_lifecycle_snapshot_is_published_through_authenticated_ipc(self):
        self.authorize()
        sequence = self.service.publish_current()
        self.assertEqual(sequence, 0)
        snapshot = self.store.get_snapshot()
        self.assertTrue(snapshot.guardian_healthy)
        self.assertTrue(snapshot.user_consent)
        self.assertTrue(snapshot.microphone_permission)
        self.assertTrue(snapshot.speaker_permission)
        self.assertEqual(snapshot.generation, self.lifecycle.snapshot().generation)

    def test_publication_sequence_survives_producer_recreation(self):
        self.authorize()
        self.assertEqual(self.service.publish_current(), 0)
        restarted_service = GuardianSnapshotPublicationService.from_persistent_state(
            self.adapter, self.path, self.sequence_path
        )
        self.assertEqual(restarted_service.publish_current(), 1)
        self.assertEqual(self.store.last_sequence, 1)

    def test_guardian_restart_uses_new_generation_and_does_not_restore_authority(self):
        self.authorize()
        self.service.publish_current()
        previous_generation = self.store.get_snapshot().generation

        restarted_floor = FileGuardianSequenceProvider(self.generation_path)() * (2**32)
        restarted_lifecycle = GuardianAuthorityLifecycle(initial_generation=restarted_floor)
        restarted_adapter = GuardianLifecycleSnapshotAdapter(
            restarted_lifecycle,
            lambda _snapshot: GuardianOSPermissionEvidence(True, True, True),
            FixedDeviceProbe(),
            lambda: self.now,
        )
        restarted_service = GuardianSnapshotPublicationService.from_persistent_state(
            restarted_adapter, self.path, self.sequence_path
        )
        restarted_service.publish_current()

        snapshot = self.store.get_snapshot()
        self.assertGreater(snapshot.generation, previous_generation)
        self.assertFalse(snapshot.guardian_healthy)
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertFalse(snapshot.speaker_permission)
        self.assertIsNone(restarted_lifecycle.snapshot().session_id)

    def test_revocation_is_published_as_new_generation(self):
        self.authorize()
        self.service.publish_current()
        previous_generation = self.store.get_snapshot().generation
        self.lifecycle.revoke_consent("user_revoked")
        self.service.publish_current()
        snapshot = self.store.get_snapshot()
        self.assertGreater(snapshot.generation, previous_generation)
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertFalse(snapshot.speaker_permission)

    def test_stopped_guardian_publishes_non_authorizing_snapshot(self):
        self.service.publish_current()
        snapshot = self.store.get_snapshot()
        self.assertFalse(snapshot.guardian_healthy)
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertFalse(snapshot.speaker_permission)


if __name__ == "__main__":
    unittest.main()
