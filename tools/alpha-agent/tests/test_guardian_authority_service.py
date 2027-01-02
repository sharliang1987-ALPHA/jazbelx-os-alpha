import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from guardian_authority_service import (
    GuardianAuthorityService,
    GuardianAuthorityServiceError,
    GuardianAuthorityServiceState,
)
from guardian_authority_lifecycle import GuardianLifecycleState
from guardian_logind_session_resolver import GuardianLogindSession
from guardian_snapshot_ipc_server import GuardianSnapshotUnixIPCServer
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore
from guardian_lifecycle_snapshot_adapter import GuardianOSPermissionEvidence
from pipewire_capability_probe import (
    PipeWireCapabilityProbe, PipeWireCapabilityState, PipeWireDeviceState,
)


class FakeResolver:
    def resolve(self, peer_pid, peer_uid):
        if peer_pid != os.getpid() or peer_uid != os.getuid():
            raise RuntimeError("unexpected test peer")
        return GuardianLogindSession(
            "service-test-session", peer_uid, "seat0", "wayland",
            "user", "active", peer_pid,
        )


class GuardianAuthorityServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o750)
        os.chown(self.temp.name, os.getuid(), os.getegid())
        self.socket_path = os.path.join(self.temp.name, "guardian.sock")
        self.generation_path = os.path.join(self.temp.name, "generation.json")

    def tearDown(self):
        self.temp.cleanup()

    def make_service(self, socket_path=None, **kwargs):
        return GuardianAuthorityService(
            socket_path=socket_path or self.socket_path,
            generation_state_path=self.generation_path,
            expected_uid=os.getuid(),
            allowed_gid=os.getegid(),
            resolver=FakeResolver(),
            monitor_interval_seconds=0.1,
            **kwargs,
        )

    def request(self, operation="bind", resources=None):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(self.socket_path)
            request = {
                "protocol": "alpha.guardian.session-request.v1",
                "operation": operation,
            }
            if resources is not None:
                request["resources"] = resources
            client.sendall(json.dumps(request).encode() + b"\n")
            data = bytearray()
            while b"\n" not in data:
                chunk = client.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
            return json.loads(bytes(data).split(b"\n", 1)[0])

    def test_start_composes_ipc_and_monitor_then_shutdown_revokes_session(self):
        service = self.make_service()
        service.start()
        self.assertEqual(service.state, GuardianAuthorityServiceState.RUNNING)
        response = self.request()
        self.assertTrue(response["ok"])
        self.assertEqual(response["session_id"], "service-test-session")
        self.assertEqual(
            service.lifecycle_snapshot.state, GuardianLifecycleState.SESSION_BOUND
        )

        service.close()
        self.assertEqual(service.state, GuardianAuthorityServiceState.STOPPED)
        self.assertEqual(
            service.lifecycle_snapshot.state, GuardianLifecycleState.STOPPED
        )
        self.assertFalse(os.path.exists(self.socket_path))

    def test_lifecycle_transitions_publish_authenticated_fail_closed_snapshots(self):
        snapshot_path = os.path.join(self.temp.name, "voice-snapshot.sock")
        sequence_path = os.path.join(self.temp.name, "snapshot-sequence.json")
        store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(),
            clock_ms=lambda: time.monotonic_ns() // 1_000_000,
            max_age_ms=1000,
        )
        snapshot_server = GuardianSnapshotUnixIPCServer(
            snapshot_path, store, expected_uid=os.getuid()
        )
        snapshot_server.bind()
        snapshot_thread = threading.Thread(
            target=snapshot_server.serve_forever, daemon=True
        )
        snapshot_thread.start()
        service = self.make_service(
            snapshot_socket_path=snapshot_path,
            snapshot_sequence_state_path=sequence_path,
        )
        try:
            service.start()
            self.assertTrue(store.available)
            self.assertFalse(store().user_consent)

            bound = self.request("bind")
            self.assertTrue(bound["ok"])
            self.assertEqual(store().generation, bound["generation"])
            self.assertFalse(store().microphone_permission)

            granted = self.request(
                "grant_consent", ["microphone", "speaker", "renderer"]
            )
            self.assertTrue(granted["ok"])
            self.assertTrue(store().user_consent)
            self.assertFalse(store().microphone_permission)
            self.assertFalse(store().speaker_permission)
            self.assertFalse(store().renderer_permission)

            revoked = self.request("revoke_consent")
            self.assertTrue(revoked["ok"])
            self.assertFalse(store().user_consent)
        finally:
            service.close()
            snapshot_server.close()
            snapshot_thread.join(timeout=1)

    def test_injected_trusted_platform_evidence_is_used_without_changing_fail_closed_defaults(self):
        class AvailableProbe(PipeWireCapabilityProbe):
            def inspect(self):
                device = PipeWireDeviceState(True, 1)
                return PipeWireCapabilityState(device, device)

        snapshot_path = os.path.join(self.temp.name, "voice-snapshot-injected.sock")
        sequence_path = os.path.join(self.temp.name, "snapshot-sequence-injected.json")
        store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(),
            clock_ms=lambda: time.monotonic_ns() // 1_000_000,
            max_age_ms=1000,
        )
        snapshot_server = GuardianSnapshotUnixIPCServer(
            snapshot_path, store, expected_uid=os.getuid()
        )
        snapshot_thread = threading.Thread(
            target=snapshot_server.serve_forever, daemon=True
        )
        snapshot_thread.start()
        service = self.make_service(
            snapshot_socket_path=snapshot_path,
            snapshot_sequence_state_path=sequence_path,
            permission_provider=lambda _lifecycle: GuardianOSPermissionEvidence(
                True, True, True
            ),
            device_probe=AvailableProbe(),
        )
        try:
            service.start()
            self.assertTrue(self.request("bind")["ok"])
            self.assertTrue(self.request(
                "grant_consent", ["microphone", "speaker", "renderer"]
            )["ok"])
            snapshot = store()
            self.assertTrue(snapshot.microphone_permission)
            self.assertTrue(snapshot.microphone_available)
            self.assertTrue(snapshot.speaker_permission)
            self.assertTrue(snapshot.speaker_available)
            self.assertTrue(snapshot.renderer_permission)
        finally:
            service.close()
            snapshot_server.close()
            snapshot_thread.join(timeout=1)

    def test_invalid_platform_adapter_is_rejected_before_start(self):
        with self.assertRaises(TypeError):
            self.make_service(permission_provider=object())
        with self.assertRaises(TypeError):
            self.make_service(device_probe=object())

    def test_existing_socket_path_fails_closed_and_lifecycle_is_failed(self):
        with open(self.socket_path, "w", encoding="utf-8") as stream:
            stream.write("do not replace")
        service = self.make_service()
        with self.assertRaises(GuardianAuthorityServiceError):
            service.start()
        self.assertEqual(service.state, GuardianAuthorityServiceState.FAILED)
        self.assertTrue(os.path.isfile(self.socket_path))
        self.assertEqual(
            service.lifecycle_snapshot.state, GuardianLifecycleState.FAILED
        )

    def test_ipc_thread_failure_during_startup_fails_closed(self):
        class BrokenServer:
            active_peer = None
            def __init__(self, *_args, **_kwargs):
                self.closed = False
            def bind(self):
                return None
            def serve_forever(self):
                raise RuntimeError('simulated accept failure')
            def close(self):
                self.closed = True
            def clear_active_peer(self, *_args):
                return None

        service = self.make_service()
        with patch('guardian_authority_service.GuardianSessionRequestUnixServer', BrokenServer):
            with self.assertRaises(GuardianAuthorityServiceError):
                service.start()
        self.assertEqual(service.state, GuardianAuthorityServiceState.FAILED)
        self.assertEqual(service.lifecycle_snapshot.state, GuardianLifecycleState.FAILED)

    def test_service_cannot_be_started_twice(self):
        service = self.make_service()
        service.start()
        with self.assertRaises(GuardianAuthorityServiceError):
            service.start()
        service.close()


if __name__ == "__main__":
    unittest.main()
