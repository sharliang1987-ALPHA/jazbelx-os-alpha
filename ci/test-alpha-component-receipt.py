#!/usr/bin/env python3
"""Tests for durable staging receipts and recovery inspection."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_journal as journal

class StagingReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "journal.sqlite3"
        db, _ = journal._database(self.db)
        db.execute("""INSERT INTO transactions
            (transaction_id,plan_sha256,component_id,version,approval_id,nonce,state,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            ("12345678-1234-1234-1234-123456789012","a"*64,"org.alpha.test","1.0.0","approval-1","nonce-1","STAGING",1,1))
        db.close()
        self.stage = self.root / ".alpha-stage-12345678-1234-1234-1234-123456789012"
        self.stage.mkdir()
        self.inventory = {
            "schema_version": 1, "status": "STAGED_NOT_INSTALLED",
            "component_id": "org.alpha.test", "version": "1.0.0",
            "package_sha256": "b"*64, "plan_sha256": "a"*64,
            "staging_path": str(self.stage), "entry_count": 1, "total_bytes": 3,
            "entries": [{"path":"payload.bin","size":3,"sha256":hashlib.sha256(b"abc").hexdigest()}],
            "artifact_sha256": hashlib.sha256(b"abc").hexdigest(),
            "filesystem_modified": True, "permissions_granted": False,
            "activation_performed": False, "install_permitted": False,
        }
        raw = json.dumps(self.inventory, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        self.inventory["inventory_sha256"] = hashlib.sha256(raw.encode()).hexdigest()

    def tearDown(self):
        self.temp.cleanup()

    def test_receipt_persists_and_round_trips(self):
        journal.record_stage_receipt(journal_path=self.db, transaction_id="12345678-1234-1234-1234-123456789012", plan_sha256="a"*64, inventory=self.inventory, now=10)
        result = journal.load_stage_receipt(journal_path=self.db, transaction_id="12345678-1234-1234-1234-123456789012")
        self.assertEqual(result["inventory"], self.inventory)
        self.assertTrue(result["inventory_sha256"])

    def test_receipt_rejects_changed_inventory_digest(self):
        self.inventory["total_bytes"] = 999
        with self.assertRaises(journal.JournalError):
            journal.record_stage_receipt(journal_path=self.db, transaction_id="12345678-1234-1234-1234-123456789012", plan_sha256="a"*64, inventory=self.inventory, now=10)

    def test_recovery_inspection_includes_receipt(self):
        journal.record_stage_receipt(journal_path=self.db, transaction_id="12345678-1234-1234-1234-123456789012", plan_sha256="a"*64, inventory=self.inventory, now=10)
        result = journal.inspect_transaction_recovery(journal_path=self.db)
        self.assertEqual(result[0]["recovery_hint"], "VERIFY_PERSISTED_STAGING")
        self.assertIsNotNone(result[0]["staging_receipt"])

    def test_duplicate_receipt_is_rejected(self):
        kwargs = dict(journal_path=self.db, transaction_id="12345678-1234-1234-1234-123456789012", plan_sha256="a"*64, inventory=self.inventory, now=10)
        journal.record_stage_receipt(**kwargs)
        with self.assertRaises(journal.JournalError):
            journal.record_stage_receipt(**kwargs)

if __name__ == "__main__":
    unittest.main()
