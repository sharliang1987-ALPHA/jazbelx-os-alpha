#!/usr/bin/env python3
"""Tests for declared ALPHA component ABI profile comparison."""
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_abi_profile import analyze_abi_profile, AbiProfileError

PROFILE = """schema_version = 1
abi_major = 1
abi_minor = 0
target_triple = "x86_64-unknown-linux-gnu"
pointer_width = 64
endianness = "little"
rust_edition = "2021"
panic_strategy = "abort"
component_api = "1"
required_symbols = ["alpha_component_descriptor_v1", "alpha_component_api_v1"]
"""


class AbiProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.component = self.base / "component"
        self.component.mkdir()
        self.host = self.base / "alpha-host-abi.toml"
        (self.component / "component-abi.toml").write_text(PROFILE, encoding="utf-8")
        self.host.write_text(PROFILE, encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_matching_profiles_are_declaration_match(self):
        report = analyze_abi_profile(self.component, self.host)
        self.assertEqual(report["status"], "DECLARATION_MATCH")
        self.assertFalse(report["code_loaded"])

    def test_target_triple_mismatch_is_rejected(self):
        self.host.write_text(PROFILE.replace("x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"), encoding="utf-8")
        report = analyze_abi_profile(self.component, self.host)
        self.assertEqual(report["status"], "INCOMPATIBLE")
        self.assertIn("target_triple", [x.get("field") for x in report["errors"]])

    def test_missing_host_symbol_is_rejected(self):
        self.host.write_text(PROFILE.replace(', "alpha_component_api_v1"', ""), encoding="utf-8")
        report = analyze_abi_profile(self.component, self.host)
        self.assertEqual(report["status"], "INCOMPATIBLE")
        self.assertIn("HOST_SYMBOLS_MISSING", [x["code"] for x in report["errors"]])

    def test_component_newer_minor_is_rejected(self):
        (self.component / "component-abi.toml").write_text(PROFILE.replace("abi_minor = 0", "abi_minor = 1"), encoding="utf-8")
        report = analyze_abi_profile(self.component, self.host)
        self.assertEqual(report["status"], "INCOMPATIBLE")

    def test_invalid_pointer_width_is_rejected(self):
        (self.component / "component-abi.toml").write_text(PROFILE.replace("pointer_width = 64", "pointer_width = 128"), encoding="utf-8")
        with self.assertRaises(AbiProfileError):
            analyze_abi_profile(self.component, self.host)

    def test_symlink_profile_is_rejected(self):
        real = self.base / "real.toml"
        real.write_text(PROFILE, encoding="utf-8")
        (self.component / "component-abi.toml").unlink()
        (self.component / "component-abi.toml").symlink_to(real)
        with self.assertRaises(AbiProfileError):
            analyze_abi_profile(self.component, self.host)


if __name__ == "__main__":
    unittest.main()
