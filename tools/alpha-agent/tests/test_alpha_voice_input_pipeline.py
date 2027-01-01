import unittest

from alpha_energy_vad import AlphaEnergyVAD
from alpha_sherpa_streaming_asr import ASRTranscriptUpdate
from alpha_voice_input_pipeline import AlphaVoiceInputPipeline, AlphaVoiceInputPipelineError
from guardian_pcm_transport_protocol import GuardianPCMFrame

class FakeASR:
    def __init__(self):
        self.accepted = []
        self.resets = 0
        self.closed = False
    def accept_frame(self, frame):
        self.accepted.append(frame)
        return ASRTranscriptUpdate(frame.session_id, frame.generation, "parcial", False, len(self.accepted) * 10)
    def finish_utterance(self):
        if not self.accepted:
            return None
        frame = self.accepted[-1]
        return ASRTranscriptUpdate(frame.session_id, frame.generation, "final", True, len(self.accepted) * 10)
    def reset(self):
        self.resets += 1
        self.accepted.clear()
    def close(self):
        self.closed = True

def frame(sequence, amplitude, *, session="s1", generation=1):
    return GuardianPCMFrame(session_id=session, generation=generation, sequence=sequence,
        captured_monotonic_ms=sequence * 10, sample_rate_hz=16000, channels=1,
        payload=int(amplitude).to_bytes(2, "little", signed=True) * 160)

class AlphaVoiceInputPipelineTests(unittest.TestCase):
    def setUp(self):
        self.asr = FakeASR()
        self.vad = AlphaEnergyVAD(start_rms=500, stop_rms=250, silence_duration_ms=20,
            pre_roll_ms=20, min_speech_ms=20, max_utterance_ms=500)
        self.updates = []
        self.pipeline = AlphaVoiceInputPipeline(self.asr, vad=self.vad, on_transcript=self.updates.append)

    def tearDown(self):
        self.pipeline.close()

    def test_vad_preroll_is_sent_only_after_speech_activation(self):
        self.assertEqual(self.pipeline.process_frame(frame(0, 20)), ())
        self.assertEqual(self.asr.accepted, [])
        self.assertEqual(self.pipeline.process_frame(frame(1, 900)), ())
        self.assertEqual([item.sequence for item in self.asr.accepted], [0, 1])

    def test_partials_wait_for_minimum_speech_and_final_is_emitted(self):
        self.pipeline.process_frame(frame(0, 900))
        partials = self.pipeline.process_frame(frame(1, 900))
        self.assertEqual(len(partials), 1)
        self.assertFalse(partials[0].is_final)
        self.assertEqual(self.pipeline.process_frame(frame(2, 0)), ())
        final = self.pipeline.process_frame(frame(3, 0))
        self.assertEqual(len(final), 1)
        self.assertTrue(final[0].is_final)
        self.assertEqual(final[0].text, "final")
        self.assertFalse(self.pipeline.active)

    def test_impulsive_noise_never_reaches_transcript_callback(self):
        self.pipeline.process_frame(frame(0, 900))
        for sequence in range(1, 13):
            result = self.pipeline.process_frame(frame(sequence, 0))
        self.assertEqual(self.updates, [])
        self.assertGreaterEqual(self.asr.resets, 1)

    def test_generation_change_discards_previous_asr_context(self):
        self.pipeline.process_frame(frame(0, 900))
        before = self.asr.resets
        self.pipeline.process_frame(frame(1, 900, session="s2", generation=2))
        self.assertGreater(self.asr.resets, before)
        self.assertTrue(self.pipeline.active)
        self.assertEqual(self.pipeline._asr_context, ("s2", 2))

    def test_rejects_wrong_audio_format(self):
        bad = GuardianPCMFrame(session_id="s1", generation=1, sequence=0,
            captured_monotonic_ms=0, sample_rate_hz=8000, channels=1, payload=b"\x00\x00" * 160)
        with self.assertRaisesRegex(AlphaVoiceInputPipelineError, "16000 Hz"):
            self.pipeline.process_frame(bad)

    def test_reset_discards_pending_audio_and_close_is_terminal(self):
        self.pipeline.process_frame(frame(0, 900))
        self.pipeline.reset()
        self.assertFalse(self.pipeline.active)
        self.assertIsNone(self.pipeline._asr_context)
        self.pipeline.close()
        self.assertTrue(self.asr.closed)
        with self.assertRaisesRegex(AlphaVoiceInputPipelineError, "closed"):
            self.pipeline.process_frame(frame(1, 900))

if __name__ == "__main__":
    unittest.main()
