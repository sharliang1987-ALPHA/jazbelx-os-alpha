#!/usr/bin/env python3
"""Tests for static ALPHA component compatibility analysis."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_registry import register_component
from alpha_component_compatibility import analyze_compatibility, CompatibilityError

TEMPLATE = SDK / "templates" / "rust-library"


class CompatibilityAnalyzerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.registry = self.base / "state" / "registry.json"

    def tearDown(self):
        self.temp.cleanup()

    def make_component(self, component_id, *, permissions=None, effects=None, missing_dependency=False):
        folder = self.components / component_id.replace(".", "-")
        shutil.copytree(TEMPLATE, folder)
        manifest = folder / "component.toml"
        raw = manifest.read_text(encoding="utf-8")
        raw = raw.replace("org.jazbelx.example", component_id)
        if permissions is not None:
            raw = raw.replace("requested = []", "requested = [" + ", ".join(f'"{x}"' for x in permissions) + "]")
        if effects is not None:
            raw = raw.replace('declared = ["read"]', "declared = [" + ", ".join(f'"{x}"' for x in effects) + "]")
        manifest.write_text(raw, encoding="utf-8")
        if missing_dependency:
            (folder / "component-dependencies.toml").write_text(
                'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.missing"\nversion = "0.1.0"\napi_version = "1"\n',
                encoding="utf-8",
            )
        register_component(folder, self.components, self.registry)
        return folder

    def test_default_component_is_compatible(self):
        root = self.make_component("org.jazbelx.editor")
        report = analyze_compatibility(root, components_root=self.components, registry_path=self.registry)
        self.assertEqual(report["status"], "COMPATIBLE_WITH_WARNINGS")
        self.assertIn("EFFECT_WITHOUT_PERMISSION", [x["code"] for x in report["diagnostics"]])
        self.assertFalse(report["build_executed"])
        self.assertFalse(report["permissions_granted"])
        self.assertEqual(report["component_count"], 1)

    def test_permission_requires_matching_declared_effect(self):
        root = self.make_component(
            "org.jazbelx.network-tool",
            permissions=["network.connect"],
            effects=["read"],
        )
        report = analyze_compatibility(root, components_root=self.components, registry_path=self.registry)
        self.assertEqual(report["status"], "INCOMPATIBLE")
        self.assertIn("PERMISSION_EFFECT_NOT_DECLARED", [x["code"] for x in report["diagnostics"]])

    def test_extra_effect_is_warning(self):
        root = self.make_component(
            "org.jazbelx.reader",
            permissions=["filesystem.read"],
            effects=["read", "network"],
        )
        report = analyze_compatibility(root, components_root=self.components, registry_path=self.registry)
        self.assertEqual(report["status"], "COMPATIBLE_WITH_WARNINGS")
        self.assertIn("EFFECT_WITHOUT_PERMISSION", [x["code"] for x in report["diagnostics"]])

    def test_missing_dependency_fails_closed(self):
        root = self.make_component("org.jazbelx.editor")
        (root / "component-dependencies.toml").write_text(
            'schema_version = 1\n\n[[dependency]]\nid = "org.jazbelx.missing"\nversion = "0.1.0"\napi_version = "1"\n',
            encoding="utf-8",
        )
        # A changed registered tree must not be treated as the same component.
        with self.assertRaises(CompatibilityError):
            analyze_compatibility(root, components_root=self.components, registry_path=self.registry)

    def test_rejects_component_outside_approved_root(self):
        root = self.make_component("org.jazbelx.editor")
        outside = self.base / "outside"
        shutil.copytree(root, outside)
        with self.assertRaises(CompatibilityError):
            analyze_compatibility(outside, components_root=self.components, registry_path=self.registry)


if __name__ == "__main__":
    unittest.main()
