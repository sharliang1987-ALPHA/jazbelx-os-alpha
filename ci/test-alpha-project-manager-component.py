#!/usr/bin/env python3
"""Static checks for the first native ALPHA Project Manager component."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
COMPONENT = ROOT / "alpha-layer" / "components" / "org-jazbelx-project-manager"
sys.path.insert(0, str(SDK))

from alpha_component_validate import validate_component


class ProjectManagerComponentTests(unittest.TestCase):
    def test_component_manifest_and_source_validate(self):
        report = validate_component(COMPONENT)
        self.assertEqual(report.component_id, "org.jazbelx.project-manager")
        self.assertEqual(report.version, "0.1.0")
        self.assertEqual(report.kind, "rust-library")
        self.assertEqual(report.requested_permissions, ())
        self.assertEqual(set(report.declared_effects), {"read", "write"})
        self.assertTrue(report.lockfile_present)

    def test_component_has_no_external_cargo_dependencies(self):
        cargo = (COMPONENT / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn("[dependencies]", cargo)
        self.assertNotIn("rusqlite", cargo)
        self.assertNotIn("serde", cargo)

    def test_repository_boundary_is_explicit(self):
        source = (COMPONENT / "src" / "lib.rs").read_text(encoding="utf-8")
        self.assertIn("pub trait ProjectRepository", source)
        self.assertIn("pub struct MemoryProjectRepository", source)
        self.assertIn("pub struct ProjectManager", source)
        self.assertIn("Optimistic", (COMPONENT / "README.md").read_text(encoding="utf-8"))
        self.assertNotIn("std::fs", source)
        self.assertNotIn("std::net", source)

    def test_domain_operations_and_limits_are_present(self):
        source = (COMPONENT / "src" / "lib.rs").read_text(encoding="utf-8")
        for method in ("create(", "get(", "list(", "update(", "set_state(", "delete("):
            self.assertIn(method, source)
        self.assertIn("MAX_PROJECTS: usize = 10_000", source)
        self.assertIn("MAX_PROJECT_DESCRIPTION_BYTES: usize = 4096", source)


if __name__ == "__main__":
    unittest.main()
