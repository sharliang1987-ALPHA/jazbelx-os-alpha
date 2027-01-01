import os
import socket
import struct
import time
import unittest

from guardian_pcm_stream_broker import GuardianPCMStreamBroker, GuardianPCMStreamBrokerError
from guardian_pcm_stream_receiver import GuardianPCMStreamReceiver
from guardian_pcm_transport_protocol import decode_pcm_frame
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot
from pipewire_audio_input_capture import PCMInputFormat


class FakeCapture:
    def __init__(self, payload):
        self.payload = payload
        self.stopped = False

    def read_chunk(self, *, timeout_seconds=0.25):
        return self.payload

    def stop(self):
        self.stopped = True


def allowed_snapshot(now, generation=5):
    return GuardianVoiceSnapshot(
        guardian_healthy=True,
        user_consent=True,
        microphone_permission=True,
        microphone_available=True,
        speaker_permission=True,
        speaker_available=True,
        renderer_permission=True,
        renderer_available=True,
        captured_monotonic_ms=now,
        generation=generation,
    )


class GuardianPCMStreamBrokerTests(unittest.TestCase):
    def setUp(self):
        self.left, self.right = socket.socketpair()
        self.now = int(time.monotonic() * 1000)
        self.snapshot = allowed_snapshot(self.now)
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now)
        self.capture = FakeCapture(b"\x00\x01" * 160)
        self.broker = GuardianPCMStreamBroker(
            self.left,
            self.capture,
            lambda: self.snapshot,
            self.gate,
            expected_worker_uid=os.geteuid(),
            session_id="desktop-session",
            generation=5,
            audio_format=PCMInputFormat(16000, 1),
            clock_ms=lambda: self.now,
        )

    def tearDown(self):
        self.broker.close()
        self.right.close()

    def test_authenticates_worker_and_sends_guardian_bound_pcm(self):
        self.assertTrue(self.broker.send_next_frame())
        receiver = GuardianPCMStreamReceiver(
            self.right,
            expected_peer_uid=os.geteuid(),
            session_id="desktop-session",
            generation=5,
            clock_ms=lambda: self.now,
            authorization_check=lambda: True,
        )
        frame = receiver.read_frame()
        self.assertEqual(frame.sequence, 0)
        self.assertEqual(frame.payload, self.capture.payload)
        receiver.close()

    def test_rejects_generation_mismatch_and_stops_capture(self):
        self.snapshot = allowed_snapshot(self.now, generation=6)
        with self.assertRaisesRegex(GuardianPCMStreamBrokerError, "generation"):
            self.broker.send_next_frame()
        self.assertTrue(self.capture.stopped)

    def test_rechecks_authority_after_capture_and_discards_changed_snapshot(self):
        calls = iter((self.snapshot, allowed_snapshot(self.now, generation=6)))
        self.broker._snapshot_provider = lambda: next(calls)
        with self.assertRaisesRegex(GuardianPCMStreamBrokerError, "changed during"):
            self.broker.send_next_frame()
        self.assertTrue(self.capture.stopped)

    def test_rejects_oversized_capture_payload(self):
        self.capture.payload = b"x" * (64 * 1024 + 2)
        with self.assertRaisesRegex(GuardianPCMStreamBrokerError, "oversized"):
            self.broker.send_next_frame()

    def test_rejects_invalid_peer_uid(self):
        self.broker.close()
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        with self.assertRaisesRegex(GuardianPCMStreamBrokerError, "not alpha-voice"):
            GuardianPCMStreamBroker(
                left, self.capture, lambda: self.snapshot, self.gate,
                expected_worker_uid=os.geteuid() + 10000,
                session_id="desktop-session", generation=5,
                clock_ms=lambda: self.now,
            )


if __name__ == "__main__":
    unittest.main()
