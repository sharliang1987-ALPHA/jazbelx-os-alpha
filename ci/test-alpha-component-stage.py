#!/usr/bin/env python3
"""Tests for safe, non-activating ALPHA component package staging."""
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_stage as stage


class ComponentStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.staging = self.base / "staging"
        self.staging.mkdir(mode=0o700)
        self.package = self.base / "component.zip"
        self.entries = {
            "META/manifest.json": b'{"schema_version":1}',
            "payload/component.bin": b"native-artifact-fixture",
            "evidence/artifact.json": b'{"evidence":"artifact"}',
            "evidence/build_record.json": b'{"evidence":"build"}',
            "source/Cargo.toml": b"[package]\nname='fixture'\n",
            "source/src/lib.rs": b"pub fn fixture() {}\n",
        }
        with zipfile.ZipFile(self.package, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, data in self.entries.items():
                archive.writestr(name, data)
        self.manifest = {
            "component_id": "org.jazbelx.fixture",
            "version": "1.2.3",
            "source_sha256": "a" * 64,
            "artifact_sha256": hashlib.sha256(self.entries["payload/component.bin"]).hexdigest(),
            "artifact_size": len(self.entries["payload/component.bin"]),
        }
        self.plan = {
            "schema_version": 1,
            "status": "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW",
            "component_id": self.manifest["component_id"],
            "version": self.manifest["version"],
            "package_sha256": "b" * 64,
            "source_sha256": self.manifest["source_sha256"],
            "artifact_sha256": self.manifest["artifact_sha256"],
            "permissions_granted": False,
            "activation_performed": False,
            "install_permitted": False,
        }
        canonical = json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.plan["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
        self.inspection = {
            "package_sha256": self.plan["package_sha256"],
            "package_entries": len(self.entries),
            "manifest": self.manifest,
        }

    def tearDown(self):
        self.temp.cleanup()

    def run_stage(self):
        with patch.object(stage, "inspect_package", return_value=self.inspection):
            return stage.stage_verified_package(
                package_path=self.package, plan=self.plan, staging_root=self.staging)

    def test_stages_and_rehashes_every_entry_without_activation(self):
        result = self.run_stage()
        staged = Path(result["staging_path"])
        self.assertTrue(staged.is_dir())
        self.assertEqual(result["status"], "STAGED_NOT_INSTALLED")
        self.assertEqual(result["entry_count"], len(self.entries))
        self.assertTrue(result["filesystem_modified"])
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["activation_performed"])
        self.assertFalse(result["install_permitted"])
        for name, data in self.entries.items():
            target = staged.joinpath(*name.split("/"))
            self.assertEqual(target.read_bytes(), data)
            self.assertEqual(target.stat().st_mode & 0o777, 0o444)

    def test_rejects_package_digest_mismatch_before_creating_stage(self):
        self.plan["package_sha256"] = "d" * 64
        with patch.object(stage, "inspect_package", return_value=self.inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=self.package, plan=self.plan, staging_root=self.staging)
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_rejects_symlink_staging_root(self):
        alias = self.base / "alias"
        alias.symlink_to(self.staging, target_is_directory=True)
        with patch.object(stage, "inspect_package", return_value=self.inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=self.package, plan=self.plan, staging_root=alias)

    def test_rejects_path_traversal_and_removes_partial_stage(self):
        malicious = self.base / "malicious.zip"
        with zipfile.ZipFile(malicious, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, data in self.entries.items():
                archive.writestr(name, data)
            archive.writestr("../escape.txt", b"escape")
        inspection = dict(self.inspection)
        inspection["package_entries"] = len(self.entries) + 1
        with patch.object(stage, "inspect_package", return_value=inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=malicious, plan=self.plan, staging_root=self.staging)
        self.assertEqual(list(self.staging.iterdir()), [])
        self.assertFalse((self.base / "escape.txt").exists())

    def test_rejects_symlink_zip_entry(self):
        malicious = self.base / "symlink.zip"
        with zipfile.ZipFile(malicious, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, data in self.entries.items():
                archive.writestr(name, data)
            link = zipfile.ZipInfo("source/linked-file")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, "target")
        inspection = dict(self.inspection)
        inspection["package_entries"] = len(self.entries) + 1
        with patch.object(stage, "inspect_package", return_value=inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=malicious, plan=self.plan, staging_root=self.staging)
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_rejects_fifo_zip_entry(self):
        malicious = self.base / "fifo.zip"
        with zipfile.ZipFile(malicious, "w", compression=zipfile.ZIP_STORED) as archive:
            for name, data in self.entries.items():
                archive.writestr(name, data)
            special = zipfile.ZipInfo("source/fifo")
            special.create_system = 3
            special.external_attr = (stat.S_IFIFO | 0o600) << 16
            archive.writestr(special, b"")
        inspection = dict(self.inspection)
        inspection["package_entries"] = len(self.entries) + 1
        with patch.object(stage, "inspect_package", return_value=inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=malicious, plan=self.plan, staging_root=self.staging)
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_rejects_activation_claim_in_plan(self):
        self.plan["permissions_granted"] = True
        with patch.object(stage, "inspect_package", return_value=self.inspection):
            with self.assertRaises(stage.StageError):
                stage.stage_verified_package(
                    package_path=self.package, plan=self.plan, staging_root=self.staging)


if __name__ == "__main__":
    unittest.main()
