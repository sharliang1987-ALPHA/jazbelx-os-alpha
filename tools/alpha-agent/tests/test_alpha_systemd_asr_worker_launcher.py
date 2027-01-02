import io
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from alpha_systemd_asr_worker_launcher import (
    AlphaSystemdASRLauncherError, AlphaSystemdASRWorkerLauncher,
)


class FakeProcess:
    def __init__(self):
        self.stdout = io.StringIO("")
        self.code = None
        self.terminated = False
    def poll(self):
        return self.code
    def terminate(self):
        self.terminated = True
        self.code = -15
    def wait(self, timeout=None):
        return self.code
    def kill(self):
        self.code = -9


class AlphaSystemdASRLauncherTests(unittest.TestCase):
    def setUp(self):
        self.account = SimpleNamespace(pw_uid=1200, pw_gid=1201,
                                       pw_shell="/usr/sbin/nologin",
                                       pw_dir="/nonexistent")
        self.popen = Mock(return_value=FakeProcess())
        self.run = Mock()
        with patch("alpha_systemd_asr_worker_launcher.pwd.getpwnam", return_value=self.account), \
             patch("alpha_systemd_asr_worker_launcher.grp.getgrnam", side_effect=[
                 SimpleNamespace(gr_gid=1201), SimpleNamespace(gr_gid=1300)]):
            self.launcher = AlphaSystemdASRWorkerLauncher(
                worker_uid=1200, worker_gid=1201, transport_gid=1300,
                popen=self.popen, run=self.run)

        self.argv = [
            "/usr/bin/python3", "/usr/lib/alpha/alpha_voice_asr_worker.py",
            "--pcm-socket", "/run/alpha-pcm/1000/worker.sock",
            "--snapshot-socket", "/run/alpha-voice-worker/1000/guardian-snapshot.sock",
            "--broker-uid", "1000", "--desktop-uid", "1000",
            "--worker-uid", "1200", "--transport-gid", "1300",
            "--session-id", "session-1", "--generation", "4",
            "--model-dir", "/var/lib/alpha/asr/es-mx",
            "--profile", "/etc/alpha/alpha-asr-profile.json",
        ]

    def test_launches_only_fixed_worker_under_restricted_systemd_identity(self):
        callback = Mock()
        handle = self.launcher(self.argv, callback)
        command = self.popen.call_args.args[0]
        self.assertIn("--system", command)
        self.assertIn("--pipe", command)
        self.assertIn("--property=User=alpha-voice", command)
        self.assertIn("--property=Group=alpha-voice", command)
        self.assertIn("--property=SupplementaryGroups=alpha-voice-transport", command)
        self.assertIn("--property=NoNewPrivileges=yes", command)
        self.assertIn("--property=PrivateDevices=yes", command)
        self.assertIn("--property=RestrictAddressFamilies=AF_UNIX", command)
        self.assertIn("--property=PrivateNetwork=yes", command)
        self.assertIn("--property=RestrictNamespaces=yes", command)
        self.assertIn("--property=SystemCallFilter=@system-service", command)
        self.assertIn("--property=MemoryMax=4G", command)
        self.assertIn("--property=CPUQuota=400%", command)
        self.assertIn("--property=TasksMax=64", command)
        self.assertIn("--property=PrivateNetwork=yes", command)
        self.assertIn("--property=RestrictNamespaces=yes", command)
        self.assertIn("--property=SystemCallFilter=@system-service", command)
        self.assertIn("--property=MemoryMax=4G", command)
        self.assertIn("--property=CPUQuota=400%", command)
        self.assertIn("--property=TasksMax=64", command)
        self.assertEqual(command[-len(self.argv):], self.argv)
        self.assertIsNotNone(handle)

    def test_rejects_other_executable_and_mismatched_worker_identity(self):
        with self.assertRaises(AlphaSystemdASRLauncherError):
            self.launcher(["/bin/sh", "-c", "id"], Mock())
        bad = list(self.argv)
        bad[bad.index("--worker-uid") + 1] = "1000"
        with self.assertRaises(AlphaSystemdASRLauncherError):
            self.launcher(bad, Mock())
        self.popen.assert_not_called()

    def test_rejects_duplicate_or_incomplete_arguments(self):
        duplicate = list(self.argv)
        duplicate[4] = "--pcm-socket"
        with self.assertRaises(AlphaSystemdASRLauncherError):
            self.launcher(duplicate, Mock())
        with self.assertRaises(AlphaSystemdASRLauncherError):
            self.launcher(self.argv[:-2], Mock())
        self.popen.assert_not_called()


    def test_handle_termination_stops_exact_transient_unit(self):
        handle = self.launcher(self.argv, Mock())
        handle.terminate()
        self.run.assert_called_once()
        command = self.run.call_args.args[0]
        self.assertEqual(command[:2], ["/usr/bin/systemctl", "stop"])
        self.assertEqual(command[2], self.popen.call_args.args[0][
            next(i for i, item in enumerate(self.popen.call_args.args[0])
                 if item.startswith("--unit="))
        ].split("=", 1)[1])
        self.assertTrue(self.popen.return_value.terminated)


    def test_handle_termination_stops_exact_transient_unit(self):
        handle = self.launcher(self.argv, Mock())
        handle.terminate()
        self.run.assert_called_once()
        command = self.run.call_args.args[0]
        self.assertEqual(command[:2], ["/usr/bin/systemctl", "stop"])
        unit_arg = next(item for item in self.popen.call_args.args[0]
                        if item.startswith("--unit="))
        self.assertEqual(command[2], unit_arg.split("=", 1)[1])
        self.assertTrue(self.popen.return_value.terminated)

    def test_rejects_nonpositive_or_nondecimal_identity_and_generation_values(self):
        for flag, value in (("--broker-uid", "0"),
                            ("--desktop-uid", "-1"),
                            ("--transport-gid", "abc"),
                            ("--generation", "0")):
            with self.subTest(flag=flag, value=value):
                bad = list(self.argv)
                bad[bad.index(flag) + 1] = value
                with self.assertRaises(AlphaSystemdASRLauncherError):
                    self.launcher(bad, Mock())
        self.popen.assert_not_called()

    def test_rejects_oversized_or_nul_guardian_session_id(self):
        for session_id in ("x" * 129, "session\\x00invalid"):
            with self.subTest(session_id=session_id):
                bad = list(self.argv)
                bad[bad.index("--session-id") + 1] = session_id
                with self.assertRaises(AlphaSystemdASRLauncherError):
                    self.launcher(bad, Mock())
        self.popen.assert_not_called()

    def test_systemd_request_failure_is_reported_without_fallback(self):
        self.popen.side_effect = OSError("polkit denied")
        with self.assertRaisesRegex(AlphaSystemdASRLauncherError, "isolated systemd ASR"):
            self.launcher(self.argv, Mock())
        self.assertEqual(self.popen.call_count, 1)


if __name__ == "__main__":
    unittest.main()
