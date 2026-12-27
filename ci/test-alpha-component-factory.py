#!/usr/bin/env python3
"""Integration tests for the ALPHA component factory."""
import json
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_factory import prepare_component, FactoryError
from alpha_component_registry import list_components


class ComponentFactoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.registry = self.base / "state" / "registry.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_factory_creates_validates_and_registers_component(self):
        result = prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.image-tools",
            name="Image Tools",
            registry_path=self.registry,
        )
        self.assertEqual(result["registry_state"], "STATICALLY_VALIDATED")
        self.assertEqual(result["next_state"], "BUILD_PENDING")
        self.assertEqual(
            result["actions_not_performed"],
            ["COMPILE", "TEST", "INSTALL", "ACTIVATE", "EXECUTE", "GRANT_PERMISSIONS"],
        )
        self.assertTrue((Path(result["directory"]) / "src" / "lib.rs").is_file())
        self.assertTrue((Path(result["directory"]) / "src" / "alpha_interface.rs").is_file())
        self.assertEqual(result["interface_name"], "ExampleService")
        self.assertEqual(result["interface_functions"], 2)
        self.assertIn("INTERFACE_GENERATED", result["actions_performed"])
        self.assertEqual(len(list_components(self.registry)), 1)

    def test_factory_refuses_to_overwrite_existing_destination(self):
        destination = self.components / "org-jazbelx-image-tools"
        destination.mkdir()
        with self.assertRaises(FactoryError):
            prepare_component(
                components_root=self.components,
                component_id="org.jazbelx.image-tools",
                name="Image Tools",
                registry_path=self.registry,
            )

    def test_factory_refuses_symlinked_components_root(self):
        alias = self.base / "components-link"
        try:
            alias.symlink_to(self.components, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(FactoryError):
            prepare_component(
                components_root=alias,
                component_id="org.jazbelx.image-tools",
                name="Image Tools",
                registry_path=self.registry,
            )

    def test_invalid_component_name_is_rejected(self):
        with self.assertRaises(FactoryError):
            prepare_component(
                components_root=self.components,
                component_id="org.jazbelx.image-tools",
                name="../unsafe",
                registry_path=self.registry,
            )

    def test_invalid_component_id_is_rejected(self):
        with self.assertRaises(FactoryError):
            prepare_component(
                components_root=self.components,
                component_id="../escape",
                name="Image Tools",
                registry_path=self.registry,
            )


if __name__ == "__main__":
    unittest.main()
