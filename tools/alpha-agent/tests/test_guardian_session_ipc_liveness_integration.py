import json
import os
import socket
import tempfile
import threading
import unittest

from guardian_authority_lifecycle import GuardianAuthorityLifecycle, GuardianLifecycleState
from guardian_logind_session_resolver import GuardianLogindSession, GuardianSessionResolutionError
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator
from guardian_session_liveness_monitor import GuardianSessionLivenessMonitor
from guardian_session_request_ipc_server import GuardianSessionRequestUnixServer
from guardian_session_request_client import GuardianSessionRequestClient


class FakeResolver:
    def __init__(self):
        self.session = GuardianLogindSession(
            "session-integration", os.getuid(), "seat0", "wayland",
            "user", "active", os.getpid(),
        )
        self.error = None

    def resolve(self, pid, uid):
        if self.error is not None:
            raise self.error
        if pid != os.getpid() or uid != os.getuid():
            raise GuardianSessionResolutionError("peer mismatch")
        return self.session


class GuardianSessionIPCLivenessIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o750)
        lifecycle = GuardianAuthorityLifecycle()
        lifecycle.start()
        lifecycle.mark_ready()
        self.lifecycle = lifecycle
        self.resolver = FakeResolver()
        self.coordinator = GuardianSessionBindingCoordinator(lifecycle, self.resolver)
        self.server = GuardianSessionRequestUnixServer(
            self.temp.name + "/guardian-session.sock",
            self.coordinator,
            expected_uid=os.getuid(),
            allowed_gid=os.getgid(),
        )
        self.server.bind()
        self.server_thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.server_thread.start()
        self.client = GuardianSessionRequestClient(self.server.path)
        self.monitor = GuardianSessionLivenessMonitor(
            self.coordinator,
            lambda: self.server.active_peer,
            interval_seconds=0.1,
            on_session_lost=self.server.clear_active_peer,
        )

    def tearDown(self):
        self.server.close()
        self.server_thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, operation):
        payload = {
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": operation,
        }
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(self.server.path))
            client.sendall(json.dumps(payload).encode("utf-8") + b"\n")
            data = bytearray()
            while b"\n" not in data:
                chunk = client.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
            return json.loads(bytes(data).split(b"\n", 1)[0])

    def test_desktop_client_completes_real_bind_consent_and_revocation_protocol(self):
        bound = self.client.bind()
        self.assertEqual(bound.state, "session_bound")
        self.assertEqual(bound.session_id, "session-integration")
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))

        authorized = self.client.grant_consent(["microphone", "speaker"])
        self.assertEqual(authorized.state, "authorized")
        self.assertGreater(authorized.generation, bound.generation)
        self.assertEqual(
            self.lifecycle.snapshot().consent_resources,
            ("microphone", "speaker"),
        )

        revoked = self.client.revoke_consent()
        self.assertEqual(revoked.state, "session_bound")
        self.assertGreater(revoked.generation, authorized.generation)
        self.assertEqual(self.lifecycle.snapshot().consent_resources, ())
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))

    def test_monitor_revalidates_the_peer_published_by_ipc_server(self):
        response = self.request("bind")
        self.assertTrue(response["ok"])
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))

        snapshot = self.monitor.check_once()

        self.assertEqual(snapshot.state, GuardianLifecycleState.SESSION_BOUND)
        self.assertEqual(snapshot.session_id, "session-integration")
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))

    def test_monitor_revocation_clears_ipc_peer_binding(self):
        response = self.request("bind")
        self.assertTrue(response["ok"])
        self.lifecycle.grant_consent({"microphone", "speaker"})
        self.assertIsNotNone(self.server.active_peer)

        self.resolver.error = GuardianSessionResolutionError("session disappeared")
        snapshot = self.monitor.check_once()

        self.assertEqual(snapshot.state, GuardianLifecycleState.READY)
        self.assertIsNone(snapshot.session_id)
        self.assertEqual(snapshot.consent_resources, ())
        self.assertIsNone(self.server.active_peer)

        # The monitor's callback clears the stale peer; a subsequent bind can
        # be evaluated afresh rather than being blocked by an obsolete PID/UID.
        self.resolver.error = None
        rebound = self.request("bind")
        self.assertTrue(rebound["ok"])
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))


if __name__ == "__main__":
    unittest.main()
