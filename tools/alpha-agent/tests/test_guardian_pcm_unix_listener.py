import os
import socket
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from guardian_pcm_unix_listener import GuardianPCMListenerError, GuardianPCMUnixListener


class GuardianPCMUnixListenerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name) / "session"
        self.parent.mkdir()
        os.chown(self.parent, os.getuid(), os.getgid())
        os.chmod(self.parent, 0o710)
        self.path = self.parent / "pcm.sock"
        self.listener = GuardianPCMUnixListener(
            self.path, allowed_gid=os.getgid()
        )

    def tearDown(self):
        self.listener.close()

    def test_binds_socket_with_exact_owner_group_and_mode(self):
        self.listener.bind()
        info = self.path.lstat()
        self.assertTrue(stat.S_ISSOCK(info.st_mode))
        self.assertEqual(info.st_uid, os.getuid())
        self.assertEqual(info.st_gid, os.getgid())
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o660)

    def test_accepts_desktop_session_client(self):
        self.listener.bind()
        received = []
        def connect():
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect(str(self.path))
            received.append(client)
        thread = threading.Thread(target=connect)
        thread.start()
        accepted = self.listener.accept(timeout_seconds=1)
        thread.join()
        self.assertIsNotNone(accepted)
        accepted.close()
        received[0].close()

    def test_rejects_parent_with_unsafe_permissions(self):
        os.chmod(self.parent, 0o777)
        with self.assertRaisesRegex(GuardianPCMListenerError, "parent"):
            self.listener.bind()

    def test_refuses_to_replace_existing_path(self):
        self.path.touch()
        with self.assertRaisesRegex(GuardianPCMListenerError, "existing"):
            self.listener.bind()

    def test_close_unlinks_only_owned_socket(self):
        self.listener.bind()
        self.listener.close()
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
