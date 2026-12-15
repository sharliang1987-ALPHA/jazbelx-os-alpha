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

    def test_rejects_path_traversal_and_reserved_paths(self):
        for path in ("../secret", "a/../../secret", "/etc/passwd", "a\\b", "a\x00b", ".git/config", ".alpha-repository-manifest.json"):
            with self.subTest(path=path), self.assertRaises(RepositoryImportError):
                validate_repository_file_path(path)

    def test_verifies_git_blob_digest(self):
        content = b"Alpha repository snapshot"
        sha = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\x00" + content).hexdigest()
        self.assertEqual(decode_verified_blob(content, sha, len(content)), content)

    def test_github_import_is_exposed_as_confirmed_capability(self):
        from capabilities import capability_catalog
        item = next(x for x in capability_catalog()["available"] if x["id"] == "github_repository_import")
        self.assertTrue(item["requires_approval"])
        self.assertTrue(item["requires_user_confirmation"])
        self.assertIn("no code execution", item["limits"])

    def test_static_repository_analysis_is_exposed_as_confirmed_capability(self):
        from capabilities import capability_catalog
        item = next(x for x in capability_catalog()["available"]
                    if x["id"] == "github_repository_static_analysis")
        self.assertTrue(item["requires_approval"])
        self.assertTrue(item["requires_user_confirmation"])
        self.assertIn("no code execution", item["limits"])

    def test_rejects_blob_digest_mismatch(self):
        with self.assertRaises(RepositoryImportError):
            decode_verified_blob(b"tampered", "0" * 40, len(b"tampered"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
