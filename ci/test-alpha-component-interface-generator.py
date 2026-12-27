#!/usr/bin/env python3
"""Tests for constrained ALPHA component interface generation."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_interface_generator import generate_interface, InterfaceGenerationError

TEMPLATE = SDK / "templates" / "rust-library"


class InterfaceGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.component = Path(self.temp.name) / "component"
        shutil.copytree(TEMPLATE, self.component)

    def tearDown(self):
        self.temp.cleanup()

    def test_generates_rust_trait_and_module_declaration(self):
        result = generate_interface(self.component)
        generated = (self.component / "src" / "alpha_interface.rs").read_text(encoding="utf-8")
        lib = (self.component / "src" / "lib.rs").read_text(encoding="utf-8")
        self.assertEqual(result["status"], "GENERATED_DECLARATIONS")
        self.assertIn("pub trait ExampleService", generated)
        self.assertIn("fn get_status(&self) -> u32;", generated)
        self.assertIn("fn set_enabled(&self, enabled: bool) -> ();", generated)
        self.assertIn("pub mod alpha_interface;", lib)
        self.assertFalse(result["build_executed"])

    def test_refuses_overwrite(self):
        generate_interface(self.component)
        with self.assertRaises(InterfaceGenerationError):
            generate_interface(self.component)

    def test_rejects_unsupported_pointer_type(self):
        contract = self.component / "component-interface.toml"
        contract.write_text(
            'schema_version = 1\n[interface]\nname = "UnsafeService"\nversion = "1"\n'
            '[[interface.functions]]\nname = "run"\nparams = [{ name = "ptr", type = "pointer" }]\nresult = "unit"\n',
            encoding="utf-8",
        )
        with self.assertRaises(InterfaceGenerationError):
            generate_interface(self.component)

    def test_rejects_duplicate_function_names(self):
        contract = self.component / "component-interface.toml"
        contract.write_text(
            'schema_version = 1\n[interface]\nname = "DuplicateService"\nversion = "1"\n'
            '[[interface.functions]]\nname = "run"\nparams = []\nresult = "unit"\n'
            '[[interface.functions]]\nname = "run"\nparams = []\nresult = "unit"\n',
            encoding="utf-8",
        )
        with self.assertRaises(InterfaceGenerationError):
            generate_interface(self.component)

    def test_rejects_symlink_contract(self):
        contract = self.component / "component-interface.toml"
        real = Path(self.temp.name) / "real.toml"
        shutil.copyfile(contract, real)
        contract.unlink()
        contract.symlink_to(real)
        with self.assertRaises(InterfaceGenerationError):
            generate_interface(self.component)

    def test_rejects_existing_module_declaration(self):
        lib = self.component / "src" / "lib.rs"
        lib.write_text(lib.read_text(encoding="utf-8") + "\npub mod alpha_interface;\n", encoding="utf-8")
        with self.assertRaises(InterfaceGenerationError):
            generate_interface(self.component)


if __name__ == "__main__":
    unittest.main()
