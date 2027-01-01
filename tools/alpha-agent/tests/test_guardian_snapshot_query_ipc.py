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

    def test_peer_group_authorization_accepts_supplementary_transport_group(self):
        import socket
        import struct

        class Peer:
            def getsockopt(self, level, option, size):
                self.asserted = (level, option, size)
                return struct.pack("2I", 1000, 991)

        peer = Peer()
        self.assertTrue(GuardianSnapshotUnixQueryServer._peer_has_allowed_group(
            peer, primary_gid=1000, allowed_gid=991))

    def test_peer_group_authorization_rejects_missing_or_unavailable_group(self):
        import struct

        class Peer:
            def __init__(self, raw=None, fail=False):
                self.raw, self.fail = raw, fail

            def getsockopt(self, *_args):
                if self.fail:
                    raise OSError("peer groups unavailable")
                return self.raw

        self.assertFalse(GuardianSnapshotUnixQueryServer._peer_has_allowed_group(
            Peer(struct.pack("2I", 1000, 1001)), primary_gid=1000, allowed_gid=991))
        self.assertFalse(GuardianSnapshotUnixQueryServer._peer_has_allowed_group(
            Peer(fail=True), primary_gid=1000, allowed_gid=991))
        self.assertFalse(GuardianSnapshotUnixQueryServer._peer_has_allowed_group(
            Peer(b"\\x01"), primary_gid=1000, allowed_gid=991))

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
