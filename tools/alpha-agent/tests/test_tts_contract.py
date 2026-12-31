import unittest

from tts_contract import (
    AudioChunk, AudioFormat, SynthesisMetadata, SynthesisRequest, TTSContractError,\n    validate_audio_stream,
)


class TTSContractTests(unittest.TestCase):
    def test_accepts_alpha_mexican_spanish_request(self):
        request = SynthesisRequest("req-1", "Hola, Shar. Estoy aquí.")
        self.assertEqual(request.locale, "es-MX")
        self.assertEqual(request.profile_id, "alpha-warm-mx-v1")

    def test_rejects_other_locale_until_profile_is_explicitly_supported(self):
        with self.assertRaises(TTSContractError):
            SynthesisRequest("req-1", "Hello", locale="en-US")

    def test_rejects_empty_or_oversized_text(self):
        for value in ("  ", "x" * 20001):
            with self.subTest(value_length=len(value)):
                with self.assertRaises(TTSContractError):
                    SynthesisRequest("req-1", value)

    def test_accepts_pcm_audio_format(self):
        audio_format = AudioFormat(24000, 1, "pcm_s16le", "raw")
        self.assertEqual(audio_format.sample_rate_hz, 24000)

    def test_rejects_invalid_audio_format(self):
        cases = [
            (7999, 1, "pcm_s16le", "raw"),
            (24000, 3, "pcm_s16le", "raw"),
            (24000, 1, "unknown", "raw"),
            (24000, 1, "opus", "wav"),
            (24000, 1, "pcm_s16le", "ogg"),
            (24000, 1, [], "raw"),
            (24000, 1, "pcm_s16le", []),
        ]
        for args in cases:
            with self.subTest(args=args):
                with self.assertRaises(TTSContractError):
                    AudioFormat(*args)

    def test_accepts_valid_metadata(self):
        metadata = SynthesisMetadata(
            "req-1", AudioFormat(24000, 1, "pcm_s16le", "raw"),
            1200, "pcm_s16le", "test-provider",
        )
        self.assertEqual(metadata.duration_ms, 1200)

    def test_streaming_metadata_allows_unknown_duration(self):
        metadata = SynthesisMetadata(
            "req-1", AudioFormat(24000, 1, "pcm_s16le", "raw"),
            None, "pcm_s16le", "test-provider",
        )
        self.assertIsNone(metadata.duration_ms)

    def test_rejects_invalid_duration_values(self):
        for duration in (True, -1, 30 * 60 * 1000 + 1, "1200"):
            with self.subTest(duration=duration):
                with self.assertRaises(TTSContractError):
                    SynthesisMetadata(
                        "req-1", AudioFormat(24000, 1, "pcm_s16le", "raw"),
                        duration, "pcm_s16le", "test-provider",
                    )

    def test_accepts_bounded_audio_chunk(self):
        chunk = AudioChunk("req-1", 0, b"\x00\x01", final=True)
        self.assertTrue(chunk.final)

    def test_rejects_empty_oversized_or_misordered_chunks(self):
        cases = [
            ("req-1", -1, b"audio", False),
            ("req-1", 0, b"", False),
            ("req-1", 0, b"x" * (256 * 1024 + 1), False),
            ("req-1", 0, b"audio", 1),
        ]
        for args in cases:
            with self.subTest(sequence=args[1], size=len(args[2])):
                with self.assertRaises(TTSContractError):
                    AudioChunk(*args)


    def test_validates_complete_ordered_stream(self):
        chunks = [
            AudioChunk("req-1", 0, b"first"),
            AudioChunk("req-1", 1, b"last", final=True),
        ]
        self.assertEqual(list(validate_audio_stream("req-1", chunks)), chunks)

    def test_rejects_stream_with_missing_final_chunk(self):
        with self.assertRaises(TTSContractError):
            list(validate_audio_stream("req-1", [AudioChunk("req-1", 0, b"audio")]))

    def test_rejects_wrong_request_or_discontinuous_sequence(self):
        cases = [
            [AudioChunk("other", 0, b"audio", final=True)],
            [AudioChunk("req-1", 1, b"audio", final=True)],
        ]
        for chunks in cases:
            with self.subTest(chunks=chunks):
                with self.assertRaises(TTSContractError):
                    list(validate_audio_stream("req-1", chunks))

    def test_rejects_chunks_after_final(self):
        chunks = [
            AudioChunk("req-1", 0, b"final", final=True),
            AudioChunk("req-1", 1, b"extra"),
        ]
        with self.assertRaises(TTSContractError):
            list(validate_audio_stream("req-1", chunks))


if __name__ == "__main__":
    unittest.main()
