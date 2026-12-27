#!/usr/bin/env python3
"""Integration tests for the static ALPHA component planning orchestrator."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_factory import prepare_component
from alpha_component_orchestrator import plan_component, OrchestrationError


class ComponentOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir(mode=0o700)
        self.registry = self.base / "state" / "registry.json"
        created = prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.orchestrator-demo",
            name="Orchestrator Demo",
            registry_path=self.registry,
        )
        self.project = Path(created["directory"])

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_static_dossier_without_building(self):
        dossier = plan_component(
            component_dir=self.project,
            components_root=self.components,
            registry_path=self.registry,
        )
        self.assertEqual(dossier["status"], "STATIC_PLAN_READY")
        self.assertEqual(dossier["component"]["version"], "0.1.0")
        self.assertEqual(dossier["dependency_resolution"]["component_count"], 1)
        self.assertEqual(dossier["compatibility"]["status"], "COMPATIBLE_WITH_WARNINGS")
        self.assertEqual(dossier["impact"]["impact_count"], 0)
        self.assertEqual(len(dossier["dossier_sha256"]), 64)
        self.assertFalse(dossier["decision"]["build_request_allowed"])
        self.assertFalse(dossier["decision"]["build_execution_authorized"])
        self.assertFalse(dossier["decision"]["component_code_executed"])

    def test_rejects_component_outside_approved_root(self):
        outside = self.base / "outside"
        outside.mkdir()
        with self.assertRaises(OrchestrationError):
            plan_component(
                component_dir=outside,
                components_root=self.components,
                registry_path=self.registry,
            )

    def test_rejects_symbolic_link_component_path(self):
        alias = self.components / "component-link"
        alias.symlink_to(self.project, target_is_directory=True)
        with self.assertRaises(OrchestrationError):
            plan_component(
                component_dir=alias,
                components_root=self.components,
                registry_path=self.registry,
            )


if __name__ == "__main__":
    unittest.main()
