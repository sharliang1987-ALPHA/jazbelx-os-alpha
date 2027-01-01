import grp
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from guardian_snapshot_socket_directory import (
    GuardianSnapshotDirectoryError,
    provision_snapshot_socket_directory,
)


class GuardianSnapshotSocketDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name) / "alpha-voice"
        self.base.mkdir(mode=0o700)
        os.chmod(self.base, 0o1777)
        self.gid = os.getegid()
        self.group_patch = patch(
            "guardian_snapshot_socket_directory.grp.getgrnam",
            return_value=SimpleNamespace(gr_gid=self.gid),
        )
        self.group_patch.start()
        self.addCleanup(self.group_patch.stop)

    def tearDown(self):
        self.temp.cleanup()

    def provision(self):
        return provision_snapshot_socket_directory(
            self.base,
            group_name="alpha-guardian",
            base_owner_uid=os.getuid(),
            base_group_gid=os.getgid(),
        )

    def test_creates_private_uid_directory_with_guardian_group(self):
        path = self.provision()
        info = path.lstat()
        self.assertEqual(path.name, str(os.getuid()))
        self.assertEqual(info.st_uid, os.getuid())
        self.assertEqual(info.st_gid, self.gid)
        self.assertEqual(stat.S_IMODE(info.st_mode), 0o710)

    def test_existing_correct_directory_is_idempotent(self):
        path = self.provision()
        self.assertEqual(self.provision(), path)

    def test_existing_directory_with_wrong_mode_is_rejected(self):
        path = self.provision()
        os.chmod(path, 0o700)
        with self.assertRaises(GuardianSnapshotDirectoryError):
            self.provision()

    def test_existing_symlink_is_rejected(self):
        target = Path(self.temp.name) / "target"
        target.mkdir()
        (self.base / str(os.getuid())).symlink_to(target, target_is_directory=True)
        with self.assertRaises(GuardianSnapshotDirectoryError):
            self.provision()

    def test_shared_root_must_be_sticky_and_root_contract_owned(self):
        os.chmod(self.base, 0o0777)
        with self.assertRaises(GuardianSnapshotDirectoryError):
            self.provision()

    def test_does_not_allow_provisioning_for_another_uid(self):
        with self.assertRaises(GuardianSnapshotDirectoryError):
            provision_snapshot_socket_directory(
                self.base, uid=os.getuid() + 1, group_name="alpha-guardian",
                base_owner_uid=os.getuid(), base_group_gid=os.getgid(),
            )


if __name__ == "__main__":
    unittest.main()
