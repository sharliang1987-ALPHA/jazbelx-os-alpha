import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tts_contract import SynthesisRequest, validate_audio_stream
from tts_provider_adapters import (
    PiperTTSProvider, VoxCPM2TTSProvider, TTSAdapterError,
)


class FakePiperVoice:
    def __init__(self, chunks):
        self.chunks = chunks
        self.received_text = None

    def synthesize(self, text):
        self.received_text = text
        yield from self.chunks


class FakeVoxModel:
    def __init__(self, chunks, sample_rate=48000):
        self.chunks = chunks
        self.tts_model = SimpleNamespace(sample_rate=sample_rate)
        self.received_text = None

    def generate_streaming(self, *, text):
        self.received_text = text
        yield from self.chunks


def piper_chunk(payload, rate=22050, width=2, channels=1):
    return SimpleNamespace(sample_rate=rate, sample_width=width,
        sample_channels=channels, audio_int16_bytes=payload)


class TTSProviderAdapterTests(unittest.TestCase):
    def setUp(self):
        self.request = SynthesisRequest("alpha-req-1", "Hola, Shar. Estoy aquí.")

    def test_piper_adapter_converts_ordered_pcm_chunks(self):
        voice = FakePiperVoice([piper_chunk(b"\x01\x00"), piper_chunk(b"\x02\x00")])
        provider = PiperTTSProvider(voice, 22050)
        metadata, chunks = provider.synthesize(self.request)
        result = list(validate_audio_stream(self.request.request_id, chunks))
        self.assertEqual(metadata.provider_id, "piper-tts")
        self.assertEqual(metadata.duration_ms, None)
        self.assertEqual([chunk.sequence for chunk in result], [0, 1])
        self.assertTrue(result[-1].final)
        self.assertEqual(voice.received_text, self.request.text)

    def test_piper_rejects_sample_rate_mismatch(self):
        provider = PiperTTSProvider(FakePiperVoice([piper_chunk(b"\x00\x00", rate=16000)]), 22050)
        _, chunks = provider.synthesize(self.request)
        with self.assertRaises(TTSAdapterError):
            list(chunks)

    def test_piper_rejects_non_pcm16_chunks(self):
        provider = PiperTTSProvider(FakePiperVoice([piper_chunk(b"\x00\x00", width=4)]), 22050)
        _, chunks = provider.synthesize(self.request)
        with self.assertRaises(TTSAdapterError):
            list(chunks)

    def test_piper_splits_large_chunks_below_contract_limit(self):
        provider = PiperTTSProvider(FakePiperVoice([piper_chunk(b"\x00\x00" * 140000)]), 22050)
        _, chunks = provider.synthesize(self.request)
        result = list(validate_audio_stream(self.request.request_id, chunks))
        self.assertEqual(len(result), 2)
        self.assertTrue(all(len(chunk.payload) <= 256 * 1024 for chunk in result))
        self.assertTrue(result[-1].final)

    def test_voxcpm2_adapter_converts_float_stream_to_pcm16(self):
        model = FakeVoxModel([[0.0, 0.5, -0.5], [0.25, -0.25]])
        provider = VoxCPM2TTSProvider(model)
        metadata, chunks = provider.synthesize(self.request)
        result = list(validate_audio_stream(self.request.request_id, chunks))
        self.assertEqual(metadata.audio_format.sample_rate_hz, 48000)
        self.assertEqual(metadata.provider_id, "voxcpm2")
        self.assertEqual([len(chunk.payload) for chunk in result], [6, 4])
        self.assertTrue(result[-1].final)
        self.assertEqual(model.received_text, self.request.text)

    def test_voxcpm2_rejects_out_of_range_or_nonfinite_samples(self):
        for samples in ([1.1], [float("nan")], [[0.1, 0.2]], []):
            with self.subTest(samples=samples):
                provider = VoxCPM2TTSProvider(FakeVoxModel([samples]))
                _, chunks = provider.synthesize(self.request)
                with self.assertRaises(TTSAdapterError):
                    list(chunks)

    def test_voxcpm2_rejects_invalid_sample_rate(self):
        with self.assertRaises(Exception):
            VoxCPM2TTSProvider(FakeVoxModel([], sample_rate=0))

    def test_empty_provider_output_is_not_success(self):
        for provider in (PiperTTSProvider(FakePiperVoice([]), 22050),
                         VoxCPM2TTSProvider(FakeVoxModel([]))):
            _, chunks = provider.synthesize(self.request)
            with self.assertRaises(TTSAdapterError):
                list(chunks)

    def test_local_loaders_reject_missing_assets_before_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(TTSAdapterError):
                PiperTTSProvider.load_local(root / "missing.onnx")
            with self.assertRaises(TTSAdapterError):
                VoxCPM2TTSProvider.load_local(root / "missing-model-dir")


if __name__ == "__main__":
    unittest.main()
