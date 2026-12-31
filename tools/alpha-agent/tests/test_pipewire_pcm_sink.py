import io
import subprocess
import unittest
from unittest.mock import patch

from audio_output_pump import PCMOutputFormat
from pipewire_pcm_sink import PipeWirePCMSink, PipeWireSinkError


class FakeProcess:
    def __init__(self, returncode=0):
        self.stdin = io.BytesIO()
        self.returncode = None
        self.final_returncode = returncode
        self.terminated = False
        self.killed = False
        self.wait_calls = 0
    def poll(self):
        return self.returncode
    def wait(self, timeout=None):
        self.wait_calls += 1
        if self.returncode is None:
            self.returncode = self.final_returncode
        return self.returncode
    def terminate(self):
        self.terminated = True
        self.returncode = -15
    def kill(self):
        self.killed = True
        self.returncode = -9


class PipeWirePCMSinkTests(unittest.TestCase):
    def setUp(self):
        self.process = FakeProcess()
        self.commands = []
        def factory(command, **kwargs):
            self.commands.append((command, kwargs))
            return self.process
        self.sink = PipeWirePCMSink(
            PCMOutputFormat(24000, 1), process_factory=factory)

    @patch("pipewire_pcm_sink.shutil.which", return_value="/usr/bin/pw-cat")
    def test_starts_pw_cat_with_fixed_raw_pcm_arguments(self, _which):
        self.sink.write(b"\x00\x00" * 4)
        command, kwargs = self.commands[0]
        self.assertEqual(command, [
            "/usr/bin/pw-cat", "--playback", "--raw", "--format", "s16",
            "--rate", "24000", "--channels", "1", "-",
        ])
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(self.process.stdin.getvalue(), b"\x00\x00" * 4)

    @patch("pipewire_pcm_sink.shutil.which", return_value="/usr/bin/pw-cat")
    def test_drain_closes_input_and_waits_for_process(self, _which):
        self.sink.write(b"\x00\x00")
        self.sink.drain()
        self.assertEqual(self.process.returncode, 0)
        self.assertTrue(self.process.stdin.closed)

    @patch("pipewire_pcm_sink.shutil.which", return_value="/usr/bin/pw-cat")
    def test_abort_terminates_running_process(self, _which):
        self.sink.write(b"\x00\x00")
        self.sink.abort()
        self.assertTrue(self.process.terminated)
        with self.assertRaises(PipeWireSinkError):
            self.sink.write(b"\x00\x00")

    @patch("pipewire_pcm_sink.shutil.which", return_value=None)
    def test_missing_pw_cat_fails_closed(self, _which):
        with self.assertRaisesRegex(PipeWireSinkError, "not installed"):
            self.sink.write(b"\x00\x00")
        self.assertEqual(self.commands, [])

    @patch("pipewire_pcm_sink.shutil.which", return_value="/usr/bin/pw-cat")
    def test_nonzero_exit_is_reported(self, _which):
        self.process.final_returncode = 7
        self.sink.write(b"\x00\x00")
        with self.assertRaisesRegex(PipeWireSinkError, "status 7"):
            self.sink.drain()

    @patch("pipewire_pcm_sink.shutil.which", return_value="/usr/bin/pw-cat")
    def test_drain_timeout_terminates_process(self, _which):
        class TimeoutProcess(FakeProcess):
            def wait(self, timeout=None):
                if self.returncode is None:
                    raise subprocess.TimeoutExpired("pw-cat", timeout)
                return self.returncode
        process = TimeoutProcess()
        sink = PipeWirePCMSink(process_factory=lambda *a, **k: process,
                               drain_timeout_seconds=0.2)
        sink.write(b"\x00\x00")
        with self.assertRaisesRegex(PipeWireSinkError, "timed out"):
            sink.drain()
        self.assertTrue(process.terminated)

    def test_rejects_invalid_executable_and_timeouts(self):
        with self.assertRaises(ValueError):
            PipeWirePCMSink(executable="pw-cat")
        with self.assertRaises(ValueError):
            PipeWirePCMSink(drain_timeout_seconds=0)


if __name__ == "__main__":
    unittest.main()
