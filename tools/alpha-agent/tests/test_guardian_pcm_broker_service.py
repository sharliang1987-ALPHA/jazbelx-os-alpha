import os
import socket
import time
import unittest

from guardian_pcm_broker_service import (
    GuardianPCMBrokerService,
    GuardianPCMBrokerServiceError,
)
from guardian_pcm_stream_broker import GuardianPCMStreamBroker
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot


class FakeCapture:
    def __init__(self):
        self.stopped = False
        self.reads = 0

    def read_chunk(self, *, timeout_seconds=0.25):
        self.reads += 1
        return b"\x00\x01" * 160

    def stop(self):
        self.stopped = True


class FakeListener:
    def __init__(self, connection):
        self.connection = connection
        self.closed = False

    def accept(self, *, timeout_seconds=0.25):
        connection, self.connection = self.connection, None
        return connection

    def close(self):
        self.closed = True


class GuardianPCMBrokerServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.monotonic() * 1000)
        self.snapshot = GuardianVoiceSnapshot(
            True, True, True, True, True, True, True, True, self.now, 9
        )
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now)
        self.capture_calls = []
        self.capture = FakeCapture()

    def service(self, connection, *, expected_uid=None, snapshot=None):
        return GuardianPCMBrokerService(
            FakeListener(connection),
            lambda: self.capture_calls.append(True) or self.capture,
            lambda: self.snapshot if snapshot is None else snapshot,
            self.gate,
            expected_worker_uid=os.geteuid() if expected_uid is None else expected_uid,
            session_id="desktop-session",
            generation=9,
            clock_ms=lambda: self.now,
        )

    def test_authenticates_peer_before_opening_capture(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        service = self.service(left)
        sent = service.serve_once(max_frames=1)
        self.assertEqual(sent, 1)
        self.assertEqual(self.capture_calls, [True])
        self.assertTrue(self.capture.stopped)

    def test_rejects_wrong_peer_without_opening_capture(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        service = self.service(left, expected_uid=os.geteuid() + 10000)
        with self.assertRaisesRegex(GuardianPCMBrokerServiceError, "credentials"):
            service.serve_once(max_frames=1)
        self.assertEqual(self.capture_calls, [])
        self.assertFalse(self.capture.stopped)

    def test_rejects_guardian_denial_without_opening_capture(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        denied = GuardianVoiceSnapshot(
            True, False, True, True, True, True, True, True, self.now, 9
        )
        service = self.service(left, snapshot=denied)
        with self.assertRaises(Exception):
            service.serve_once(max_frames=1)
        self.assertEqual(self.capture_calls, [])

    def test_stop_before_accept_never_opens_capture(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        service = self.service(left)
        service.stop()
        with self.assertRaisesRegex(GuardianPCMBrokerServiceError, "stopping"):
            service.serve_once(max_frames=1)
        self.assertEqual(self.capture_calls, [])
        self.assertFalse(self.capture.stopped)

    def test_close_closes_listener(self):
        left, right = socket.socketpair()
        self.addCleanup(right.close)
        listener = FakeListener(left)
        service = GuardianPCMBrokerService(
            listener, lambda: self.capture, lambda: self.snapshot, self.gate,
            expected_worker_uid=os.geteuid(), session_id="desktop-session",
            generation=9,
        )
        service.close()
        self.assertTrue(listener.closed)
        with self.assertRaises(GuardianPCMBrokerServiceError):
            service.serve_once(max_frames=1)


if __name__ == "__main__":
    unittest.main()
