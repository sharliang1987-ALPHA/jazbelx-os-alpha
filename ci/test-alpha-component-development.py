#!/usr/bin/env python3
"""End-to-end tests for request-driven static component creation."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_development import develop_from_request, DevelopmentError


class ComponentDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir(mode=0o700)
        self.registry = self.base / "state" / "registry.json"
        self.request = self.base / "request.json"
        self.payload = {
            "schema_version": 1,
            "component_id": "org.jazbelx.project-store",
            "name": "Project Store",
            "purpose": "Provide local project metadata storage.",
            "features": ["Create project records", "List project records"],
            "dependencies": [],
            "requested_permissions": ["filesystem.write"],
            "declared_effects": ["read", "write"],
            "acceptance_criteria": ["Records persist between sessions"],
            "types": [{"name": "ProjectRecord", "fields": [{"name": "project_id", "type": "u64"}, {"name": "active", "type": "bool"}]}],
            "operations": [
                {"function": "create_project", "kind": "is_nonzero", "params": ["project_id"]},
                {"function": "list_projects", "kind": "return_zero", "params": []},
            ],
            "interface": {
                "name": "ProjectStore",
                "functions": [
                    {"name": "create_project", "params": [{"name": "project_id", "type": "u64"}], "result": "bool"},
                    {"name": "list_projects", "params": [], "result": "u32"},
                ],
            },
        }
        self.request.write_text(json.dumps(self.payload), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_creates_registers_and_analyzes_component(self):
        result = develop_from_request(
            request_path=self.request,
            components_root=self.components,
            registry_path=self.registry,
        )
        self.assertEqual(result["status"], "COMPONENT_CREATED_STATIC_PLAN_READY")
        self.assertEqual(result["component"]["component_id"], self.payload["component_id"])
        self.assertEqual(result["dossier"]["status"], "STATIC_PLAN_READY")
        self.assertTrue((Path(result["component"]["directory"]) / "component-request.json").is_file())
        generated = Path(result["component"]["directory"]) / "src" / "alpha_interface.rs"
        self.assertTrue(generated.is_file())
        generated_text = generated.read_text(encoding="utf-8")
        self.assertIn("pub trait ProjectStore", generated_text)
        self.assertIn("fn create_project(&self, project_id: u64) -> bool;", generated_text)
        self.assertIn("fn list_projects(&self) -> u32;", generated_text)
        self.assertEqual(result["component"]["interface_functions"], 2)
        self.assertEqual(result["component"]["generated_types"], 1)
        self.assertEqual(result["component"]["generated_operations"], 2)
        implementation_file = Path(result["component"]["directory"]) / "src" / "alpha_implementation.rs"
        self.assertTrue(implementation_file.is_file())
        implementation_text = implementation_file.read_text(encoding="utf-8")
        self.assertIn("impl ProjectStore for GeneratedComponent", implementation_text)
        self.assertIn("project_id != 0", implementation_text)
        self.assertIn("fn list_projects(&self) -> u32", implementation_text)
        self.assertIn("        0", implementation_text)
        self.assertIn("side effects", implementation_text.lower())
        types_file = Path(result["component"]["directory"]) / "src" / "alpha_types.rs"
        self.assertTrue(types_file.is_file())
        types_text = types_file.read_text(encoding="utf-8")
        self.assertIn("pub struct ProjectRecord", types_text)
        self.assertIn("pub project_id: u64,", types_text)
        self.assertIn("pub active: bool,", types_text)
        self.assertFalse(result["dossier"]["decision"]["build_execution_authorized"])
        self.assertIn("PERMISSION_GRANTS", result["actions_not_performed"])

    def test_duplicate_destination_is_not_overwritten(self):
        first = develop_from_request(
            request_path=self.request,
            components_root=self.components,
            registry_path=self.registry,
        )
        source = Path(first["component"]["directory"]) / "component-request.json"
        before = source.read_bytes()
        with self.assertRaises(DevelopmentError):
            develop_from_request(
                request_path=self.request,
                components_root=self.components,
                registry_path=self.registry,
            )
        self.assertEqual(source.read_bytes(), before)

    def test_rejects_components_root_symlink(self):
        alias = self.base / "components-link"
        alias.symlink_to(self.components, target_is_directory=True)
        with self.assertRaises(DevelopmentError):
            develop_from_request(
                request_path=self.request,
                components_root=alias,
                registry_path=self.registry,
            )


if __name__ == "__main__":
    unittest.main()
