#!/usr/bin/env python3
"""Read-only component integrity health assessment tests."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer" / "component-sdk"))
import alpha_component_health as health


class ComponentHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.pointer = self.root / "active.json"
        self.data = {
            "schema_version": 1, "component_id": "org.alpha.demo",
            "version": "1.0.0", "artifact_sha256": "a" * 64, "generation": 3,
        }
        self.pointer.write_text(json.dumps(self.data, sort_keys=True, separators=(",", ":")))
        self.components = self.root / "components"
        self.components.mkdir(mode=0o700)

    def tearDown(self):
        self.temp.cleanup()

    def test_reports_integrity_without_claiming_runtime_health(self):
        store = self.components / "org" / "alpha" / "demo" / "1.0.0" / ("a" * 64)
        store.mkdir(parents=True, mode=0o700)
        receipt = {
            "transaction_id": "tx-01", "plan_sha256": "b" * 64,
        }
        (store / "store-receipt.json").write_text(json.dumps(receipt))
        with patch.object(health, "_verify_stored_artifact", return_value=store / "component.bin"):
            result = health.assess_active_component(
                active_pointer_path=self.pointer, components_root=self.components)
        self.assertEqual(result["status"], "INTEGRITY_VERIFIED_RUNTIME_UNCHECKED")
        self.assertEqual(result["artifact_integrity"], "VERIFIED")
        self.assertEqual(result["service_health"], "NOT_CHECKED")
        self.assertFalse(result["component_code_executed"])
        self.assertFalse(result["permissions_granted"])

    def test_rejects_invalid_pointer_schema(self):
        self.pointer.write_text('{"unexpected":true}')
        with self.assertRaises(health.ComponentHealthError):
            health.assess_active_component(
                active_pointer_path=self.pointer, components_root=self.components)

    def test_rejects_symbolic_link_pointer(self):
        link = self.root / "pointer-link"
        link.symlink_to(self.pointer)
        with self.assertRaises(health.ComponentHealthError):
            health.assess_active_component(
                active_pointer_path=link, components_root=self.components)


if __name__ == "__main__":
    unittest.main()
