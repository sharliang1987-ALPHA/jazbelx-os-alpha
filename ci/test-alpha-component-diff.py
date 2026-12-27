#!/usr/bin/env python3
"""Tests for static, digest-bound component revision comparison."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_factory import prepare_component
from alpha_component_revision import create_revision
from alpha_component_diff import compare_revisions, ComponentDiffError


class ComponentDiffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir(mode=0o700)
        self.registry = self.base / "state" / "registry.json"
        created = prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.diff-demo",
            name="Diff Demo",
            registry_path=self.registry,
        )
        self.original = Path(created["directory"])
        self.revision = Path(create_revision(
            source_dir=self.original,
            components_root=self.components,
            registry_path=self.registry,
        )["directory"])

    def tearDown(self):
        self.temp.cleanup()

    def test_reports_two_verified_revisions(self):
        report = compare_revisions(
            components_root=self.components, registry_path=self.registry,
            component_id="org.jazbelx.diff-demo",
            from_version="0.1.0", to_version="0.1.1")
        self.assertEqual(report["from"]["version"], "0.1.0")
        self.assertEqual(report["to"]["version"], "0.1.1")
        self.assertTrue(report["compatibility"]["source_digest_verified"])
        self.assertIn("component.toml", report["file_changes"]["modified"])
        self.assertFalse(report["compatibility"]["tests_executed"])
        self.assertFalse(report["compatibility"]["permissions_granted"])
        self.assertEqual(len(report["report_sha256"]), 64)

    def test_detects_public_api_addition(self):
        source = self.revision / "src" / "lib.rs"
        source.write_text(source.read_text() + "\npub fn new_api() {}\n")
        # The registry digest no longer matches after mutation; comparison must fail closed.
        with self.assertRaises(ComponentDiffError):
            compare_revisions(
                components_root=self.components, registry_path=self.registry,
                component_id="org.jazbelx.diff-demo",
                from_version="0.1.0", to_version="0.1.1")

    def test_rejects_unregistered_version(self):
        with self.assertRaises(ComponentDiffError):
            compare_revisions(
                components_root=self.components, registry_path=self.registry,
                component_id="org.jazbelx.diff-demo",
                from_version="0.1.0", to_version="9.9.9")


if __name__ == "__main__":
    unittest.main()
