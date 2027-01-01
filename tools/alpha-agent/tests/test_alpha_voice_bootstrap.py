import tempfile
import unittest
from pathlib import Path

from alpha_voice_bootstrap import (
    AlphaVoiceBootstrapError,
    create_voice_runtime,
)


class AlphaVoiceBootstrapTests(unittest.TestCase):
    def test_missing_config_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "voice.conf"
            with self.assertRaises(AlphaVoiceBootstrapError):
                create_voice_runtime(missing)

    def test_disabled_config_does_not_create_voice_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "voice.conf"
            config.write_text("[voice]\nenabled = false\n", encoding="utf-8")
            with self.assertRaises(AlphaVoiceBootstrapError):
                create_voice_runtime(config)

    def test_incomplete_config_fails_before_device_or_worker_start(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "voice.conf"
            config.write_text("[voice]\nenabled = true\nprovider_id = piper-tts\n", encoding="utf-8")
            with self.assertRaises(AlphaVoiceBootstrapError):
                create_voice_runtime(config)


if __name__ == "__main__":
    unittest.main()
