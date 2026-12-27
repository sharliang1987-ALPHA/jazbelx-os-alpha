#!/usr/bin/env python3
"""SQLite atomic-reservation tests; signature verification is isolated/mocked."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_activation_commit as commit
from alpha_component_journal import _database


class ActivationCommitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "journal.sqlite"
        db, _ = _database(self.db_path)
        db.execute(
            """INSERT INTO transactions
            (transaction_id,plan_sha256,component_id,version,approval_id,nonce,state,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            ("tx-0001", "a"*64, "org.alpha.demo", "1.0.0",
             "install-approval", "install-nonce", "VERIFIED", 10, 10))
        db.close()
        target = {
            "schema_version": 1, "component_id": "org.alpha.demo",
            "version": "1.0.0", "artifact_sha256": "b"*64, "generation": 1,
        }
        target_digest = hashlib.sha256(
            json.dumps(target, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        self.intent = {
            "transaction_id": "tx-0001", "plan_sha256": "a"*64,
            "component_id": "org.alpha.demo", "version": "1.0.0",
            "artifact_sha256": "b"*64, "active_pointer_path": str(self.root / "active.json"),
            "activation_intent_sha256": "c"*64,
            "expected_active_generation": 0, "expected_active_pointer_sha256": None,
            "target_pointer": target, "target_pointer_sha256": target_digest,
        }
        self.verified = {
            "approval_signature_verified": True, "nonce_consumed": False,
            "intent_sha256": "c"*64, "approval_id": "activation-approval-01",
            "nonce": "activation-nonce-01", "expires_at": 1000,
        }
        self.approval = self.root / "approval.json"
        self.approval.write_text("{}")
        self.trust = self.root / "trust.json"
        self.trust.write_text("{}")

    def tearDown(self):
        self.temp.cleanup()

    def reserve(self, now=100):
        with patch.object(commit, "verify_activation_approval", return_value=self.verified):
            return commit.reserve_activation_operation(
                intent=self.intent, approval_path=self.approval,
                trust_store_path=self.trust, journal_path=self.db_path, now=now)

    def test_consumes_activation_nonce_and_persists_pending_operation_atomically(self):
        result = self.reserve()
        self.assertEqual(result["status"], "ACTIVATION_PREPARED")
        self.assertTrue(result["nonce_consumed"])
        self.assertFalse(result["active_pointer_changed"])
        db = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(db.execute(
                "SELECT state FROM transactions WHERE transaction_id='tx-0001'").fetchone()[0],
                "ACTIVATION_PENDING")
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM consumed_activation_approvals").fetchone()[0], 1)
            self.assertEqual(db.execute(
                "SELECT state FROM activation_operations").fetchone()[0], "PREPARED")
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM consumed_approvals").fetchone()[0], 0)
        finally:
            db.close()

    def test_rejects_replay_without_second_operation(self):
        self.reserve()
        with self.assertRaises(commit.ActivationCommitError):
            self.reserve()
        db = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM activation_operations").fetchone()[0], 1)
        finally:
            db.close()

    def test_rejects_expired_approval_before_database_mutation(self):
        with self.assertRaises(commit.ActivationCommitError):
            self.reserve(now=1000)
        db = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(db.execute(
                "SELECT state FROM transactions WHERE transaction_id='tx-0001'").fetchone()[0],
                "VERIFIED")
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='activation_operations'").fetchone())
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='consumed_activation_approvals'").fetchone())
        finally:
            db.close()

    def test_rejects_transaction_not_verified(self):
        db = sqlite3.connect(self.db_path)
        db.execute("UPDATE transactions SET state='STAGING' WHERE transaction_id='tx-0001'")
        db.commit()
        db.close()
        with self.assertRaises(commit.ActivationCommitError):
            self.reserve()

    def test_inspection_reports_prepared_operation(self):
        self.reserve()
        pending = commit.inspect_activation_operations(journal_path=self.db_path)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["state"], "PREPARED")


if __name__ == "__main__":
    unittest.main()
