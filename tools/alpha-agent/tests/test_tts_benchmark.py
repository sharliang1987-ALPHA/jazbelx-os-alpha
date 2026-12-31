import json
import tempfile
import unittest
import wave
from pathlib import Path

from tts_benchmark import BenchmarkError, analyze_run, inspect_wav


def write_test_wav(path: Path, frames: int = 2400):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x00\x00" * frames)


class TTSBenchmarkTests(unittest.TestCase):
    def valid_payload(self):
        return {
            "schema_version": 1,
            "provider_id": "fixture",
            "model_id": "fixture-v1",
            "device": "cpu",
            "offline": True,
            "measurements": [{
                "utterance_id": "esmx-001",
                "audio_file": "sample.wav",
                "first_chunk_ms": 120,
                "synthesis_ms": 250,
                "peak_ram_mb": 256,
                "peak_vram_mb": 0,
            }],
        }

    def test_inspects_pcm_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            write_test_wav(path)
            result = inspect_wav(path)
            self.assertEqual(result["duration_ms"], 100.0)
            self.assertEqual(result["sample_rate_hz"], 24000)
            self.assertEqual(result["clipped_samples"], 0)

    def test_computes_latency_and_rtf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_test_wav(root / "sample.wav")
            result = analyze_run(self.valid_payload(), root)
            self.assertEqual(result["summary"]["median_first_chunk_ms"], 120)
            self.assertEqual(result["summary"]["median_real_time_factor"], 2.5)
            self.assertEqual(result["perceptual_review"]["status"], "required")

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.valid_payload()
            payload["measurements"][0]["audio_file"] = "../outside.wav"
            with self.assertRaises(BenchmarkError):
                analyze_run(payload, Path(tmp))

    def test_rejects_duplicate_utterance_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_test_wav(root / "sample.wav")
            payload = self.valid_payload()
            payload["measurements"].append(dict(payload["measurements"][0]))
            with self.assertRaises(BenchmarkError):
                analyze_run(payload, root)

    def test_rejects_boolean_measurements(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_test_wav(root / "sample.wav")
            payload = self.valid_payload()
            payload["measurements"][0]["first_chunk_ms"] = True
            with self.assertRaises(BenchmarkError):
                analyze_run(payload, root)

    def test_rejects_missing_or_extra_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload = self.valid_payload()
            payload["unexpected"] = 1
            with self.assertRaises(BenchmarkError):
                analyze_run(payload, Path(tmp))


if __name__ == "__main__":
    unittest.main()
