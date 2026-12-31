import threading
import unittest
from tts_contract import AudioChunk
from audio_output_pump import (
    AudioOutputError, AudioOutputPump, AudioOutputState, PCMOutputFormat,
)


class FakeSink:
    def __init__(self):
        self.writes = []
        self.drained = False
        self.aborted = False
        self.entered = threading.Event()
        self.release = threading.Event()
        self.block = False
    def write(self, payload):
        self.entered.set()
        if self.block:
            self.release.wait(2)
        if self.aborted:
            raise RuntimeError("sink aborted")
        self.writes.append(payload)
    def drain(self):
        self.drained = True
    def abort(self):
        self.aborted = True
        self.release.set()


class FakeSession:
    def __init__(self, chunks, session_id="s-1"):
        self.session_id = session_id
        self.chunks = chunks
        self.closed = False
    def __iter__(self):
        return iter(self.chunks)
    def close(self):
        self.closed = True


class AudioOutputPumpTests(unittest.TestCase):
    def setUp(self):
        self.sink = FakeSink()
        self.allowed = True
        self.checks = []
        self.pump = AudioOutputPump(
            self.sink, lambda sid: self.checks.append(sid) or self.allowed,
            audio_format=PCMOutputFormat(24000, 1),
        )

    def test_writes_pcm_and_drains_after_final_chunk(self):
        session = FakeSession([AudioChunk("s-1", 0, b"\x00\x00" * 8, True)])
        result = self.pump.play(session)
        self.assertEqual(result.chunks_written, 1)
        self.assertEqual(result.bytes_written, 16)
        self.assertTrue(self.sink.drained)
        self.assertEqual(self.pump.state, AudioOutputState.COMPLETED)
        self.assertEqual(len(self.checks), 2)

    def test_guardian_denial_aborts_before_device_write(self):
        self.allowed = False
        session = FakeSession([AudioChunk("s-1", 0, b"\x00\x00", True)])
        with self.assertRaisesRegex(AudioOutputError, "Guardian denied"):
            self.pump.play(session)
        self.assertEqual(self.sink.writes, [])
        self.assertTrue(self.sink.aborted)
        self.assertEqual(self.pump.state, AudioOutputState.FAILED)

    def test_rejects_wrong_session_and_sequence(self):
        session = FakeSession([AudioChunk("other", 0, b"\x00\x00", True)])
        with self.assertRaises(AudioOutputError):
            self.pump.play(session)
        self.assertEqual(self.sink.writes, [])

    def test_rejects_misaligned_pcm_frame(self):
        session = FakeSession([AudioChunk("s-1", 0, b"\x00", True)])
        with self.assertRaisesRegex(AudioOutputError, "inside an audio frame"):
            self.pump.play(session)

    def test_rejects_discontinuous_sequence(self):
        session = FakeSession([
            AudioChunk("s-1", 0, b"\x00\x00", False),
            AudioChunk("s-1", 2, b"\x00\x00", True),
        ])
        with self.assertRaisesRegex(AudioOutputError, "sequence"):
            self.pump.play(session)

    def test_enforces_total_output_budget(self):
        pump = AudioOutputPump(self.sink, lambda sid: True, max_total_bytes=4)
        session = FakeSession([AudioChunk("s-1", 0, b"\x00\x00" * 3, True)])
        with self.assertRaisesRegex(AudioOutputError, "byte budget"):
            pump.play(session)

    def test_stop_aborts_blocked_sink_without_waiting_for_play_lock(self):
        self.sink.block = True
        session = FakeSession([AudioChunk("s-1", 0, b"\x00\x00", True)])
        errors = []
        thread = threading.Thread(target=lambda: self._play_capture(session, errors))
        thread.start()
        self.assertTrue(self.sink.entered.wait(1))
        self.assertTrue(self.pump.stop(session))
        thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertTrue(session.closed)
        self.assertTrue(self.sink.aborted)
        self.assertEqual(self.pump.state, AudioOutputState.STOPPED)

    def test_stop_rejects_foreign_session(self):
        session = FakeSession([AudioChunk("s-1", 0, b"\x00\x00", True)])
        self.pump._state = AudioOutputState.PLAYING
        self.pump._session_id = "s-1"
        with self.assertRaisesRegex(AudioOutputError, "another session"):
            self.pump.stop(FakeSession([], "foreign"))

    def _play_capture(self, session, errors):
        try:
            self.pump.play(session)
        except Exception as exc:
            errors.append(exc)


if __name__ == "__main__":
    unittest.main()
