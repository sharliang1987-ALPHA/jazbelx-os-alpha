#!/usr/bin/env python3
"""Tests for the ALPHA native component project generator."""
import sys
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
SDK=ROOT/"alpha-layer/component-sdk"
sys.path.insert(0,str(SDK))
from alpha_component_new import create_component, ComponentCreationError

class ComponentSDKTests(unittest.TestCase):
    def test_creates_native_rust_library_scaffold(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"image-tools"
            result=create_component(target,component_id="org.jazbelx.image-tools",name="Image Tools")
            self.assertEqual(result,target)
            self.assertTrue((target/"Cargo.toml").is_file())
            self.assertTrue((target/"src/lib.rs").is_file())
            manifest=(target/"component.toml").read_text()
            self.assertIn('id = "org.jazbelx.image-tools"',manifest)
            self.assertIn('kind = "rust-library"',manifest)

    def test_refuses_to_overwrite_existing_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            target=Path(temp)/"existing"
            target.mkdir()
            with self.assertRaises(ComponentCreationError):
                create_component(target,component_id="org.jazbelx.demo",name="Demo Component")

    def test_rejects_invalid_component_identifier(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ComponentCreationError):
                create_component(Path(temp)/"bad",component_id="../escape",name="Bad Component")

    def test_rejects_invalid_name(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ComponentCreationError):
                create_component(Path(temp)/"bad",component_id="org.jazbelx.demo",name="../bad")

if __name__=="__main__": unittest.main()
