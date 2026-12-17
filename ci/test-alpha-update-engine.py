#!/usr/bin/env python3
"""Offline security tests for the ALPHA signed update staging engine."""
import hashlib
import importlib.util
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_update_engine.py"
SPEC = importlib.util.spec_from_file_location("alpha_update_engine", MODULE)
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


class UpdateEngineTests(unittest.TestCase):
    def setUp(self):
        self.repo = {
            "id": "alpha-agent",
            "repository": "sharliang1987-ALPHA/alpha-agent-lab",
            "component": "agent",
            "release_channel": "stable",
            "automatic_install": True,
        }
        self.release = {"tag_name": "v1.2.3", "draft": False, "prerelease": False}
        self.config = {"channel": "stable"}

    def test_github_asset_redirect_strips_bearer_token(self):
        request = engine.urllib.request.Request(
            "https://api.github.com/repos/example/release",
            headers={"Authorization": "Bearer secret", "Accept": "application/octet-stream"},
        )
        redirected = engine._GitHubRedirectHandler().redirect_request(
            request, None, 302, "Found", {},
            "https://release-assets.githubusercontent.com/asset",
        )
        self.assertIsNone(redirected.get_header("Authorization"))
        self.assertEqual(redirected.get_header("Accept"), "application/octet-stream")

    def test_github_asset_redirect_rejects_http_and_untrusted_hosts(self):
        request = engine.urllib.request.Request("https://api.github.com/repos/example/release")
        handler = engine._GitHubRedirectHandler()
        for target in (
            "http://release-assets.githubusercontent.com/asset",
            "https://attacker.example/asset",
            "https://user:pass@release-assets.githubusercontent.com/asset",
        ):
            with self.assertRaises(engine.UpdateError):
                handler.redirect_request(request, None, 302, "Found", {}, target)

    def test_read_token_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target-token"
            target.write_text("placeholder-token\\n", encoding="utf-8")
            link = root / "github-read-token"
            link.symlink_to(target)
            with self.assertRaises(engine.UpdateError):
                engine.read_token(link)

    def manifest(self, path="bin/alpha-agent", content=b"#!/bin/sh\n"):
        return {
            "schema_version": 1,
            "repository": self.repo["repository"],
            "component": "agent",
            "tag": "v1.2.3",
            "source_commit": "a" * 40,
            "compatibility": {"min_os_version": "0.2.0"},
            "install_strategy": "versioned_component",
            "scripts": [],
            "migrations": [],
            "services": ["alpha-agent"],
            "archive": {
                "name": "alpha-update-bundle.tar.gz",
                "size": 1,
                "sha256": "b" * 64,
            },
            "files": [{
                "path": path,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "mode": 493 if path.startswith("bin/") else 420,
            }],
        }

    def test_manifest_accepts_expected_component_release(self):
        raw = json.dumps(self.manifest()).encode()
        result = engine.validate_manifest(raw, self.repo, self.release, self.config)
        self.assertEqual(result["component"], "agent")

    def test_manifest_rejects_wrong_repository(self):
        item = self.manifest()
        item["repository"] = "attacker/other"
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)

    def test_manifest_rejects_path_traversal(self):
        item = self.manifest(path="../etc/cron.d/pwn")
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)

    def test_manifest_rejects_symlink_script_and_migration_payloads(self):
        item = self.manifest()
        item["scripts"] = ["install.sh"]
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)
        item = self.manifest()
        item["migrations"] = ["001.sql"]
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)

    def test_manifest_rejects_duplicate_paths(self):
        item = self.manifest()
        item["files"].append(dict(item["files"][0]))
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)

    def test_archive_extracts_only_manifested_regular_files(self):
        content = b"alpha component\n"
        item = self.manifest(path="lib/alpha/module.py", content=content)
        item["archive"]["size"] = 1
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "bundle.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                info = tarfile.TarInfo("lib/alpha/module.py")
                info.size = len(content)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(content))
            destination = root / "staged"
            engine.safe_extract(archive_path, item, destination)
            self.assertEqual((destination / "lib/alpha/module.py").read_bytes(), content)

    def test_archive_rejects_unlisted_file(self):
        content = b"not declared"
        item = self.manifest(path="bin/alpha-agent", content=b"expected")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "bundle.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                info = tarfile.TarInfo("bin/evil")
                info.size = len(content)
                info.mode = 0o755
                archive.addfile(info, io.BytesIO(content))
            with self.assertRaises(engine.UpdateError):
                engine.safe_extract(archive_path, item, root / "staged")

    def test_archive_rejects_symlink(self):
        item = self.manifest()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "bundle.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                info = tarfile.TarInfo("bin/alpha-agent")
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/passwd"
                archive.addfile(info)
            with self.assertRaises(engine.UpdateError):
                engine.safe_extract(archive_path, item, root / "staged")

    def test_invalid_release_tag_rejected(self):
        self.release["tag_name"] = "../latest"
        item = self.manifest()
        item["tag"] = "../latest"
        with self.assertRaises(engine.UpdateError):
            engine.validate_manifest(json.dumps(item).encode(), self.repo, self.release, self.config)

    def test_archive_rejects_mode_mismatch(self):
        content = b"expected"
        item = self.manifest(path="bin/alpha-agent", content=content)
        item["files"][0]["mode"] = 420
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "bundle.tar.gz"
            with tarfile.open(archive_path, "w:gz") as archive:
                info = tarfile.TarInfo("bin/alpha-agent")
                info.size = len(content)
                info.mode = 0o755
                archive.addfile(info, io.BytesIO(content))
            with self.assertRaises(engine.UpdateError):
                engine.safe_extract(archive_path, item, root / "staged")


if __name__ == "__main__":
    unittest.main(verbosity=2)
