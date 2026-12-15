import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(AGENT_ROOT))
from alpha.repository_analyzer import RepositoryAnalyzer, RepositoryAnalysisError


def git_blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode("ascii") + b"\x00" + data).hexdigest()


class RepositoryAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name)
        self.repository = "owner/project"
        self.commit = "a" * 40
        self.snapshot = self.workspace / "repositories" / "owner" / "project" / self.commit
        self.snapshot.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write_snapshot(self, files):
        manifest = []
        for path, data in files.items():
            target = self.snapshot / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            manifest.append({"path": path, "sha": git_blob(data), "size": len(data)})
        (self.snapshot / ".alpha-repository-manifest.json").write_text(
            json.dumps({"repository": self.repository, "commit_sha": self.commit, "files": manifest}),
            encoding="utf-8",
        )

    def test_extracts_languages_dependencies_components_and_tests(self):
        self.write_snapshot({
            "README.md": b"# Example project",
            "package.json": b'{"dependencies":{"react":"^18","next":"^14"}}',
            "src/index.tsx": b"export default 1",
            "tests/app.test.ts": b"test('works')",
            ".github/workflows/ci.yml": b"name: CI",
        })
        result = RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)
        self.assertTrue(result["integrity_verified"])
        self.assertFalse(result["code_executed"])
        self.assertIn("TypeScript", result["languages"])
        self.assertIn("React", result["framework_hints"])
        self.assertIn("Next.js", result["framework_hints"])
        self.assertIn("src", result["components"])
        self.assertEqual(len(result["test_files"]), 1)
        self.assertEqual(len(result["ci_files"]), 1)

    def test_detects_scoped_npm_framework_dependencies(self):
        self.write_snapshot({
            "package.json": b'{"dependencies":{"@angular/core":"^17","react":"^18"}}',
        })
        result = RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)
        self.assertIn("Angular", result["framework_hints"])
        self.assertIn("React", result["framework_hints"])

    def test_detects_python_project_metadata(self):
        self.write_snapshot({
            "pyproject.toml": b'[project]\nname="demo"\ndependencies=["fastapi>=0.1"]\n',
            "app/main.py": b"raise RuntimeError('must never execute')",
        })
        result = RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)
        self.assertIn("FastAPI", result["framework_hints"])
        self.assertIn("app/main.py", result["entry_points"])
        self.assertFalse(result["code_executed"])

    def test_fails_closed_on_modified_snapshot_file(self):
        self.write_snapshot({"src/main.py": b"original"})
        (self.snapshot / "src/main.py").write_bytes(b"tampered")
        with self.assertRaises(RepositoryAnalysisError):
            RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)

    def test_rejects_manifest_path_traversal(self):
        (self.snapshot / ".alpha-repository-manifest.json").write_text(json.dumps({
            "repository": self.repository, "commit_sha": self.commit,
            "files": [{"path": "../../escape", "sha": "0" * 40, "size": 0}],
        }))
        with self.assertRaises(RepositoryAnalysisError):
            RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)

    def test_rejects_manifest_identity_mismatch(self):
        (self.snapshot / ".alpha-repository-manifest.json").write_text(json.dumps({
            "repository": "other/repo", "commit_sha": self.commit, "files": [{"path": "a", "sha": "0" * 40, "size": 0}],
        }))
        with self.assertRaises(RepositoryAnalysisError):
            RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)

    def test_rejects_fifo_manifest_without_blocking(self):
        manifest = self.snapshot / ".alpha-repository-manifest.json"
        os.mkfifo(manifest)
        with self.assertRaises(RepositoryAnalysisError):
            RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)

    def test_never_follows_symlinked_snapshot_file(self):
        (self.snapshot / ".alpha-repository-manifest.json").write_text(json.dumps({
            "repository": self.repository, "commit_sha": self.commit,
            "files": [{"path": "link", "sha": git_blob(b"x"), "size": 1}],
        }))
        outside = self.workspace / "outside"
        outside.write_bytes(b"x")
        (self.snapshot / "link").symlink_to(outside)
        with self.assertRaises(RepositoryAnalysisError):
            RepositoryAnalyzer(self.workspace).analyze(self.repository, self.commit)


if __name__ == "__main__":
    unittest.main(verbosity=2)
