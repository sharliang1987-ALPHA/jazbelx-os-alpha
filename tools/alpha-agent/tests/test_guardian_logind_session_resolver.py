import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from guardian_logind_session_resolver import (
    GuardianLogindSession,
    GuardianSessionResolutionError,
    LogindPeerSessionResolver,
)


class ResolverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        proc = self.root / "4242"
        proc.mkdir()
        # /proc/PID/stat: field 22 (starttime) is index 19 after the comm field.
        (proc / "stat").write_text("4242 (alpha test) S " + " ".join(["0"] * 18 + ["98765", "0"]))
        (proc / "status").write_text("Name:\talpha\nUid:\t1000\t1000\t1000\t1000\n")
        (proc / "cgroup").write_text("0::/user.slice/user-1000.slice/session-7.scope\n")
        self.calls = []

        def run(argv, **kwargs):
            self.calls.append(argv)
            if argv[1] == "list-sessions":
                return SimpleNamespace(returncode=0, stdout="7 1000 shar seat0\n")
            if argv[1] == "show-session":
                return SimpleNamespace(
                    returncode=0,
                    stdout=(
                        "User=1000\nSeat=seat0\nType=wayland\nClass=user\n"
                        "State=active\nActive=yes\nRemote=no\nLeader=4000\n"
                    ),
                )
            raise AssertionError(argv)

        self.resolver = LogindPeerSessionResolver(
            loginctl="/usr/bin/loginctl", proc_root=self.root, run=run
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolves_active_local_session_from_kernel_pid_and_uid(self):
        result = self.resolver.resolve(4242, 1000)
        self.assertEqual(result, GuardianLogindSession(
            "7", 1000, "seat0", "wayland", "user", "active", 4000
        ))

    def test_rejects_uid_mismatch(self):
        with self.assertRaises(GuardianSessionResolutionError):
            self.resolver.resolve(4242, 1001)
        self.assertEqual(self.calls, [])

    def test_rejects_remote_or_inactive_session(self):
        original = self.resolver._run

        def run(argv, **kwargs):
            result = original(argv, **kwargs)
            if argv[1] == "show-session":
                result.stdout = result.stdout.replace("Remote=no", "Remote=yes")
            return result

        self.resolver._run = run
        with self.assertRaises(GuardianSessionResolutionError):
            self.resolver.resolve(4242, 1000)

    def test_rejects_process_outside_session_cgroup(self):
        (self.root / "4242" / "cgroup").write_text("0::/user.slice/user-1000.slice/app.slice\n")
        with self.assertRaises(GuardianSessionResolutionError):
            self.resolver.resolve(4242, 1000)

    def test_rejects_missing_process(self):
        with self.assertRaises(GuardianSessionResolutionError):
            self.resolver.resolve(9999, 1000)

    def test_rejects_invalid_pid_and_boolean_uid(self):
        for pid, uid in ((0, 1000), (4242, True)):
            with self.assertRaises(GuardianSessionResolutionError):
                self.resolver.resolve(pid, uid)

    def test_rejects_logind_command_failure(self):
        self.resolver._run = lambda *a, **k: SimpleNamespace(returncode=1, stdout="")
        with self.assertRaises(GuardianSessionResolutionError):
            self.resolver.resolve(4242, 1000)


if __name__ == "__main__":
    unittest.main()
