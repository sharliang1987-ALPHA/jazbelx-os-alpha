import sys
import unittest
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha"
sys.path.insert(0, str(AGENT_ROOT))
from github_repository import normalize_github_repository_url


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
