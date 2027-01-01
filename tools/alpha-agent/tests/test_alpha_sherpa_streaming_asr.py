import unittest

from guardian_pcm_transport_protocol import GuardianPCMFrame
from alpha_sherpa_streaming_asr import AlphaASRError, SherpaOnnxStreamingASR

class FakeStream:
    def __init__(self):
        self.chunks = []
        self.finished = False
        self.text = ""
        self.ready = False
    def accept_waveform(self, sample_rate, samples):
        self.chunks.append((sample_rate, samples))
        self.ready = True
    def input_finished(self):
        self.finished = True
        self.ready = True

class FakeRecognizer:
    def __init__(self):
        self.streams = []
        self.fixed_text = None
    def create_stream(self):
        stream = FakeStream()
        self.streams.append(stream)
        return stream
    def is_ready(self, stream):
        return stream.ready
    def decode_stream(self, stream):
        stream.ready = False
        stream.text = self.fixed_text or ("transcript " + str(len(stream.chunks)))
    def get_result(self, stream):
        return stream.text

def pcm_frame(sequence, *, session="s1", generation=1, payload=b"\x00\x00" * 160, rate=16000, channels=1):
    return GuardianPCMFrame(session_id=session, generation=generation, sequence=sequence,
        captured_monotonic_ms=sequence * 10, sample_rate_hz=rate, channels=channels, payload=payload)

class SherpaStreamingASRTests(unittest.TestCase):
    def setUp(self):
        self.recognizer = FakeRecognizer()
        self.adapter = SherpaOnnxStreamingASR("/not-used", recognizer=self.recognizer,
            sample_converter=lambda payload: tuple(payload))

    def tearDown(self):
        self.adapter.close()

    def test_emits_incremental_updates_and_finalizes_utterance(self):
        first = self.adapter.accept_frame(pcm_frame(0))
        second = self.adapter.accept_frame(pcm_frame(1))
        self.assertEqual(first.text, "transcript 1")
        self.assertFalse(first.is_final)
        self.assertEqual(second.text, "transcript 2")
        self.assertEqual(second.audio_duration_ms, 20)
        final = self.adapter.finish_utterance()
        self.assertTrue(final.is_final)
        self.assertEqual(final.text, "transcript 2")
        self.assertTrue(self.recognizer.streams[0].finished)
        self.assertEqual(len(self.recognizer.streams), 2)

    def test_suppresses_unchanged_partial_result(self):
        self.adapter.accept_frame(pcm_frame(0))
        self.recognizer.fixed_text = "transcript 1"
        self.assertIsNone(self.adapter.accept_frame(pcm_frame(1)))

    def test_rejects_stereo_and_wrong_sample_rate(self):
        with self.assertRaisesRegex(AlphaASRError, "mono PCM16LE"):
            self.adapter.accept_frame(pcm_frame(0, channels=2, payload=b"\x00\x00\x00\x00" * 160))
        with self.assertRaisesRegex(AlphaASRError, "mono PCM16LE"):
            self.adapter.accept_frame(pcm_frame(0, rate=8000))

    def test_rejects_oversized_frame(self):
        with self.assertRaisesRegex(AlphaASRError, "duration bound"):
            self.adapter.accept_frame(pcm_frame(0, payload=b"\x00\x00" * 4000))

    def test_rejects_replay(self):
        self.adapter.accept_frame(pcm_frame(3))
        with self.assertRaisesRegex(AlphaASRError, "sequence replay"):
            self.adapter.accept_frame(pcm_frame(3))

    def test_session_change_resets_and_rejects_cross_session_frame(self):
        self.adapter.accept_frame(pcm_frame(0))
        with self.assertRaisesRegex(AlphaASRError, "session or generation changed"):
            self.adapter.accept_frame(pcm_frame(1, session="s2"))
        self.assertEqual(len(self.recognizer.streams), 2)
        self.assertEqual(self.adapter._audio_duration_ms, 0)

    def test_reset_discards_partial_transcript(self):
        self.adapter.accept_frame(pcm_frame(0))
        self.adapter.reset()
        self.assertIsNone(self.adapter.finish_utterance())
        self.assertEqual(self.adapter._session_id, None)

    def test_close_is_terminal(self):
        self.adapter.close()
        with self.assertRaisesRegex(AlphaASRError, "closed"):
            self.adapter.accept_frame(pcm_frame(0))

if __name__ == "__main__":
    unittest.main()