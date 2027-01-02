from __future__ import annotations

import sys
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_development_specification import (
    DevelopmentSpecificationError,
    create_development_specification,
)


def request_fixture():
    return {
        "schema_version": 1,
        "request_sha256": "a" * 64,
        "component": {
            "component_id": "org.alpha.inventory",
            "name": "Inventory",
            "purpose": "Track inventory balances",
            "kind": "rust-library",
            "language": "rust",
        },
        "requirements": {
            "features": ["Record stock movements", "Read current balance"],
            "acceptance_criteria": ["A movement changes the balance", "Negative stock is rejected"],
        },
        "interface": {
            "name": "InventoryService",
            "version": "1",
            "functions": [
                {"name": "get_balance", "params": [{"name": "item_id", "type": "u32"}], "result": "u32"}
            ],
        },
        "types": [{"name": "StockMovement", "fields": [{"name": "quantity", "type": "u32"}]}],
        "operations": [],
        "dependencies": [],
        "security": {"requested_permissions": [], "declared_effects": []},
    }


class DevelopmentSpecificationTests(unittest.TestCase):
    def test_specification_is_deterministic_and_hashed(self):
        first = create_development_specification(request_fixture())
        second = create_development_specification(request_fixture())
        self.assertEqual(first, second)
        self.assertEqual(len(first["specification_sha256"]), 64)
        self.assertEqual(first["source_request_sha256"], "a" * 64)

    def test_requirements_and_acceptance_criteria_are_traceable(self):
        spec = create_development_specification(request_fixture())
        self.assertEqual([x["requirement_id"] for x in spec["requirements"]["functional"]],
                         ["FR-001", "FR-002"])
        self.assertEqual([x["criterion_id"] for x in spec["requirements"]["acceptance"]],
                         ["AC-001", "AC-002"])
        self.assertTrue(all(x["verification_status"] == "not_verified"
                            for x in spec["requirements"]["acceptance"]))
        self.assertFalse(spec["requirements"]["semantic_mapping_performed"])

    def test_architecture_uses_only_declared_contracts_and_templates(self):
        spec = create_development_specification(request_fixture())
        self.assertEqual([x["module_id"] for x in spec["architecture"]["modules"]],
                         ["interface", "types"])
        self.assertEqual(spec["architecture"]["modules"][0]["source_file"],
                         "src/alpha_interface.rs")
        self.assertFalse(spec["architecture"]["architecture_inferred"])

    def test_specification_does_not_execute_or_grant_anything(self):
        spec = create_development_specification(request_fixture())
        self.assertFalse(spec["security"]["permission_grants_performed"])
        self.assertFalse(spec["validation_plan"]["test_execution_performed"])
        self.assertFalse(spec["validation_plan"]["build_execution_performed"])
        self.assertFalse(spec["lifecycle"]["source_generation_performed"])
        self.assertFalse(spec["lifecycle"]["activation_performed"])

    def test_rejects_missing_normalized_contract(self):
        with self.assertRaises(DevelopmentSpecificationError):
            create_development_specification({"schema_version": 1})


if __name__ == "__main__":
    unittest.main()
