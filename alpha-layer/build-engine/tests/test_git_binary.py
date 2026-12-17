import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from alpha_repository_acquisition.git_binary import (
    GitBinaryError,
    verify_git_binary,
)


class VerifyGitBinaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "git"
        self.path.write_bytes(b"controlled-git-fixture")
        self.path.chmod(0o755)
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_accepts_explicit_trusted_executable(self):
        result = verify_git_binary(str(self.path), self.digest)
        self.assertEqual(result.path, self.path)
        self.assertEqual(result.sha256, self.digest)
        self.assertEqual(result.size, len(b"controlled-git-fixture"))

    def test_rejects_relative_path(self):
        with self.assertRaises(GitBinaryError):
            verify_git_binary("git", self.digest)

    def test_rejects_wrong_hash(self):
        with self.assertRaises(GitBinaryError):
            verify_git_binary(str(self.path), "0" * 64)

    def test_rejects_invalid_hash_format(self):
        for value in ("A" * 64, "0" * 63, "not-a-hash"):
            with self.subTest(value=value), self.assertRaises(GitBinaryError):
                verify_git_binary(str(self.path), value)

    def test_rejects_non_executable_file(self):
        self.path.chmod(0o644)
        with self.assertRaises(GitBinaryError):
            verify_git_binary(str(self.path), self.digest)

    def test_rejects_group_or_world_writable_file(self):
        self.path.chmod(0o777)
        with self.assertRaises(GitBinaryError):
            verify_git_binary(str(self.path), self.digest)

    def test_rejects_symlink(self):
        link = Path(self.temp.name) / "git-link"
        link.symlink_to(self.path)
        with self.assertRaises(GitBinaryError):
            verify_git_binary(str(link), self.digest)


if __name__ == "__main__":
    unittest.main()
