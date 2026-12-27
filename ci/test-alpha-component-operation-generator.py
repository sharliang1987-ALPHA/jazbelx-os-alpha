#!/usr/bin/env python3
"""Unit tests for bounded pure Rust operation generation."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_operation_generator import (
    OperationGenerationError,
    render_implementation,
)


class OperationGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.interface = {
            "name": "ProjectStore",
            "functions": [
                {"name": "is_valid", "params": [{"name": "project_id", "type": "u64"}], "result": "bool"},
                {"name": "count", "params": [], "result": "u32"},
            ],
        }

    def test_generates_complete_pure_trait_implementation(self):
        rendered = render_implementation(self.interface, [
            {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]},
            {"function": "count", "kind": "return_zero", "params": []},
        ])
        self.assertIn("use crate::alpha_interface::ProjectStore;", rendered)
        self.assertIn("impl ProjectStore for GeneratedComponent", rendered)
        self.assertIn("project_id != 0", rendered)
        self.assertIn("fn count(&self) -> u32", rendered)
        self.assertIn("        0", rendered)

    def test_rejects_missing_interface_implementation(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]}
            ])

    def test_rejects_duplicate_function_implementation(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]},
                {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]},
            ])

    def test_rejects_parameter_mapping_mismatch(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": "is_valid", "kind": "is_nonzero", "params": ["wrong_name"]},
                {"function": "count", "kind": "return_zero", "params": []},
            ])

    def test_rejects_rust_identifier_injection_in_interface_name(self):
        malicious = dict(self.interface)
        malicious["name"] = "ProjectStore; compile_error!(\"injected\")"
        with self.assertRaises(OperationGenerationError):
            render_implementation(malicious, [])

    def test_rejects_malformed_direct_operation_target(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": ["is_valid"], "kind": "is_nonzero", "params": ["project_id"]}
            ])

    def test_rejects_malformed_direct_parameter_mapping(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": "is_valid", "kind": "is_nonzero", "params": [1]},
                {"function": "count", "kind": "return_zero", "params": []},
            ])

    def test_rejects_unsupported_operation_kind(self):
        with self.assertRaises(OperationGenerationError):
            render_implementation(self.interface, [
                {"function": "is_valid", "kind": "execute_shell", "params": ["project_id"]},
                {"function": "count", "kind": "return_zero", "params": []},
            ])


if __name__ == "__main__":
    unittest.main()
