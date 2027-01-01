import json
import os
import socket
import tempfile
import unittest
from unittest.mock import patch

from guardian_authority_service import (
    GuardianAuthorityService,
    GuardianAuthorityServiceError,
    GuardianAuthorityServiceState,
)
from guardian_authority_lifecycle import GuardianLifecycleState
from guardian_logind_session_resolver import GuardianLogindSession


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

    def make_service(self, socket_path=None):
        return GuardianAuthorityService(
            socket_path=socket_path or self.socket_path,
            generation_state_path=self.generation_path,
            expected_uid=os.getuid(),
            allowed_gid=os.getegid(),
            resolver=FakeResolver(),
            monitor_interval_seconds=0.1,
        )

    def request(self, operation="bind"):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(self.socket_path)
            client.sendall(json.dumps({
                "protocol": "alpha.guardian.session-request.v1",
                "operation": operation,
            }).encode() + b"\n")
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
