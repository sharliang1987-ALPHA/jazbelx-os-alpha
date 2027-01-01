import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from guardian_pcm_socket_directory import (
    GuardianPCMSocketDirectoryError,
    provision_pcm_socket_directory,
)


class GuardianPCMSocketDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / "pcm"
        self.base.mkdir()
        os.chmod(self.base, 0o1777)
        self.gid = os.getgid()
        self.group_patch = patch(
            "guardian_snapshot_socket_directory.grp.getgrnam",
            return_value=SimpleNamespace(gr_gid=self.gid),
        )
        self.group_patch.start()
        self.addCleanup(self.group_patch.stop)

    def test_creates_uid_scoped_transport_directory(self):
        entry = grp.struct_group(("alpha-voice-transport", "x", self.gid, []))
        child = provision_pcm_socket_directory(
            self.base, base_owner_uid=os.getuid(), base_group_gid=os.getgid()
        )
        info = child.lstat()
        self.assertEqual(child, self.base / str(os.getuid()))
        self.assertTrue(stat.S_ISDIR(info.st_mode))
        self.assertEqual(info.st_uid, os.getuid())
        self.assertEqual(info.st_gid, self.gid)
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o710)

    def test_rejects_non_sticky_or_untrusted_runtime_root(self):
        os.chmod(self.base, 0o777)
        with self.assertRaises(GuardianPCMSocketDirectoryError):
            provision_pcm_socket_directory(
                self.base, base_owner_uid=os.getuid(), base_group_gid=os.getgid()
            )

    def test_rejects_missing_transport_group(self):
        with patch("guardian_snapshot_socket_directory.grp.getgrnam", side_effect=KeyError):
            with self.assertRaises(GuardianPCMSocketDirectoryError):
                provision_pcm_socket_directory(
                    self.base, base_owner_uid=os.getuid(), base_group_gid=os.getgid()
                )

    def test_rejects_symlinked_uid_directory(self):
        target = Path(self.temp.name) / "target"
        target.mkdir()
        (self.base / str(os.getuid())).symlink_to(target, target_is_directory=True)
        with self.assertRaises(GuardianPCMSocketDirectoryError):
            provision_pcm_socket_directory(
                self.base, base_owner_uid=os.getuid(), base_group_gid=os.getgid()
            )


if __name__ == "__main__":
    unittest.main()
