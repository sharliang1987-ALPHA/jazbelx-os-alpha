import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

from alpha_voice_bootstrap import (
    AlphaVoiceBootstrapError,
    create_voice_runtime,
    resolve_guardian_service_identity,
    resolve_voice_worker_identity,
)


class AlphaVoiceBootstrapTests(unittest.TestCase):
    def test_resolves_dedicated_guardian_service_uid_and_gid(self):
        with patch("alpha_voice_bootstrap.grp.getgrnam", return_value=SimpleNamespace(gr_gid=991)), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(pw_uid=992, pw_gid=991)), \
             patch("alpha_voice_bootstrap.os.getuid", return_value=1000):
            self.assertEqual(resolve_guardian_service_identity(), (992, 991))

    def test_rejects_guardian_account_equal_to_desktop_uid(self):
        with patch("alpha_voice_bootstrap.grp.getgrnam", return_value=SimpleNamespace(gr_gid=991)), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(pw_uid=1000, pw_gid=991)):
            with self.assertRaises(AlphaVoiceBootstrapError):
                resolve_guardian_service_identity(desktop_uid=1000)

    def test_rejects_guardian_account_with_unexpected_primary_group(self):
        with patch("alpha_voice_bootstrap.grp.getgrnam", return_value=SimpleNamespace(gr_gid=991)), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(pw_uid=992, pw_gid=993)):
            with self.assertRaises(AlphaVoiceBootstrapError):
                resolve_guardian_service_identity(desktop_uid=1000)


    def test_resolves_isolated_alpha_voice_uid_and_gid(self):
        groups = [
            SimpleNamespace(gr_gid=29, gr_mem=[]),
            SimpleNamespace(gr_gid=991, gr_mem=[]),
        ]
        with patch("alpha_voice_bootstrap.grp.getgrnam", side_effect=[
                 SimpleNamespace(gr_gid=992), SimpleNamespace(gr_gid=29), SimpleNamespace(gr_gid=991)]), \
             patch("alpha_voice_bootstrap.grp.getgrall", return_value=groups), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(
                 pw_name="alpha-voice", pw_uid=993, pw_gid=992,
                 pw_dir="/nonexistent", pw_shell="/usr/sbin/nologin")), \
             patch("alpha_voice_bootstrap.os.getuid", return_value=1000):
            self.assertEqual(resolve_voice_worker_identity(), (993, 992))

    def test_rejects_alpha_voice_with_desktop_uid_or_wrong_shell(self):
        with patch("alpha_voice_bootstrap.grp.getgrnam", side_effect=[
                 SimpleNamespace(gr_gid=992), SimpleNamespace(gr_gid=991)]), \
             patch("alpha_voice_bootstrap.grp.getgrall", return_value=[]), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(
                 pw_name="alpha-voice", pw_uid=1000, pw_gid=991,
                 pw_dir="/nonexistent", pw_shell="/bin/bash")):
            with self.assertRaises(AlphaVoiceBootstrapError):
                resolve_voice_worker_identity(desktop_uid=1000)

    def test_rejects_alpha_voice_membership_in_audio_or_guardian_group(self):
        with patch("alpha_voice_bootstrap.grp.getgrnam", side_effect=[
                 SimpleNamespace(gr_gid=992), SimpleNamespace(gr_gid=29), SimpleNamespace(gr_gid=991)]), \
             patch("alpha_voice_bootstrap.grp.getgrall", return_value=[
                 SimpleNamespace(gr_gid=29, gr_mem=["alpha-voice"]),
                 SimpleNamespace(gr_gid=991, gr_mem=[])]), \
             patch("alpha_voice_bootstrap.pwd.getpwnam", return_value=SimpleNamespace(
                 pw_name="alpha-voice", pw_uid=993, pw_gid=992,
                 pw_dir="/nonexistent", pw_shell="/usr/sbin/nologin")):
            with self.assertRaises(AlphaVoiceBootstrapError):
                resolve_voice_worker_identity(desktop_uid=1000)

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
