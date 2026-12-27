#!/usr/bin/env python3
"""Tests for read-only component promotion planning."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_promotion as promotion

class FakeDB:
    def __init__(self, row): self.row = row
    def execute(self, *args):
        class Result:
            def __init__(self, row): self.row = row
            def fetchone(self): return self.row
        return Result(self.row)
    def close(self): pass

class PromotionPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.components = self.root / "components"
        self.components.mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        artifact = b"alpha-component-fixture"
        (self.stage / "component.bin").write_bytes(artifact)
        self.digest = hashlib.sha256(artifact).hexdigest()
        self.inventory = {
            "schema_version": 1, "status": "STAGED_NOT_INSTALLED",
            "component_id": "org.alpha.demo", "version": "1.0.0",
            "plan_sha256": "a"*64, "staging_path": str(self.stage),
            "entry_count": 1, "total_bytes": len(artifact),
            "entries": [{"path":"component.bin","size":len(artifact),"sha256":self.digest}],
            "artifact_sha256": self.digest, "permissions_granted": False,
            "activation_performed": False, "install_permitted": False,
        }
        self.receipt = {"staging_path":str(self.stage),"inventory":self.inventory,
                        "inventory_sha256":"b"*64}
        self.txid = "12345678-1234-1234-1234-123456789012"

    def tearDown(self): self.temp.cleanup()

    def build(self, state="VERIFIED"):
        return promotion.prepare_promotion_plan(
            journal_path=self.root / "journal.db", transaction_id=self.txid,
            active_pointer_path=self.root / "active.json", components_root=self.components)

    def test_creates_cas_plan_without_mutating_active_pointer(self):
        with patch.object(promotion, "load_stage_receipt", return_value=self.receipt), \\
             patch.object(promotion, "_database", return_value=(FakeDB(("VERIFIED","a"*64,"org.alpha.demo","1.0.0")), None)):
            plan = self.build()
        self.assertEqual(plan["status"], "PROMOTION_PLAN_ONLY")
        self.assertEqual(plan["expected_active_generation"], 0)
        self.assertEqual(plan["target_generation"], 1)
        self.assertFalse(plan["promotion_performed"])
        self.assertFalse(plan["activation_performed"])
        self.assertFalse((self.root / "active.json").exists())

    def test_rejects_transaction_not_verified(self):
        with patch.object(promotion, "load_stage_receipt", return_value=self.receipt), \\
             patch.object(promotion, "_database", return_value=(FakeDB(("STAGED","a"*64,"org.alpha.demo","1.0.0")), None)):
            with self.assertRaises(promotion.PromotionPlanError): self.build()

    def test_detects_changed_staged_file(self):
        (self.stage / "component.bin").write_bytes(b"tampered")
        with patch.object(promotion, "load_stage_receipt", return_value=self.receipt), \\
             patch.object(promotion, "_database", return_value=(FakeDB(("VERIFIED","a"*64,"org.alpha.demo","1.0.0")), None)):
            with self.assertRaises(promotion.PromotionPlanError): self.build()

    def test_rejects_existing_immutable_target(self):
        target = self.components / "org/alpha/demo/1.0.0" / self.digest
        target.mkdir(parents=True)
        with patch.object(promotion, "load_stage_receipt", return_value=self.receipt), \\
             patch.object(promotion, "_database", return_value=(FakeDB(("VERIFIED","a"*64,"org.alpha.demo","1.0.0")), None)):
            with self.assertRaises(promotion.PromotionPlanError): self.build()

if __name__ == "__main__": unittest.main()
