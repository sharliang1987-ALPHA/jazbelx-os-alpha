import unittest

from guardian_pcm_transport_protocol import GuardianPCMFrame
from alpha_energy_vad import AlphaEnergyVAD, AlphaVADError


def frame(sequence, amplitude, *, timestamp=None, session="s1", generation=1,
          rate=16000, samples=160):
    sample = int(amplitude).to_bytes(2, "little", signed=True)
    return GuardianPCMFrame(
        session_id=session,
        generation=generation,
        sequence=sequence,
        captured_monotonic_ms=sequence * 10 if timestamp is None else timestamp,
        sample_rate_hz=rate,
        channels=1,
        payload=sample * samples,
    )


class AlphaEnergyVADTests(unittest.TestCase):
    def test_detects_speech_with_preroll_and_silence_hangover(self):
        vad = AlphaEnergyVAD(
            start_rms=500, stop_rms=250, silence_duration_ms=20,
            pre_roll_ms=20, min_speech_ms=20, max_utterance_ms=500,
        )
        self.assertIsNone(vad.process(frame(0, 50)))
        self.assertIsNone(vad.process(frame(1, 700)))
        self.assertTrue(vad.active)
        self.assertIsNone(vad.process(frame(2, 800)))
        self.assertIsNone(vad.process(frame(3, 0)))
        segment = vad.process(frame(4, 0))
        self.assertIsNotNone(segment)
        self.assertEqual(segment.session_id, "s1")
        self.assertEqual(segment.generation, 1)
        self.assertEqual(segment.sample_rate_hz, 16000)
        self.assertEqual(segment.channels, 1)
        self.assertGreaterEqual(segment.duration_ms, 30)
        self.assertEqual(segment.speech_frames, 2)
        self.assertEqual(len(segment.pcm_s16le), 160 * 2 * 5)
        self.assertFalse(vad.active)

    def test_flush_emits_minimum_length_active_segment(self):
        vad = AlphaEnergyVAD(start_rms=400, min_speech_ms=10, pre_roll_ms=0)
        vad.process(frame(0, 900))
        segment = vad.flush()
        self.assertIsNotNone(segment)
        self.assertEqual(segment.speech_frames, 1)
        self.assertFalse(vad.active)

    def test_short_noise_is_discarded(self):
        vad = AlphaEnergyVAD(
            start_rms=500, stop_rms=250, silence_duration_ms=10,
            pre_roll_ms=0, min_speech_ms=100, max_utterance_ms=500,
        )
        vad.process(frame(0, 900))
        segment = vad.process(frame(1, 0))
        self.assertIsNone(segment)

    def test_single_impulse_followed_by_silence_is_discarded(self):
        vad = AlphaEnergyVAD(
            start_rms=500, stop_rms=250, silence_duration_ms=120,
            pre_roll_ms=0, min_speech_ms=100, max_utterance_ms=500,
        )
        self.assertIsNone(vad.process(frame(0, 900)))
        segment = None
        for sequence in range(1, 13):
            segment = vad.process(frame(sequence, 0))
        self.assertIsNone(segment)

    def test_active_frames_include_preroll_for_pipeline(self):
        vad = AlphaEnergyVAD(start_rms=500, stop_rms=250, pre_roll_ms=20)
        vad.process(frame(0, 20))
        vad.process(frame(1, 900))
        self.assertEqual([item.sequence for item in vad.active_frames], [0, 1])

    def test_maximum_utterance_is_bounded(self):
        vad = AlphaEnergyVAD(
            start_rms=400, stop_rms=200, silence_duration_ms=1000,
            pre_roll_ms=0, min_speech_ms=10, max_utterance_ms=30,
        )
        self.assertIsNone(vad.process(frame(0, 900)))
        self.assertIsNone(vad.process(frame(1, 900)))
        segment = vad.process(frame(2, 900))
        self.assertIsNotNone(segment)
        self.assertLessEqual(segment.duration_ms, 30)

    def test_session_change_discards_old_segment(self):
        vad = AlphaEnergyVAD(start_rms=400, pre_roll_ms=0, min_speech_ms=10)
        vad.process(frame(0, 900, session="old"))
        self.assertIsNone(vad.process(frame(1, 900, session="new")))
        self.assertEqual(vad.buffered_bytes, 320)

    def test_rejects_stereo_frames(self):
        stereo = GuardianPCMFrame(
            session_id="s1", generation=1, sequence=0,
            captured_monotonic_ms=0, sample_rate_hz=16000, channels=2,
            payload=b"\x00\x00\x00\x00" * 160,
        )
        with self.assertRaisesRegex(AlphaVADError, "mono"):
            AlphaEnergyVAD().process(stereo)

    def test_rejects_non_frame_input(self):
        with self.assertRaises(AlphaVADError):
            AlphaEnergyVAD().process(b"not a frame")

    def test_rejects_invalid_configuration(self):
        with self.assertRaises(AlphaVADError):
            AlphaEnergyVAD(start_rms=200, stop_rms=300)


if __name__ == "__main__":
    unittest.main()
