#!/usr/bin/env python3
"""Dependency-free regression tests for ALPHA's optional voice controller."""
import importlib.util
import pathlib
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_voice.py"
spec = importlib.util.spec_from_file_location("alpha_voice", MODULE)
voice_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(voice_module)
AlphaVoice = voice_module.AlphaVoice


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
