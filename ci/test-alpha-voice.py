#!/usr/bin/env python3
"""Dependency-free regression tests for ALPHA's optional voice controller."""
import importlib.util
import pathlib
import sys
import types
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_voice.py"
spec = importlib.util.spec_from_file_location("alpha_voice", MODULE)
voice_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice_module)
AlphaVoice = voice_module.AlphaVoice


class FakeSoundDevice:
    def __init__(self, device=None, error=None):
        self.device = device or {"name": "Fake microphone", "max_input_channels": 1,
                                 "default_samplerate": 48000}
        self.error = error

    def query_devices(self, kind=None):
        if self.error:
            raise self.error
        if kind != "input":
            raise AssertionError("probe must inspect input only")
        return self.device


class AlphaVoiceTests(unittest.TestCase):
    def setUp(self):
        self.commands = []
        self.statuses = []
        self.voice = AlphaVoice(self.commands.append, self.statuses.append, model_path="/missing/model")

    def test_ignores_speech_without_wake_word(self):
        self.voice._consume('{"text":"abre el navegador"}')
        self.assertEqual(self.commands, [])

    def test_wake_word_and_command_in_one_utterance(self):
        self.voice._consume('{"text":"alpha abre diagnóstico"}')
        self.assertEqual(self.commands, ["abre diagnóstico"])

    def test_bare_wake_word_arms_next_utterance(self):
        self.voice._consume('{"text":"alpha"}')
        self.assertEqual(self.commands, [])
        self.assertTrue(self.voice._armed)
        self.voice._consume('{"text":"abre diagnóstico"}')
        self.assertEqual(self.commands, ["abre diagnóstico"])
        self.assertFalse(self.voice._armed)

    def test_malformed_or_empty_recognition_is_ignored(self):
        self.voice._consume("not-json")
        self.voice._consume('{"text":""}')
        self.assertEqual(self.commands, [])

    def test_start_fails_cleanly_when_model_is_missing(self):
        with self.assertRaises(voice_module.VoiceError):
            self.voice.start()
        self.assertFalse(self.voice.active)

    def test_start_timeout_joins_worker_before_returning(self):
        class DelayedVoice(AlphaVoice):
            def _listen(self, _sd):
                self._stop.wait()
        sounddevice = types.ModuleType("sounddevice")
        sounddevice.query_devices = lambda kind=None: {
            "name": "Fake microphone", "max_input_channels": 1,
            "default_samplerate": 48000,
        }
        vosk = types.ModuleType("vosk")
        voice = DelayedVoice(
            self.commands.append, self.statuses.append,
            model_path="/present/model", startup_timeout=0.01,
        )
        from unittest.mock import patch
        with patch.object(voice_module.Path, "is_dir", return_value=True):
            with patch.dict(sys.modules, {"sounddevice": sounddevice, "vosk": vosk}):
                with self.assertRaisesRegex(voice_module.VoiceError, "tiempo límite"):
                    voice.start()
        self.assertIsNone(voice._thread)
        self.assertFalse(voice.active)

    def test_stop_aborts_capture_worker_and_is_idempotent(self):
        import threading

        class FakeStream:
            def __init__(self, release):
                self.release = release
                self.abort_calls = 0

            def abort(self):
                self.abort_calls += 1
                self.release.set()

        voice = AlphaVoice(self.commands.append, self.statuses.append,
                           model_path="/missing/model")
        release = threading.Event()
        worker = threading.Thread(target=release.wait, name="fake-alpha-capture")
        stream = FakeStream(release)
        voice._thread = worker
        voice._stream = stream
        voice._active = True
        worker.start()

        voice.stop(timeout=1.0)
        voice.stop(timeout=1.0)

        self.assertEqual(stream.abort_calls, 1)
        self.assertIsNone(voice._thread)
        self.assertFalse(voice.active)
        self.assertFalse(worker.is_alive())

    def test_shutdown_permanently_prevents_voice_restart(self):
        voice = AlphaVoice(self.commands.append, self.statuses.append,
                           model_path="/missing/model")
        voice.shutdown()
        with self.assertRaisesRegex(voice_module.VoiceError, "cerrado permanentemente"):
            voice.start()
        self.assertFalse(voice.active)

    def test_shutdown_aborts_worker_and_is_idempotent(self):
        import threading

        class FakeStream:
            def __init__(self, release):
                self.release = release
                self.abort_calls = 0

            def abort(self):
                self.abort_calls += 1
                self.release.set()

        voice = AlphaVoice(self.commands.append, self.statuses.append,
                           model_path="/missing/model")
        release = threading.Event()
        worker = threading.Thread(target=release.wait, name="shutdown-alpha-capture")
        stream = FakeStream(release)
        voice._thread = worker
        voice._stream = stream
        voice._active = True
        worker.start()

        voice.shutdown(timeout=1.0)
        voice.shutdown(timeout=1.0)

        self.assertEqual(stream.abort_calls, 1)
        self.assertIsNone(voice._thread)
        self.assertFalse(voice.active)
        self.assertFalse(worker.is_alive())
        self.assertTrue(voice._shutdown_requested)

    def test_stop_keeps_reference_when_worker_does_not_exit(self):
        import threading

        class FakeStream:
            def abort(self):
                pass

        voice = AlphaVoice(self.commands.append, self.statuses.append,
                           model_path="/missing/model")
        release = threading.Event()
        worker = threading.Thread(target=release.wait, name="stuck-alpha-capture")
        voice._thread = worker
        voice._stream = FakeStream()
        voice._active = True
        worker.start()
        try:
            with self.assertRaisesRegex(voice_module.VoiceError, "no se detuvo"):
                voice.stop(timeout=0.1)
            self.assertIs(voice._thread, worker)
            self.assertTrue(worker.is_alive())
        finally:
            release.set()
            worker.join(timeout=1.0)
            voice.stop(timeout=1.0)

    def test_second_voice_worker_cannot_claim_microphone(self):
        lock = voice_module._AUDIO_OWNER_LOCK
        self.assertTrue(lock.acquire(blocking=False))
        try:
            voice = AlphaVoice(self.commands.append, self.statuses.append,
                               model_path="/missing/model")
            voice._listen(object())
            self.assertIn("ya está siendo utilizado", voice._startup_error)
            self.assertTrue(voice._ready.is_set())
        finally:
            lock.release()

    def test_health_heartbeat_is_private_and_atomic(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alpha" / "voice-health.json"
            voice = AlphaVoice(self.commands.append, self.statuses.append,
                               model_path="/missing/model", health_path=str(path))
            voice._write_health("active", "Captura activa")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["state"], "active")
            self.assertEqual(data["detail"], "Captura activa")
            self.assertFalse(path.with_suffix(".tmp").exists())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_audio_probe_reports_default_input_without_capturing(self):
        report = voice_module.probe_audio_input(FakeSoundDevice())
        self.assertEqual(report["name"], "Fake microphone")
        self.assertEqual(report["channels"], 1)
        self.assertEqual(report["default_sample_rate"], 48000)

    def test_audio_probe_rejects_missing_input(self):
        with self.assertRaisesRegex(voice_module.VoiceError, "No hay un dispositivo"):
            voice_module.probe_audio_input(FakeSoundDevice({"name": "None", "max_input_channels": 0}))

    def test_audio_probe_surfaces_device_query_failure(self):
        with self.assertRaisesRegex(voice_module.VoiceError, "No se pudo consultar"):
            voice_module.probe_audio_input(FakeSoundDevice(error=OSError("permission denied")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
