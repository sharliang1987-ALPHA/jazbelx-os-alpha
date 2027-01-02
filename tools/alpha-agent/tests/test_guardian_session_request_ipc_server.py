import json
import os
import socket
import tempfile
import threading
import time
import unittest

from guardian_authority_lifecycle import GuardianAuthorityLifecycle
from guardian_logind_session_resolver import GuardianLogindSession
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator
from guardian_session_request_ipc_server import GuardianSessionRequestUnixServer


class FakeResolver:
    def __init__(self):
        self.session = GuardianLogindSession(
            "session-a", os.getuid(), "seat0", "wayland", "user", "active", os.getpid()
        )

    def resolve(self, pid, uid):
        if pid <= 0 or uid != os.getuid():
            raise RuntimeError("peer rejected")
        return self.session


class GuardianSessionRequestIPCServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.chmod(self.temp.name, 0o750)
        self.path = self.temp.name + "/guardian-session.sock"
        lifecycle = GuardianAuthorityLifecycle()
        lifecycle.start()
        lifecycle.mark_ready()
        self.coordinator = GuardianSessionBindingCoordinator(lifecycle, FakeResolver())
        self.server = GuardianSessionRequestUnixServer(
            self.path, self.coordinator, expected_uid=os.getuid(), allowed_gid=os.getgid()
        )
        self.server.bind()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, payload):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(self.path)
            client.sendall(json.dumps(payload).encode() + b"\n")
            data = bytearray()
            while b"\n" not in data:
                chunk = client.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
            return json.loads(bytes(data).split(b"\n", 1)[0])

    def test_rejects_symlink_socket_parent(self):
        real_dir = self.temp.name + "/real"
        link_dir = self.temp.name + "/linked"
        os.mkdir(real_dir, 0o750)
        os.symlink(real_dir, link_dir)
        server = GuardianSessionRequestUnixServer(
            link_dir + "/guardian.sock",
            self.coordinator,
            expected_uid=os.getuid(),
            allowed_gid=os.getgid(),
        )
        with self.assertRaises(Exception):
            server.bind()

    def test_socket_is_group_accessible_only_to_configured_peer_group(self):
        info = os.stat(self.path)
        self.assertEqual(info.st_gid, os.getgid())
        self.assertEqual(info.st_mode & 0o777, 0o660)

    def test_primary_gid_is_authorized_without_supplementary_lookup(self):
        class NoLookup:
            def getsockopt(self, *_args):
                raise AssertionError("primary GID should be sufficient")

        self.assertTrue(
            GuardianSessionRequestUnixServer._peer_has_allowed_group(
                NoLookup(), 1234, 1234
            )
        )

    def test_supplementary_kernel_group_is_authorized(self):
        class PeerGroups:
            def getsockopt(self, _level, _option, _size):
                return __import__("struct").pack("3I", 100, 200, 300)

        self.assertTrue(
            GuardianSessionRequestUnixServer._peer_has_allowed_group(
                PeerGroups(), 100, 300
            )
        )

    def test_missing_supplementary_group_is_denied(self):
        class PeerGroups:
            def getsockopt(self, _level, _option, _size):
                return __import__("struct").pack("2I", 100, 200)

        self.assertFalse(
            GuardianSessionRequestUnixServer._peer_has_allowed_group(
                PeerGroups(), 100, 300
            )
        )

    def test_unavailable_or_malformed_supplementary_groups_fail_closed(self):
        class Unavailable:
            def getsockopt(self, *_args):
                raise OSError("SO_PEERGROUPS unavailable")

        class Malformed:
            def getsockopt(self, *_args):
                return bytes((1, 2, 3))

        for peer in (Unavailable(), Malformed()):
            self.assertFalse(
                GuardianSessionRequestUnixServer._peer_has_allowed_group(
                    peer, 100, 300
                )
            )

    def test_bind_uses_kernel_peer_credentials_and_returns_session(self):
        response = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        self.assertTrue(response["ok"])
        self.assertEqual(response["session_id"], "session-a")
        self.assertEqual(response["state"], "session_bound")
        self.assertEqual(self.server.active_peer, (os.getpid(), os.getuid()))

    def test_rejects_caller_supplied_pid_uid_or_session(self):
        for extra in ({"pid": os.getpid()}, {"uid": os.getuid()}, {"session_id": "forged"}):
            response = self.request({
                "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
                "operation": "bind",
                **extra,
            })
            self.assertFalse(response["ok"])
            self.assertEqual(response["code"], "invalid_request")

    def test_rejects_unknown_operation(self):
        response = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
        })
        self.assertFalse(response["ok"])

    def test_explicit_consent_is_scoped_to_the_bound_peer_session(self):
        bind = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        self.assertTrue(bind["ok"])
        granted = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone", "speaker"],
        })
        self.assertTrue(granted["ok"])
        self.assertEqual(granted["state"], "authorized")
        self.assertEqual(self.coordinator._lifecycle.snapshot().consent_resources,
                         ("microphone", "speaker"))

        revoked = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "revoke_consent",
        })
        self.assertTrue(revoked["ok"])
        self.assertEqual(revoked["state"], "session_bound")
        self.assertEqual(self.coordinator._lifecycle.snapshot().consent_resources, ())

    def test_authorized_peer_can_extend_resource_consent_over_ipc(self):
        bound = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        self.assertTrue(bound["ok"])
        first = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["speaker", "renderer"],
        })
        self.assertTrue(first["ok"])
        extended = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone", "renderer"],
        })
        self.assertTrue(extended["ok"])
        self.assertEqual(extended["state"], "authorized")
        self.assertGreater(extended["generation"], first["generation"])
        self.assertEqual(
            self.coordinator._lifecycle.snapshot().consent_resources,
            ("microphone", "renderer", "speaker"),
        )

    def test_consent_requires_bound_peer_and_strict_resource_list(self):
        unbound = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone"],
        })
        self.assertFalse(unbound["ok"])
        self.assertEqual(unbound["code"], "peer_not_bound")

        self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        invalid_resources = (
            [],
            ["unknown"],
            ["microphone", "microphone"],
            ["microphone", 1],
            ["microphone", "speaker", "renderer", "extra"],
        )
        for resources in invalid_resources:
            with self.subTest(resources=resources):
                response = self.request({
                    "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
                    "operation": "grant_consent",
                    "resources": resources,
                })
                self.assertFalse(response["ok"])
                self.assertEqual(response["code"], "invalid_request")

    def test_partial_revocation_keeps_other_voice_direction_authorized(self):
        self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        granted = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone", "speaker", "renderer"],
        })
        self.assertTrue(granted["ok"])
        revoked = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "revoke_consent",
            "resources": ["microphone"],
        })
        self.assertTrue(revoked["ok"])
        self.assertEqual(revoked["state"], "authorized")
        self.assertEqual(
            self.coordinator._lifecycle.snapshot().consent_resources,
            ("renderer", "speaker"),
        )

    def test_consent_revalidates_logind_and_rejects_lost_session(self):
        self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        self.coordinator._resolver.session = None
        response = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone"],
        })
        self.assertFalse(response["ok"])
        self.assertEqual(response["code"], "peer_session_lost")
        self.assertIsNone(self.server.active_peer)
        self.assertEqual(self.coordinator._lifecycle.snapshot().state.value, "ready")

    def test_consent_request_rejects_caller_supplied_identity_or_session(self):
        self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        response = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone"],
            "session_id": "forged",
        })
        self.assertFalse(response["ok"])
        self.assertEqual(response["code"], "invalid_request")

    def test_revalidate_returns_same_bound_session(self):
        self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "bind",
        })
        response = self.request({
            "protocol": GuardianSessionRequestUnixServer.PROTOCOL,
            "operation": "revalidate",
        })
        self.assertTrue(response["ok"])
        self.assertEqual(response["session_id"], "session-a")


if __name__ == "__main__":
    unittest.main()
