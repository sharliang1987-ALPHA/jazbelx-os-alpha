import os
import socket
import threading
import time
import unittest

from guardian_pcm_transport_protocol import GuardianPCMFrame, encode_pcm_frame
from guardian_pcm_stream_receiver import GuardianPCMStreamReceiver
from guardian_pcm_worker import GuardianPCMWorker, GuardianPCMWorkerError


class GuardianPCMWorkerTests(unittest.TestCase):
    def make_pair(self):
        left, right = socket.socketpair()
        now = int(time.monotonic() * 1000)
        receiver = GuardianPCMStreamReceiver(
            left,
            expected_peer_uid=os.geteuid(),
            session_id="session-a",
            generation=2,
            clock_ms=lambda: int(time.monotonic() * 1000),
            authorization_check=lambda: True,
            read_timeout_seconds=0.5,
        )
        frame = GuardianPCMFrame(
            session_id="session-a",
            generation=2,
            sequence=0,
            captured_monotonic_ms=now,
            sample_rate_hz=16000,
            channels=1,
            payload=b"\x00\x00" * 160,
        )
        return receiver, right, frame

    def test_delivers_authenticated_frames_to_consumer(self):
        receiver, peer, frame = self.make_pair()
        self.addCleanup(peer.close)
        received = []
        worker = GuardianPCMWorker(receiver, received.append, max_frames=2)
        peer.sendall(encode_pcm_frame(frame))
        second = GuardianPCMFrame(
            session_id=frame.session_id,
            generation=frame.generation,
            sequence=1,
            captured_monotonic_ms=frame.captured_monotonic_ms,
            sample_rate_hz=frame.sample_rate_hz,
            channels=frame.channels,
            payload=frame.payload,
        )
        peer.sendall(encode_pcm_frame(second))
        self.assertEqual(worker.run(), 2)
        self.assertEqual(received, [frame, second])
        self.assertFalse(worker.running)

    def test_consumer_failure_closes_receiver(self):
        receiver, peer, frame = self.make_pair()
        self.addCleanup(peer.close)
        worker = GuardianPCMWorker(
            receiver,
            lambda _frame: (_ for _ in ()).throw(ValueError("consumer failed")),
        )
        peer.sendall(encode_pcm_frame(frame))
        with self.assertRaisesRegex(GuardianPCMWorkerError, "consumer failure"):
            worker.run()
        self.assertTrue(receiver._closed)

    def test_stop_before_run_prevents_frame_delivery(self):
        receiver, peer, frame = self.make_pair()
        self.addCleanup(peer.close)
        worker = GuardianPCMWorker(receiver, lambda _frame: self.fail("must not deliver"))
        worker.stop()
        self.assertEqual(worker.run(), 0)
        self.assertTrue(receiver._closed)

    def test_worker_cannot_run_twice(self):
        receiver, peer, _frame = self.make_pair()
        self.addCleanup(peer.close)
        worker = GuardianPCMWorker(receiver, lambda _frame: None, max_frames=1)
        now = int(time.monotonic() * 1000)
        frame = GuardianPCMFrame(
            session_id="session-a", generation=2, sequence=0,
            captured_monotonic_ms=now, sample_rate_hz=16000,
            channels=1, payload=b"\x00\x00" * 160,
        )
        peer.sendall(encode_pcm_frame(frame))
        self.assertEqual(worker.run(), 1)
        with self.assertRaisesRegex(GuardianPCMWorkerError, "closed"):
            worker.run()

    def test_rejects_unbounded_frame_count(self):
        receiver, peer, _frame = self.make_pair()
        self.addCleanup(peer.close)
        with self.assertRaises(ValueError):
            GuardianPCMWorker(receiver, lambda _frame: None, max_frames=0)
        receiver.close()


if __name__ == "__main__":
    unittest.main()
