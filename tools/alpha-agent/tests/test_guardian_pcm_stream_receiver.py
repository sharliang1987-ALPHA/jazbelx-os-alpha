import socket
import time
import unittest
from unittest.mock import patch

from guardian_pcm_transport_protocol import GuardianPCMFrame, encode_pcm_frame
from guardian_pcm_stream_receiver import GuardianPCMStreamError, GuardianPCMStreamReceiver


class GuardianPCMStreamReceiverTests(unittest.TestCase):
    def setUp(self):
        self.left, self.right = socket.socketpair()
        self.now = int(time.monotonic() * 1000)
        self.authorized = True
        self.receiver = GuardianPCMStreamReceiver(
            self.left,
            expected_peer_uid=__import__("os").geteuid(),
            session_id="session-a",
            generation=4,
            clock_ms=lambda: self.now,
            authorization_check=lambda: self.authorized,
        )
        self.frame = GuardianPCMFrame(
            session_id="session-a",
            generation=4,
            sequence=1,
            captured_monotonic_ms=self.now,
            sample_rate_hz=16000,
            channels=1,
            payload=b"\x00\x01" * 160,
        )

    def tearDown(self):
        self.receiver.close()
        self.right.close()

    def test_authenticates_peer_and_receives_valid_frame(self):
        self.right.sendall(encode_pcm_frame(self.frame))
        self.assertEqual(self.receiver.read_frame(), self.frame)
        self.assertEqual(self.receiver.peer_uid, __import__("os").geteuid())

    def test_rechecks_guardian_authorization_before_read(self):
        self.authorized = False
        with self.assertRaisesRegex(GuardianPCMStreamError, "authorization"):
            self.receiver.read_frame()

    def test_discards_frame_if_consent_is_revoked_during_receive(self):
        checks = iter((True, False))
        self.receiver._authorization_check = lambda: next(checks)
        self.right.sendall(encode_pcm_frame(self.frame))
        with self.assertRaisesRegex(GuardianPCMStreamError, "revoked during"):
            self.receiver.read_frame()
        self.assertTrue(self.receiver._closed)

    def test_rejects_wrong_peer_uid(self):
        self.receiver.close()
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        with self.assertRaisesRegex(GuardianPCMStreamError, "credentials"):
            GuardianPCMStreamReceiver(
                left,
                expected_peer_uid=__import__("os").geteuid() + 10000,
                session_id="session-a",
                generation=4,
                clock_ms=lambda: self.now,
                authorization_check=lambda: True,
            )

    def test_rejects_replayed_sequence_and_closes_stream(self):
        encoded = encode_pcm_frame(self.frame)
        self.right.sendall(encoded + encoded)
        self.assertEqual(self.receiver.read_frame(), self.frame)
        with self.assertRaisesRegex(GuardianPCMStreamError, "replay"):
            self.receiver.read_frame()
        self.assertTrue(self.receiver._closed)


if __name__ == "__main__":
    unittest.main()
