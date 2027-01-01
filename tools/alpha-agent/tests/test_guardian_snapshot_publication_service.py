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
from guardian_snapshot_ipc_publisher import GuardianSnapshotUnixPublisher
from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_snapshot_publication_service import GuardianSnapshotPublicationService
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
        self.sequence = 100
        self.lifecycle = GuardianAuthorityLifecycle()
        self.temp = tempfile.TemporaryDirectory()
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
        adapter = GuardianLifecycleSnapshotAdapter(
            self.lifecycle,
            lambda _snapshot: GuardianOSPermissionEvidence(True, True, True),
            FixedDeviceProbe(),
            lambda: self.now,
        )
        publisher = GuardianSnapshotUnixPublisher(self.path, self.next_sequence)
        self.service = GuardianSnapshotPublicationService(adapter, publisher)

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=1)
        self.temp.cleanup()

    def next_sequence(self):
        value = self.sequence
        self.sequence += 1
        return value

    def authorize(self):
        self.lifecycle.start()
        self.lifecycle.mark_ready()
        self.lifecycle.bind_session("session-42")
        return self.lifecycle.grant_consent(("microphone", "speaker", "renderer"))

    def test_lifecycle_snapshot_is_published_through_authenticated_ipc(self):
        self.authorize()
        sequence = self.service.publish_current()
        self.assertEqual(sequence, 100)
        snapshot = self.store.get_snapshot()
        self.assertTrue(snapshot.guardian_healthy)
        self.assertTrue(snapshot.user_consent)
        self.assertTrue(snapshot.microphone_permission)
        self.assertTrue(snapshot.speaker_permission)
        self.assertEqual(snapshot.generation, self.lifecycle.snapshot().generation)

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
