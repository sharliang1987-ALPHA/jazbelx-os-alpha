#!/usr/bin/env python3
"""Tests for exact-version ALPHA component dependency resolution."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_factory import prepare_component
from alpha_component_registry import register_component
from alpha_component_dependencies import resolve_dependencies, DependencyResolutionError

TEMPLATE = SDK / "templates" / "rust-library"


class DependencyResolverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.registry = self.base / "state" / "registry.json"

    def tearDown(self):
        self.temp.cleanup()

    def create(self, component_id, name):
        folder = self.components / component_id.replace(".", "-")
        shutil.copytree(TEMPLATE, folder)
        manifest = folder / "component.toml"
        text = manifest.read_text(encoding="utf-8")
        text = text.replace('org.jazbelx.example', component_id).replace('Example Native Component', name)
        manifest.write_text(text, encoding="utf-8")
        prepare_component(
            components_root=self.components,
            component_id=component_id,
            name=name,
            registry_path=self.registry,
        )
        return folder

    def register_again(self, folder):
        register_component(folder, self.components, self.registry)

    def test_resolves_dependency_before_root_deterministically(self):
        dep = self.create("org.jazbelx.core", "Core")
        root = self.create("org.jazbelx.editor", "Editor")
        declaration = root / "component-dependencies.toml"
        declaration.write_text(
            'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.core"\nversion = "0.1.0"\napi_version = "1"\n',
            encoding="utf-8",
        )
        self.register_again(root)
        result = resolve_dependencies(root, components_root=self.components, registry_path=self.registry)
        self.assertEqual(result["status"], "RESOLVED")
        self.assertEqual([x["component_id"] for x in result["build_order"]], ["org.jazbelx.core", "org.jazbelx.editor"])
        self.assertFalse(result["build_executed"])
        self.assertFalse(result["permissions_granted"])

    def test_missing_dependency_is_rejected(self):
        root = self.create("org.jazbelx.editor", "Editor")
        (root / "component-dependencies.toml").write_text(
            'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.missing"\nversion = "0.1.0"\napi_version = "1"\n',
            encoding="utf-8",
        )
        self.register_again(root)
        with self.assertRaises(DependencyResolutionError):
            resolve_dependencies(root, components_root=self.components, registry_path=self.registry)

    def test_dependency_cycle_is_rejected(self):
        a = self.create("org.jazbelx.alpha", "Alpha")
        b = self.create("org.jazbelx.beta", "Beta")
        (a / "component-dependencies.toml").write_text(
            'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.beta"\nversion = "0.1.0"\napi_version = "1"\n',
            encoding="utf-8",
        )
        (b / "component-dependencies.toml").write_text(
            'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.alpha"\nversion = "0.1.0"\napi_version = "1"\n',
            encoding="utf-8",
        )
        self.register_again(a)
        self.register_again(b)
        with self.assertRaises(DependencyResolutionError):
            resolve_dependencies(a, components_root=self.components, registry_path=self.registry)

    def test_rejects_root_outside_approved_components_root(self):
        root = self.create("org.jazbelx.editor", "Editor")
        outside = self.base / "outside"
        shutil.copytree(root, outside)
        with self.assertRaises(DependencyResolutionError):
            resolve_dependencies(outside, components_root=self.components, registry_path=self.registry)

    def test_rejects_duplicate_dependency_identity(self):
        root = self.create("org.jazbelx.editor", "Editor")
        declaration = root / "component-dependencies.toml"
        entry = '[[dependency]]\nid = "org.jazbelx.core"\nversion = "0.1.0"\napi_version = "1"\n'
        declaration.write_text("schema_version = 1\n\n" + entry + "\n" + entry, encoding="utf-8")
        self.register_again(root)
        with self.assertRaises(DependencyResolutionError):
            resolve_dependencies(root, components_root=self.components, registry_path=self.registry)


if __name__ == "__main__":
    unittest.main()
