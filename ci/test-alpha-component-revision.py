#!/usr/bin/env python3
"""Tests for immutable versioned component source revisions."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_factory import prepare_component
from alpha_component_registry import list_components
from alpha_component_revision import create_revision, RevisionError


class ComponentRevisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir(mode=0o700)
        self.registry = self.base / "state" / "registry.json"
        self.initial = prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.revision-demo",
            name="Revision Demo",
            registry_path=self.registry,
        )
        self.source = Path(self.initial["directory"])

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_new_patch_revision_and_preserves_original(self):
        original_manifest = (self.source / "component.toml").read_bytes()
        result = create_revision(
            source_dir=self.source, components_root=self.components,
            registry_path=self.registry)
        revision = Path(result["directory"])
        self.assertEqual(result["previous_version"], "0.1.0")
        self.assertEqual(result["new_version"], "0.1.1")
        self.assertTrue(self.source.is_dir())
        self.assertEqual((self.source / "component.toml").read_bytes(), original_manifest)
        self.assertTrue(revision.is_dir())
        self.assertIn("0.1.1", (revision / "component.toml").read_text())
        records = list_components(self.registry)
        self.assertEqual(len(records), 2)
        self.assertEqual({item["version"] for item in records}, {"0.1.0", "0.1.1"})
        self.assertFalse(result["build_performed"])
        self.assertFalse(result["permissions_granted"])

    def test_refuses_overwrite_of_existing_revision(self):
        create_revision(source_dir=self.source, components_root=self.components,
                        registry_path=self.registry, new_version="0.1.1")
        with self.assertRaises(RevisionError):
            create_revision(source_dir=self.source, components_root=self.components,
                            registry_path=self.registry, new_version="0.1.1")

    def test_rejects_invalid_version(self):
        with self.assertRaises(RevisionError):
            create_revision(source_dir=self.source, components_root=self.components,
                            registry_path=self.registry, new_version="../latest")

    def test_rejects_source_symlink(self):
        alias = self.components / "source-link"
        alias.symlink_to(self.source, target_is_directory=True)
        with self.assertRaises(RevisionError):
            create_revision(source_dir=alias, components_root=self.components,
                            registry_path=self.registry)


if __name__ == "__main__":
    unittest.main()
