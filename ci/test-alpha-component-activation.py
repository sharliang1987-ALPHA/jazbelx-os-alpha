#!/usr/bin/env python3
"""Tests for read-only active-component planning."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_activation as activation


class FakeDB:
    def __init__(self, row): self.row = row
    def execute(self, *args):
        class Result:
            def __init__(self, row): self.row = row
            def fetchone(self): return self.row
        return Result(self.row)
    def close(self): pass


class ActivationPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.components = self.root / "components"
        self.components.mkdir()
        self.pointer = self.root / "active.json"
        self.txid = "12345678-1234-1234-1234-123456789012"
        self.row = ("VERIFIED", "a"*64, "org.alpha.demo", "1.0.0")
        self.verified = {
            "status": "STORED_INACTIVE_VERIFIED",
            "transaction_id": self.txid,
            "component_id": "org.alpha.demo",
            "version": "1.0.0",
            "artifact_sha256": "b"*64,
            "stored_path": str(self.components / "org/alpha/demo/1.0.0" / ("b"*64)),
            "permissions_granted": False,
            "activation_performed": False,
        }

    def tearDown(self): self.temp.cleanup()

    def prepare(self):
        with patch.object(activation, "verify_stored_component", return_value=self.verified), \
             patch.object(activation, "_database", return_value=(FakeDB(self.row), None)):
            return activation.prepare_activation_plan(
                journal_path=self.root / "journal.db",
                transaction_id=self.txid,
                components_root=self.components,
                active_pointer_path=self.pointer,
            )

    def test_prepares_first_generation_without_writing_pointer(self):
        plan = self.prepare()
        self.assertEqual(plan["status"], "ACTIVATION_REVIEW_REQUIRED")
        self.assertEqual(plan["expected_active_generation"], 0)
        self.assertEqual(plan["target_pointer"]["generation"], 1)
        self.assertTrue(plan["activation_authorization_required"])
        self.assertFalse(plan["activation_performed"])
        self.assertFalse(self.pointer.exists())

    def test_cas_captures_existing_pointer_generation_and_hash(self):
        current = {
            "schema_version": 1, "component_id": "org.alpha.demo",
            "version": "0.9.0", "artifact_sha256": "c"*64, "generation": 4,
        }
        raw = json.dumps(current, sort_keys=True, separators=(",", ":")).encode()
        self.pointer.write_bytes(raw)
        self.pointer.chmod(0o600)
        plan = self.prepare()
        self.assertEqual(plan["expected_active_generation"], 4)
        self.assertEqual(plan["expected_active_pointer_sha256"], __import__("hashlib").sha256(raw).hexdigest())
        self.assertEqual(plan["target_pointer"]["generation"], 5)
        self.assertEqual(self.pointer.read_bytes(), raw)

    def test_rejects_other_component_pointer(self):
        current = {
            "schema_version": 1, "component_id": "org.alpha.other",
            "version": "1.0.0", "artifact_sha256": "c"*64, "generation": 1,
        }
        self.pointer.write_text(json.dumps(current))
        self.pointer.chmod(0o600)
        with self.assertRaises(activation.ActivationPlanError):
            self.prepare()

    def test_rejects_non_verified_transaction(self):
        self.row = ("STAGED", "a"*64, "org.alpha.demo", "1.0.0")
        with self.assertRaises(activation.ActivationPlanError):
            self.prepare()

    def test_inspection_does_not_execute_component(self):
        self.assertEqual(
            activation.inspect_active_component(active_pointer_path=self.pointer)["status"],
            "NO_ACTIVE_COMPONENT",
        )
        self.assertFalse(self.pointer.exists())


if __name__ == "__main__":
    unittest.main()
