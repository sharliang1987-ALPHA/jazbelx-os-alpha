import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from guardian_session_request_client import (
    GuardianSessionRequestClient,
    GuardianSessionClientError,
)


class FakeGuardianSocket:
    def __init__(self, path, response):
        self.path = str(path)
        self.response = response
        self.requests = []
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(4)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        for _ in range(4):
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                data = bytearray()
                while b"\n" not in data:
                    chunk = conn.recv(1024)
                    if not chunk:
                        break
                    data.extend(chunk)
                self.requests.append(json.loads(bytes(data).split(b"\n", 1)[0]))
                response = self.response
                conn.sendall(json.dumps(response, separators=(",", ":")).encode() + b"\n")

    def close(self):
        self.server.close()
        Path(self.path).unlink(missing_ok=True)
        self.thread.join(timeout=1)


class GuardianSessionRequestClientTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "guardian.sock"
        self.success = {
            "ok": True, "code": "accepted", "state": "authorized",
            "session_id": "session-a", "generation": 42, "reason": "explicit_consent_recorded",
        }
        self.server = FakeGuardianSocket(self.path, self.success)
        self.client = GuardianSessionRequestClient(self.path)

    def tearDown(self):
        self.server.close()
        self.temp.cleanup()

    def test_bind_and_consent_requests_send_no_caller_identity(self):
        result = self.client.grant_consent(["microphone", "speaker"])
        self.assertEqual(result.state, "authorized")
        request = self.server.requests[0]
        self.assertEqual(request, {
            "protocol": GuardianSessionRequestClient.PROTOCOL,
            "operation": "grant_consent",
            "resources": ["microphone", "speaker"],
        })
        self.assertFalse({"pid", "uid", "session_id", "permission"} & set(request))

    def test_resource_list_is_validated_before_transport(self):
        for resources in ([], ["unknown"], ["microphone", "microphone"], ["speaker", 2], "microphone"):
            with self.subTest(resources=resources), self.assertRaises(ValueError):
                self.client.grant_consent(resources)
        self.assertEqual(self.server.requests, [])

    def test_resource_scoped_revocation_sends_only_selected_voice_resources(self):
        result = self.client.revoke_consent(["microphone"])
        self.assertEqual(result.state, "authorized")
        request = self.server.requests[0]
        self.assertEqual(request, {
            "protocol": GuardianSessionRequestClient.PROTOCOL,
            "operation": "revoke_consent",
            "resources": ["microphone"],
        })

    def test_invalid_resource_scoped_revocation_is_rejected_before_transport(self):
        for resources in ([], ["renderer"], ["microphone", "microphone"], "microphone"):
            with self.subTest(resources=resources), self.assertRaises(ValueError):
                self.client.revoke_consent(resources)
        self.assertEqual(self.server.requests, [])

    def test_denied_request_raises_without_exposing_internal_details(self):
        self.server.response = {"ok": False, "code": "peer_not_bound"}
        with self.assertRaisesRegex(GuardianSessionClientError, "peer_not_bound"):
            self.client.bind()

    def test_malformed_success_response_fails_closed(self):
        self.server.response = {
            "ok": True, "code": "accepted", "state": "authorized",
            "session_id": "session-a", "generation": True, "reason": "bad",
        }
        with self.assertRaises(GuardianSessionClientError):
            self.client.grant_consent(["microphone"])

    def test_path_and_timeout_are_bounded(self):
        with self.assertRaises(ValueError):
            GuardianSessionRequestClient("relative.sock")
        with self.assertRaises(ValueError):
            GuardianSessionRequestClient(self.path, timeout_seconds=0)


if __name__ == "__main__":
    unittest.main()
