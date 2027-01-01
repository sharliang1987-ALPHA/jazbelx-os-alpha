import os
import threading
import unittest
from unittest.mock import patch

from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot
from pipewire_audio_input_capture import (
    AudioInputAuthorizationError,
    AudioInputCaptureError,
    PCMInputFormat,
    PipeWireAudioInputCapture,
)


class FakeProcess:
    def __init__(self, payload=b""):
        read_fd, write_fd = os.pipe()
        self.stdout = os.fdopen(read_fd, "rb", buffering=0)
        self.returncode = None
        def write_payload():
            if payload:
                os.write(write_fd, payload)
            os.close(write_fd)
        self.writer = threading.Thread(target=write_payload, daemon=True)
        self.writer.start()

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def wait(self, timeout=None):
        self.returncode = self.returncode if self.returncode is not None else 0
        return self.returncode

    def kill(self):
        self.returncode = -9


def snapshot(*, consent=True, microphone=True, generation=1):
    return GuardianVoiceSnapshot(
        guardian_healthy=True,
        user_consent=consent,
        microphone_permission=microphone,
        microphone_available=True,
        speaker_permission=True,
        speaker_available=True,
        renderer_permission=True,
        renderer_available=True,
        captured_monotonic_ms=1000,
        generation=generation,
    )


class PipeWireAudioInputCaptureTests(unittest.TestCase):
    def setUp(self):
        for target, value in (
            ("pipewire_audio_input_capture.os.geteuid", 986),
            ("pipewire_audio_input_capture.os.getegid", 986),
            ("pipewire_audio_input_capture.os.getgroups", []),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.allowed = snapshot()
        self.gate = GuardianVoiceGate(clock_ms=lambda: 1000)
        self.processes = []
        self.payload = b"\x01\x00" * 32
        def factory(command, **kwargs):
            self.command = command
            self.kwargs = kwargs
            process = FakeProcess(self.payload)
            self.processes.append(process)
            return process
        self.factory = factory

    def make_capture(self, provider=None, **kwargs):
        kwargs.setdefault("required_uid", 986)
        kwargs.setdefault("required_gid", 986)
        return PipeWireAudioInputCapture(
            provider or (lambda: self.allowed),
            self.gate,
            process_factory=self.factory,
            **kwargs,
        )

    @patch("pipewire_audio_input_capture.os.geteuid", return_value=986)
    @patch("pipewire_audio_input_capture.os.getegid", return_value=986)
    @patch("pipewire_audio_input_capture.os.getgroups", return_value=[])
    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_capture_requires_configured_desktop_session_identity(self, _which, _groups, _egid, _euid):
        capture = self.make_capture(required_uid=986, required_gid=986, forbidden_gids=(29,))
        capture.start()
        self.assertTrue(capture.active)
        capture.stop()

    @patch("pipewire_audio_input_capture.os.geteuid", return_value=1000)
    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_capture_rejects_wrong_desktop_uid_before_spawning_pw_cat(self, _which, _euid):
        capture = self.make_capture(required_uid=986, required_gid=986)
        with self.assertRaisesRegex(AudioInputAuthorizationError, "desktop-session UID"):
            capture.start()
        self.assertEqual(self.processes, [])

    @patch("pipewire_audio_input_capture.os.geteuid", return_value=986)
    @patch("pipewire_audio_input_capture.os.getegid", return_value=986)
    @patch("pipewire_audio_input_capture.os.getgroups", return_value=[29])
    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_capture_rejects_forbidden_supplementary_group(self, _which, _groups, _egid, _euid):
        capture = self.make_capture(required_uid=986, required_gid=986, forbidden_gids=(29,))
        with self.assertRaisesRegex(AudioInputAuthorizationError, "forbidden supplementary group"):
            capture.start()
        self.assertEqual(self.processes, [])

    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_starts_pipewire_raw_pcm_and_reads_guardian_authorized_samples(self, _which):
        capture = self.make_capture(max_chunk_bytes=64)
        capture.start()
        self.assertEqual(
            self.command,
            [
                "/usr/bin/pw-cat", "--record", "--raw",
                "--rate=16000", "--channels=1", "--format=s16", "-",
            ],
        )
        payload = capture.read_chunk(timeout_seconds=1)
        self.assertEqual(payload, b"\x01\x00" * 32)
        self.assertEqual(capture.total_bytes, 64)
        self.assertTrue(capture.stop())
        self.assertFalse(capture.active)

    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_capture_is_denied_when_guardian_revokes_microphone_consent(self, _which):
        snapshots = iter((snapshot(generation=1), snapshot(consent=False, microphone=False, generation=2)))
        capture = self.make_capture(lambda: next(snapshots), max_chunk_bytes=64)
        capture.start()
        with self.assertRaises(AudioInputAuthorizationError):
            capture.read_chunk(timeout_seconds=1)
        self.assertFalse(capture.active)
        self.assertEqual(self.processes[0].returncode, -15)

    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_total_capture_budget_is_enforced(self, _which):
        self.payload = b"\x01\x00" * 64
        capture = self.make_capture(max_chunk_bytes=32, max_total_bytes=64)
        capture.start()
        self.assertEqual(len(capture.read_chunk(timeout_seconds=1)), 32)
        self.assertEqual(len(capture.read_chunk(timeout_seconds=1)), 32)
        with self.assertRaises(AudioInputCaptureError):
            capture.read_chunk(timeout_seconds=1)
        self.assertFalse(capture.active)

    @patch("pipewire_audio_input_capture.shutil.which", return_value=None)
    def test_missing_pipewire_binary_fails_before_process_creation(self, _which):
        capture = self.make_capture()
        with self.assertRaisesRegex(AudioInputCaptureError, "unavailable"):
            capture.start()
        self.assertEqual(self.processes, [])

    def test_format_and_capture_limits_are_strict(self):
        with self.assertRaises(ValueError):
            PCMInputFormat(sample_rate_hz=96000)
        with self.assertRaises(ValueError):
            PCMInputFormat(channels=3)
        with self.assertRaises(ValueError):
            self.make_capture(max_chunk_bytes=3)
        with self.assertRaises(ValueError):
            self.make_capture(max_total_bytes=1)

    @patch("pipewire_audio_input_capture.shutil.which", return_value="/usr/bin/pw-cat")
    def test_capture_object_cannot_be_restarted_after_stop(self, _which):
        capture = self.make_capture()
        capture.start()
        capture.stop()
        with self.assertRaises(AudioInputCaptureError):
            capture.start()


if __name__ == "__main__":
    unittest.main()
