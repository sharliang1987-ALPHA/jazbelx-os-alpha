import os
import tempfile
import threading
import unittest
from pathlib import Path

from guardian_snapshot_ipc_publisher import (
    GuardianSnapshotPublisherError,
    GuardianSnapshotUnixPublisher,
)
from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_voice_gate import GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore


class GuardianSnapshotUnixPublisherIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 9000
        self.sequence = 40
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
        self.publisher = GuardianSnapshotUnixPublisher(
            self.path, self.next_sequence, expected_peer_uid=os.getuid()
        )

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=1)
        self.temp.cleanup()

    def next_sequence(self):
        value = self.sequence
        self.sequence += 1
        return value

    def snapshot(self, **changes):
        fields = {
            "guardian_healthy": True,
            "user_consent": True,
            "microphone_permission": True,
            "microphone_available": True,
            "speaker_permission": True,
            "speaker_available": True,
            "renderer_permission": True,
            "renderer_available": True,
            "captured_monotonic_ms": self.now,
            "generation": 3,
        }
        fields.update(changes)
        return GuardianVoiceSnapshot(**fields)

    def test_publisher_delivers_snapshot_and_checks_ack(self):
        sequence = self.publisher.publish(self.snapshot())
        self.assertEqual(sequence, 40)
        received = self.store.get_snapshot()
        self.assertEqual(received.generation, 3)
        self.assertTrue(received.microphone_permission)
        self.assertEqual(self.store.last_sequence, 40)

    def test_sequential_publications_are_accepted(self):
        self.publisher.publish(self.snapshot())
        second = self.publisher.publish(
            self.snapshot(generation=4, captured_monotonic_ms=self.now)
        )
        self.assertEqual(second, 41)
        self.assertEqual(self.store.last_generation, 4)

    def test_server_rejects_replayed_sequence(self):
        self.publisher.publish(self.snapshot())
        replay = GuardianSnapshotUnixPublisher(self.path, lambda: 40, expected_peer_uid=os.getuid())
        with self.assertRaises(GuardianSnapshotPublisherError):
            replay.publish(self.snapshot())
        self.assertEqual(self.store.last_sequence, 40)

    def test_stale_snapshot_is_rejected_by_server(self):
        with self.assertRaises(GuardianSnapshotPublisherError):
            self.publisher.publish(
                self.snapshot(captured_monotonic_ms=self.now - 1001)
            )
        self.assertFalse(self.store.available)

    def test_invalid_snapshot_is_rejected_before_transport(self):
        with self.assertRaises(GuardianSnapshotPublisherError):
            self.publisher.publish(self.snapshot(user_consent=1))
        self.assertEqual(self.store.last_sequence, -1)

    def test_invalid_sequence_provider_is_rejected(self):
        publisher = GuardianSnapshotUnixPublisher(self.path, lambda: True, expected_peer_uid=os.getuid())
        with self.assertRaises(GuardianSnapshotPublisherError):
            publisher.publish(self.snapshot())

    def test_unexpected_socket_peer_uid_is_rejected_before_sending_snapshot(self):
        publisher = GuardianSnapshotUnixPublisher(
            self.path, self.next_sequence, expected_peer_uid=os.getuid() + 1
        )
        with self.assertRaises(GuardianSnapshotPublisherError):
            publisher.publish(self.snapshot())
        self.assertFalse(self.store.available)

    def test_unavailable_server_fails_without_false_success(self):
        self.server.close()
        self.thread.join(timeout=1)
        with self.assertRaises(GuardianSnapshotPublisherError):
            self.publisher.publish(self.snapshot())


if __name__ == "__main__":
    unittest.main()
