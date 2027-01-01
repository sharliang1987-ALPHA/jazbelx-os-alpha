import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from guardian_snapshot_ipc_server import (
    GuardianSnapshotIPCError, GuardianSnapshotUnixIPCServer,
)
from guardian_voice_gate import GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore


class GuardianSnapshotUnixIPCServerTests(unittest.TestCase):
    def setUp(self):
        self.now = 10000
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "guardian-snapshot.sock"
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), expected_pid=os.getpid(),
            clock_ms=lambda: self.now, max_age_ms=500,
        )
        self.server = GuardianSnapshotUnixIPCServer(
            self.path, self.store, expected_uid=os.getuid()
        )
        self.server.bind()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=1)
        self.temp.cleanup()

    def snapshot_fields(self, **changes):
        fields = {
            "guardian_healthy": True, "user_consent": True,
            "microphone_permission": True, "microphone_available": True,
            "speaker_permission": True, "speaker_available": True,
            "renderer_permission": True, "renderer_available": True,
            "captured_monotonic_ms": self.now, "generation": 1,
        }
        fields.update(changes)
        return fields

    def envelope(self, sequence=1, **changes):
        fields = self.snapshot_fields(**changes)
        return {
            "protocol": "alpha.guardian.voice-snapshot.v1",
            "sequence": sequence, "snapshot": fields,
        }

    def send_raw(self, raw):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2)
        client.connect(str(self.path))
        client.sendall(raw)
        result = json.loads(client.recv(1024))
        client.close()
        return result

    def send(self, payload):
        return self.send_raw(json.dumps(payload).encode() + b"\n")

    def test_authenticated_snapshot_is_published(self):
        result = self.send(self.envelope())
        self.assertTrue(result["ok"])
        self.assertEqual(result["code"], "accepted")
        self.assertEqual(result["sequence"], 1)
        self.assertEqual(self.store().generation, 1)
        self.assertTrue(self.store().speaker_available)

    def test_protocol_version_and_exact_fields_are_required(self):
        invalid = [
            {**self.envelope(), "protocol": "alpha.guardian.voice-snapshot.v2"},
            {**self.envelope(), "extra": True},
            {**self.envelope(), "snapshot": {**self.snapshot_fields(), "extra": 1}},
            {key: value for key, value in self.envelope().items() if key != "snapshot"},
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                self.assertFalse(self.send(payload)["ok"])
        self.assertFalse(self.store.available)

    def test_duplicate_json_keys_are_rejected(self):
        raw = (b'{"protocol":"alpha.guardian.voice-snapshot.v1",'
               b'"sequence":1,"sequence":2,"snapshot":{}}\n')
        self.assertFalse(self.send_raw(raw)["ok"])
        self.assertFalse(self.store.available)

    def test_capability_fields_must_be_real_booleans(self):
        for value in (1, "true", None):
            with self.subTest(value=value):
                self.assertFalse(self.send(self.envelope(user_consent=value))["ok"])
        self.assertFalse(self.store.available)

    def test_wrong_peer_uid_is_rejected(self):
        self.server.expected_uid = os.getuid() + 1
        result = self.send(self.envelope())
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "peer_uid_denied")
        self.assertFalse(self.store.available)

    def test_store_rejects_peer_pid_not_configured(self):
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), expected_pid=os.getpid() + 1,
            clock_ms=lambda: self.now, max_age_ms=500,
        )
        self.server.store = self.store
        self.assertFalse(self.send(self.envelope())["ok"])
        self.assertFalse(self.store.available)

    def test_replay_sequence_is_rejected(self):
        self.assertTrue(self.send(self.envelope(sequence=3))["ok"])
        self.assertFalse(self.send(self.envelope(sequence=3))["ok"])
        self.assertEqual(self.store.last_sequence, 3)

    def test_oversized_frame_is_rejected(self):
        self.assertFalse(self.send_raw(b"x" * (self.server.MAX_MESSAGE_BYTES + 1) + b"\n")["ok"])
        self.assertFalse(self.store.available)

    def test_future_or_stale_snapshot_is_rejected(self):
        for stamp in (self.now + 1, self.now - 501):
            with self.subTest(stamp=stamp):
                self.assertFalse(self.send(self.envelope(captured_monotonic_ms=stamp))["ok"])
        self.assertFalse(self.store.available)

    def test_socket_is_group_accessible_to_configured_guardian_service(self):
        group_dir = Path(self.temp.name) / "guardian-group"
        group_dir.mkdir(mode=0o750)
        os.chown(group_dir, os.getuid(), os.getgid())
        os.chmod(group_dir, 0o750)
        path = group_dir / "voice-snapshot.sock"
        server = GuardianSnapshotUnixIPCServer(
            path, self.store, expected_uid=os.getuid(), allowed_gid=os.getgid()
        )
        server.bind()
        try:
            info = path.lstat()
            self.assertEqual(info.st_uid, os.getuid())
            self.assertEqual(info.st_gid, os.getgid())
            self.assertEqual(info.st_mode & 0o777, 0o660)
        finally:
            server.close()

    def test_group_accessible_socket_rejects_unsearchable_or_wrong_group_parent(self):
        group_dir = Path(self.temp.name) / "guardian-wrong-group"
        group_dir.mkdir(mode=0o700)
        os.chown(group_dir, os.getuid(), os.getgid())
        os.chmod(group_dir, 0o700)
        server = GuardianSnapshotUnixIPCServer(
            group_dir / "voice-snapshot.sock",
            self.store,
            expected_uid=os.getuid(),
            allowed_gid=os.getgid(),
        )
        with self.assertRaises(GuardianSnapshotIPCError):
            server.bind()
        self.assertFalse((group_dir / "voice-snapshot.sock").exists())

    def test_socket_parent_symlink_is_rejected(self):
        real_dir = Path(self.temp.name) / "real-parent"
        real_dir.mkdir(mode=0o750)
        os.chown(real_dir, os.getuid(), os.getgid())
        os.chmod(real_dir, 0o750)
        link_dir = Path(self.temp.name) / "linked-parent"
        link_dir.symlink_to(real_dir, target_is_directory=True)
        server = GuardianSnapshotUnixIPCServer(
            link_dir / "voice-snapshot.sock", self.store, expected_uid=os.getuid()
        )
        with self.assertRaises(GuardianSnapshotIPCError):
            server.bind()

    def test_socket_is_private_and_removed_on_close(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.server.close()
        self.thread.join(timeout=1)
        self.assertFalse(self.path.exists())

    def test_existing_path_is_never_replaced(self):
        self.server.close()
        self.path.write_text("preserve")
        with self.assertRaises(GuardianSnapshotIPCError):
            self.server.bind()
        self.assertEqual(self.path.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
