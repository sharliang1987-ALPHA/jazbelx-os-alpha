#!/usr/bin/env python3
"""Tests for the metadata-only ALPHA native component registry."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_registry import register_component, list_components, RegistryError

TEMPLATE = SDK / "templates" / "rust-library"


class ComponentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.project = self.components / "sample"
        shutil.copytree(TEMPLATE, self.project)
        self.registry = self.base / "state" / "components.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_registers_validated_component_as_metadata_only(self):
        record = register_component(self.project, self.components, self.registry)
        self.assertEqual(record["state"], "STATICALLY_VALIDATED")
        self.assertEqual(record["component_id"], "org.jazbelx.example")
        self.assertEqual(len(record["source_sha256"]), 64)
        self.assertEqual(len(list_components(self.registry)), 1)

    def test_registration_is_idempotent_for_same_content(self):
        first = register_component(self.project, self.components, self.registry)
        second = register_component(self.project, self.components, self.registry)
        self.assertEqual(first, second)
        self.assertEqual(len(list_components(self.registry)), 1)

    def test_request_metadata_is_bound_into_registered_digest(self):
        request = self.project / "component-request.json"
        request.write_text('{"purpose":"initial"}', encoding="utf-8")
        register_component(self.project, self.components, self.registry)
        request.write_text('{"purpose":"changed"}', encoding="utf-8")
        with self.assertRaises(RegistryError):
            register_component(self.project, self.components, self.registry)

    def test_same_identity_version_with_changed_content_is_rejected(self):
        register_component(self.project, self.components, self.registry)
        source = self.project / "src" / "lib.rs"
        source.write_text(source.read_text() + "\npub fn changed() {}\n")
        with self.assertRaises(RegistryError):
            register_component(self.project, self.components, self.registry)

    def test_project_outside_approved_root_is_rejected(self):
        outside = self.base / "outside"
        shutil.copytree(TEMPLATE, outside)
        with self.assertRaises(RegistryError):
            register_component(outside, self.components, self.registry)

    def test_symlinked_component_root_is_rejected(self):
        alias = self.components / "alias"
        try:
            alias.symlink_to(self.project, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(RegistryError):
            register_component(alias, self.components, self.registry)


    def test_symlinked_components_root_is_rejected(self):
        alias = self.base / "components-link"
        try:
            alias.symlink_to(self.components, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(RegistryError):
            register_component(self.project, alias, self.registry)

    def test_symlinked_registry_destination_is_rejected(self):
        target = self.base / "real-registry.json"
        target.write_text('{"schema_version":1,"components":[]}', encoding="utf-8")
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.symlink_to(target)
        with self.assertRaises(RegistryError):
            register_component(self.project, self.components, self.registry)

    def test_corrupt_registry_is_rejected(self):
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text("{broken", encoding="utf-8")
        with self.assertRaises(RegistryError):
            list_components(self.registry)


if __name__ == "__main__":
    unittest.main()
