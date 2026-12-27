#!/usr/bin/env python3
"""Tests for fail-closed ALPHA component manifest validation."""
import shutil
import sys
import tempfile
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
SDK=ROOT/"alpha-layer/component-sdk"
sys.path.insert(0,str(SDK))
from alpha_component_validate import validate_component, ComponentValidationError
TEMPLATE=SDK/"templates"/"rust-library"

class ComponentValidatorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.project=Path(self.temp.name)/"component"
        shutil.copytree(TEMPLATE,self.project)
    def tearDown(self): self.temp.cleanup()

    def test_valid_rust_library_template_is_accepted(self):
        report=validate_component(self.project)
        self.assertEqual(report.component_id,"org.jazbelx.example")
        self.assertEqual(report.kind,"rust-library")
        self.assertEqual(report.api_version,"1")

    def test_unknown_manifest_key_is_rejected(self):
        p=self.project/"component.toml"
        p.write_text(p.read_text()+chr(10)+'unexpected = true'+chr(10))
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_unknown_permission_is_rejected(self):
        p=self.project/"component.toml"
        p.write_text(p.read_text().replace('requested = []', 'requested = ["root.unrestricted"]'))
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_build_network_must_remain_disabled(self):
        p=self.project/"component.toml"
        p.write_text(p.read_text().replace("network = false","network = true"))
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_cargo_version_must_match_component_version(self):
        p=self.project/"Cargo.toml"
        p.write_text(p.read_text().replace('version = "0.1.0"', 'version = "9.9.9"'))
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_external_cargo_dependency_is_rejected(self):
        p=self.project/"Cargo.toml"
        p.write_text(p.read_text()+chr(10)+'[dependencies]'+chr(10)+'serde = "1"'+chr(10))
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_missing_lockfile_is_rejected(self):
        (self.project/"Cargo.lock").unlink()
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

    def test_root_symlink_is_rejected(self):
        alias=Path(self.temp.name)/"alias"
        try: alias.symlink_to(self.project,target_is_directory=True)
        except (OSError, NotImplementedError): self.skipTest("symlinks unavailable")
        with self.assertRaises(ComponentValidationError): validate_component(alias)
    def test_source_symlink_is_rejected(self):
        target=self.project/"outside.rs"
        target.write_text("pub fn outside() {}")
        link=self.project/"src"/"linked.rs"
        try: link.symlink_to(target)
        except (OSError, NotImplementedError): self.skipTest("symlinks unavailable")
        with self.assertRaises(ComponentValidationError): validate_component(self.project)

if __name__=="__main__": unittest.main()
