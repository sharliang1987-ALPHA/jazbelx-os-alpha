#!/usr/bin/env python3
"""Tests for the fail-closed component build adapter."""
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
BUILD_ENGINE = ROOT / "alpha-layer" / "build-engine"
sys.path.insert(0, str(SDK))
sys.path.insert(0, str(BUILD_ENGINE))

from alpha_component_registry import register_component
from alpha_component_build import prepare_build, ComponentBuildError

TEMPLATE = SDK / "templates" / "rust-library"
TOOLCHAINS = BUILD_ENGINE / "toolchains.toml"


class ComponentBuildAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.project = self.components / "sample"
        import shutil
        shutil.copytree(TEMPLATE, self.project)
        self.registry = self.base / "state" / "components.json"
        register_component(self.project, self.components, self.registry)
        self.workspace = self.base / "build-workspace"
        self.workspace.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_empty_toolchain_registry_blocks_without_building(self):
        result = prepare_build(
            self.project,
            components_root=self.components,
            registry_path=self.registry,
            workspace_root=self.workspace,
            toolchain_registry=TOOLCHAINS,
        )
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["reason_code"], "TOOLCHAIN_NOT_REGISTERED")
        self.assertFalse(result["build_executed"])
        self.assertFalse(result["host_fallback"])

    def test_source_change_after_registration_is_rejected(self):
        source = self.project / "src" / "lib.rs"
        source.write_text(source.read_text() + "\npub fn changed() {}\n")
        with self.assertRaises(ComponentBuildError):
            prepare_build(
                self.project,
                components_root=self.components,
                registry_path=self.registry,
                workspace_root=self.workspace,
                toolchain_registry=TOOLCHAINS,
            )

    def test_workspace_must_exist_and_be_absolute(self):
        with self.assertRaises(ComponentBuildError):
            prepare_build(
                self.project,
                components_root=self.components,
                registry_path=self.registry,
                workspace_root=self.base / "missing",
                toolchain_registry=TOOLCHAINS,
            )

    def test_project_outside_components_root_is_rejected(self):
        outside = self.base / "outside"
        import shutil
        shutil.copytree(TEMPLATE, outside)
        with self.assertRaises(ComponentBuildError):
            prepare_build(
                outside,
                components_root=self.components,
                registry_path=self.registry,
                workspace_root=self.workspace,
                toolchain_registry=TOOLCHAINS,
            )


if __name__ == "__main__":
    unittest.main()
