import os
import tempfile
import unittest
from pathlib import Path

from guardian_capture_process_verifier import (
    GuardianCaptureProcessError,
    GuardianCaptureProcessVerifier,
)


class GuardianCaptureProcessVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.proc = Path(self.temp.name)
        self.peer_pid = 4100
        self.capture_pid = 4200
        self.uid = 1000
        self.executable = "/usr/bin/pw-cat"
        self._write_process(self.capture_pid, parent=self.peer_pid, uid=self.uid)

    def tearDown(self):
        self.temp.cleanup()

    def _write_process(self, pid, *, parent, uid, session="session-a", start=98765,
                       executable="/usr/bin/pw-cat", argv=None):
        directory = self.proc / str(pid)
        directory.mkdir(exist_ok=True)
        fields = ["S", str(parent)] + ["0"] * 17 + [str(start), "0"]
        (directory / "stat").write_text(f"{pid} (pw-cat) " + " ".join(fields))
        (directory / "status").write_text(
            f"Name:\tpw-cat\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n"
        )
        (directory / "cgroup").write_text(
            f"0::/user.slice/user-{uid}.slice/session-{session}.scope\n"
        )
        (directory / "exe").symlink_to(executable)
        args = argv or [executable, "--record", "--raw", "-"]
        (directory / "cmdline").write_bytes(b"\0".join(x.encode() for x in args) + b"\0")

    def test_accepts_exact_pw_cat_child_in_guardian_session(self):
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        identity = verifier.verify(
            self.capture_pid,
            peer_pid=self.peer_pid,
            peer_uid=self.uid,
            session_id="session-a",
            expected_executable=self.executable,
        )
        self.assertEqual(identity.pid, self.capture_pid)
        self.assertEqual(identity.parent_pid, self.peer_pid)
        self.assertEqual(identity.uid, self.uid)
        self.assertTrue(verifier.revalidate(identity, peer_pid=self.peer_pid))

    def test_rejects_another_parent_even_with_same_uid(self):
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        with self.assertRaises(GuardianCaptureProcessError):
            verifier.verify(
                self.capture_pid, peer_pid=4999, peer_uid=self.uid,
                session_id="session-a", expected_executable=self.executable,
            )

    def test_rejects_process_outside_bound_session(self):
        self._write_process(self.capture_pid, parent=self.peer_pid, uid=self.uid, session="other")
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        with self.assertRaises(GuardianCaptureProcessError):
            verifier.verify(
                self.capture_pid, peer_pid=self.peer_pid, peer_uid=self.uid,
                session_id="session-a", expected_executable=self.executable,
            )

    def test_rejects_different_executable_or_command(self):
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        self._write_process(
            self.capture_pid, parent=self.peer_pid, uid=self.uid,
            argv=[self.executable, "--playback", "--raw", "-"],
        )
        with self.assertRaises(GuardianCaptureProcessError):
            verifier.verify(
                self.capture_pid, peer_pid=self.peer_pid, peer_uid=self.uid,
                session_id="session-a", expected_executable=self.executable,
            )

    def test_rejects_boolean_and_nonpositive_process_ids(self):
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        for pid in (True, 0, -1):
            with self.subTest(pid=pid), self.assertRaises(GuardianCaptureProcessError):
                verifier.verify(
                    pid, peer_pid=self.peer_pid, peer_uid=self.uid,
                    session_id="session-a", expected_executable=self.executable,
                )

    def test_revalidation_rejects_pid_reuse(self):
        verifier = GuardianCaptureProcessVerifier(proc_root=self.proc)
        identity = verifier.verify(
            self.capture_pid, peer_pid=self.peer_pid, peer_uid=self.uid,
            session_id="session-a", expected_executable=self.executable,
        )
        self._write_process(
            self.capture_pid, parent=self.peer_pid, uid=self.uid, start=98766
        )
        with self.assertRaises(GuardianCaptureProcessError):
            verifier.revalidate(identity, peer_pid=self.peer_pid)


if __name__ == "__main__":
    unittest.main()
