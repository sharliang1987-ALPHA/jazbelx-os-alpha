import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_snapshot_ipc_publisher import GuardianSnapshotUnixPublisher
from guardian_snapshot_query_ipc import (
    GuardianSnapshotQueryError, GuardianSnapshotUnixQueryClient,
    GuardianSnapshotUnixQueryServer,
)
from guardian_snapshot_sequence_store import FileGuardianSequenceProvider
from guardian_voice_gate import GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore


class GuardianSnapshotQueryIPCTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "query.sock"
        os.chmod(self.temp.name, 0o710)
        self.now = time.monotonic_ns() // 1_000_000
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), clock_ms=lambda: self.now, max_age_ms=2000)
        self.snapshot = GuardianVoiceSnapshot(
            True, True, True, True, True, True, True, True, self.now, 1)
        self.store.publish_authenticated(self.snapshot, peer_uid=os.getuid(),
                                         peer_pid=os.getpid(), sequence=1)
        self.server = GuardianSnapshotUnixQueryServer(
            self.path, self.store, expected_uid=os.getuid(), allowed_gid=os.getgid())
        self.server.bind()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = GuardianSnapshotUnixQueryClient(
            self.path, expected_peer_uid=os.getuid(),
            clock_ms=lambda: self.now, max_age_ms=2000)

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=1)
        self.temp.cleanup()

    def test_authenticated_query_returns_fresh_snapshot(self):
        result = self.client()
        self.assertEqual(result, self.snapshot)
        self.assertEqual(self.client(), self.snapshot)

    def test_new_sequence_can_publish_new_generation(self):
        self.now = time.monotonic_ns() // 1_000_000
        updated = GuardianVoiceSnapshot(
            True, False, True, True, True, True, True, True, self.now, 2)
        self.store.publish_authenticated(updated, peer_uid=os.getuid(),
                                         peer_pid=os.getpid(), sequence=2)
        self.assertEqual(self.client(), updated)

    def test_stale_snapshot_is_not_returned(self):
        self.now = self.snapshot.captured_monotonic_ms + 3000
        with self.assertRaises(GuardianSnapshotQueryError):
            self.client()

    def test_wrong_server_uid_is_rejected(self):
        client = GuardianSnapshotUnixQueryClient(
            self.path, expected_peer_uid=os.getuid() + 1,
            clock_ms=lambda: self.now, max_age_ms=2000)
        with self.assertRaises(GuardianSnapshotQueryError):
            client()

    def test_missing_snapshot_fails_closed(self):
        self.store.clear()
        with self.assertRaises(GuardianSnapshotQueryError):
            self.client()


if __name__ == "__main__":
    unittest.main()
