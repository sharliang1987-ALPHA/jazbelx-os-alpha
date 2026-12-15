import base64
import hashlib
import sys
import unittest
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha"
sys.path.insert(0, str(AGENT_ROOT))
from github_repository import (normalize_github_repository_url, validate_repository_file_path,
                               decode_verified_blob, RepositoryImportError)


class GitHubRepositoryIntakeTests(unittest.TestCase):
    def test_normalizes_https_repository_url(self):
        self.assertEqual(normalize_github_repository_url("https://github.com/Owner/Repo.git"), "Owner/Repo")

    def test_rejects_non_github_host(self):
        with self.assertRaises(ValueError):
            normalize_github_repository_url("https://evil.example/owner/repo")

    def test_rejects_credentials_and_query(self):
        for url in ("https://user:pass@github.com/owner/repo", "https://github.com/owner/repo?token=x"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_github_repository_url(url)

    def test_rejects_extra_path_segments(self):
        with self.assertRaises(ValueError):
            normalize_github_repository_url("https://github.com/owner/repo/tree/main")

    def test_rejects_path_traversal(self):
        for path in ("../secret", "a/../../secret", "/etc/passwd", "a\\\\b"):
            with self.subTest(path=path), self.assertRaises(RepositoryImportError):
                validate_repository_file_path(path)

    def test_verifies_git_blob_digest(self):
        content = b"Alpha repository snapshot"
        sha = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\\x00" + content).hexdigest()
        payload = {"sha": sha, "encoding": "base64", "content": base64.b64encode(content).decode()}
        self.assertEqual(decode_verified_blob(payload, sha, len(content)), content)

    def test_rejects_blob_digest_mismatch(self):
        content = b"tampered"
        payload = {"sha": "0" * 40, "encoding": "base64", "content": base64.b64encode(content).decode()}
        with self.assertRaises(RepositoryImportError):
            decode_verified_blob(payload, "0" * 40, len(content))


if __name__ == "__main__":
    unittest.main(verbosity=2)
