#!/usr/bin/env python3
"""Tests for bounded declarative ALPHA component requests."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))

from alpha_component_request import (
    normalize_request, load_request, ComponentRequestError,
)


def valid_payload():
    return {
        "schema_version": 1,
        "component_id": "org.jazbelx.project-store",
        "name": "Project Store",
        "purpose": "Provide local project metadata storage.",
        "features": ["Create project records", "List project records"],
        "dependencies": [],
        "requested_permissions": ["filesystem.write"],
        "declared_effects": ["read", "write"],
        "acceptance_criteria": ["Records persist between sessions"],
    }


class ComponentRequestTests(unittest.TestCase):
    def test_normalizes_valid_request_and_hashes_it(self):
        spec = normalize_request(valid_payload())
        self.assertEqual(spec["component"]["language"], "rust")
        self.assertEqual(spec["requirements"]["features"], [
            "Create project records", "List project records"
        ])
        self.assertEqual(len(spec["request_sha256"]), 64)
        self.assertFalse(spec["generation"]["source_generation_performed"])
        self.assertFalse(spec["security"]["permission_grants_performed"])

    def test_rejects_unknown_fields(self):
        payload = valid_payload()
        payload["shell_command"] = "arbitrary command"
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_rejects_unrecognized_permissions(self):
        payload = valid_payload()
        payload["requested_permissions"] = ["root.shell"]
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_rejects_duplicate_features(self):
        payload = valid_payload()
        payload["features"] = ["same", "same"]
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_rejects_unsupported_language(self):
        payload = valid_payload()
        payload["language"] = "python"
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_validates_custom_typed_interface(self):
        payload = valid_payload()
        payload["interface"] = {
            "name": "ProjectStore",
            "functions": [
                {"name": "create_project", "params": [{"name": "project_id", "type": "u64"}], "result": "bool"}
            ],
        }
        spec = normalize_request(payload)
        self.assertEqual(spec["interface"]["name"], "ProjectStore")
        self.assertEqual(spec["interface"]["functions"][0]["name"], "create_project")

    def test_rejects_unsupported_interface_type(self):
        payload = valid_payload()
        payload["interface"] = {
            "name": "ProjectStore",
            "functions": [{"name": "open_file", "params": [{"name": "path", "type": "string"}], "result": "bool"}],
        }
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_validates_native_struct_types(self):
        payload = valid_payload()
        payload["types"] = [
            {"name": "ProjectRecord", "fields": [
                {"name": "project_id", "type": "u64"},
                {"name": "active", "type": "bool"},
            ]}
        ]
        spec = normalize_request(payload)
        self.assertEqual(spec["types"][0]["name"], "ProjectRecord")
        self.assertEqual(len(spec["types"][0]["fields"]), 2)

    def test_rejects_unsupported_native_struct_type(self):
        payload = valid_payload()
        payload["types"] = [
            {"name": "ProjectRecord", "fields": [{"name": "path", "type": "String"}]}
        ]
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_validates_pure_operation_mapping(self):
        payload = valid_payload()
        payload["interface"] = {
            "name": "ProjectStore",
            "functions": [
                {"name": "is_valid", "params": [{"name": "project_id", "type": "u64"}], "result": "bool"}
            ],
        }
        payload["operations"] = [
            {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]}
        ]
        spec = normalize_request(payload)
        self.assertEqual(spec["operations"][0]["kind"], "is_nonzero")
        self.assertEqual(spec["component"]["kind"], "rust-library")

    def test_rejects_operation_signature_mismatch(self):
        payload = valid_payload()
        payload["interface"] = {
            "name": "ProjectStore",
            "functions": [
                {"name": "is_valid", "params": [{"name": "project_id", "type": "u64"}], "result": "u64"}
            ],
        }
        payload["operations"] = [
            {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]}
        ]
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_rejects_partial_interface_implementation(self):
        payload = valid_payload()
        payload["interface"] = {
            "name": "ProjectStore",
            "functions": [
                {"name": "is_valid", "params": [{"name": "project_id", "type": "u64"}], "result": "bool"},
                {"name": "count", "params": [], "result": "u32"},
            ],
        }
        payload["operations"] = [
            {"function": "is_valid", "kind": "is_nonzero", "params": ["project_id"]}
        ]
        with self.assertRaises(ComponentRequestError):
            normalize_request(payload)

    def test_loads_bounded_json_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "request.json"
            import json
            source.write_text(json.dumps(valid_payload()), encoding="utf-8")
            spec = load_request(source)
            self.assertEqual(spec["component"]["component_id"],
                             "org.jazbelx.project-store")


if __name__ == "__main__":
    unittest.main()
