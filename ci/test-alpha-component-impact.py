#!/usr/bin/env python3
"""Tests for reverse dependency impact analysis."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_registry import register_component
from alpha_component_impact import analyze_impact, ImpactAnalysisError

TEMPLATE = SDK / "templates" / "rust-library"


class ComponentImpactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.registry = self.base / "state" / "registry.json"

    def tearDown(self):
        self.temp.cleanup()

    def create(self, component_id, dependency=None):
        folder = self.components / component_id.replace(".", "-")
        shutil.copytree(TEMPLATE, folder)
        manifest = folder / "component.toml"
        raw = manifest.read_text(encoding="utf-8")
        raw = raw.replace("org.jazbelx.example", component_id)
        manifest.write_text(raw, encoding="utf-8")
        if dependency:
            dep_id, dep_version = dependency
            (folder / "component-dependencies.toml").write_text(
                "schema_version = 1\n\n[[dependency]]\n"
                f'id = "{dep_id}"\nversion = "{dep_version}"\napi_version = "1"\n',
                encoding="utf-8",
            )
        register_component(folder, self.components, self.registry)
        return folder

    def test_reports_direct_and_transitive_dependents_in_order(self):
        self.create("org.jazbelx.base")
        self.create("org.jazbelx.middle", ("org.jazbelx.base", "0.1.0"))
        self.create("org.jazbelx.app", ("org.jazbelx.middle", "0.1.0"))
        report = analyze_impact(
            components_root=self.components,
            registry_path=self.registry,
            component_id="org.jazbelx.base",
            version="0.1.0",
        )
        self.assertEqual(report["impact_count"], 2)
        self.assertEqual(
            [x["component_id"] for x in report["direct_dependents"]],
            ["org.jazbelx.middle"],
        )
        self.assertEqual(
            [x["component_id"] for x in report["transitive_dependents"]],
            ["org.jazbelx.app"],
        )
        self.assertEqual(
            [x["component_id"] for x in report["review_order"]],
            ["org.jazbelx.middle", "org.jazbelx.app"],
        )
        self.assertTrue(report["graph_verified"])
        self.assertFalse(report["build_executed"])

    def test_component_with_no_dependents_returns_empty_impact(self):
        self.create("org.jazbelx.standalone")
        report = analyze_impact(
            components_root=self.components,
            registry_path=self.registry,
            component_id="org.jazbelx.standalone",
            version="0.1.0",
        )
        self.assertEqual(report["impact_count"], 0)
        self.assertEqual(report["review_order"], [])

    def test_unresolved_dependency_blocks_analysis(self):
        self.create("org.jazbelx.consumer", ("org.jazbelx.missing", "0.1.0"))
        with self.assertRaises(ImpactAnalysisError):
            analyze_impact(
                components_root=self.components,
                registry_path=self.registry,
                component_id="org.jazbelx.consumer",
                version="0.1.0",
            )

    def test_cycle_blocks_analysis(self):
        self.create("org.jazbelx.alpha", ("org.jazbelx.beta", "0.1.0"))
        self.create("org.jazbelx.beta", ("org.jazbelx.alpha", "0.1.0"))
        with self.assertRaises(ImpactAnalysisError):
            analyze_impact(
                components_root=self.components,
                registry_path=self.registry,
                component_id="org.jazbelx.alpha",
                version="0.1.0",
            )


if __name__ == "__main__":
    unittest.main()
