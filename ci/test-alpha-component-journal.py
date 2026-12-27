#!/usr/bin/env python3
"""Tests for durable approval reservation and transaction recovery journal."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_journal as journal


class ComponentJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.db = self.base / "component-journal.sqlite3"
        self.plan = {
            "schema_version": 1,
            "status": "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW",
            "component_id": "org.jazbelx.example",
            "version": "1.2.3",
            "permissions_requested": [],
            "permissions_granted": False,
            "install_permitted": False,
        }
        canonical = json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode()
        self.plan["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
        self.approval_path = self.base / "approval.json"
        self.approval_path.write_text("{}")
        self.trust = self.base / "trust.json"
        self.trust.write_text("{}")
        self.verified = {
            "status": "APPROVAL_SIGNATURE_VALID",
            "approval_id": "approval-unique-01",
            "plan_sha256": self.plan["plan_sha256"],
            "nonce": "nonce-unique-01",
            "approval_signature_verified": True,
            "nonce_consumed": False,
            "permissions_granted": False,
            "install_permitted": False,
        }

    def tearDown(self):
        self.temp.cleanup()

    def reserve(self):
        with patch.object(journal, "verify_component_approval", return_value=self.verified):
            return journal.reserve_approved_transaction(
                plan=self.plan, approval_path=self.approval_path,
                trust_store_path=self.trust, journal_path=self.db, now=1000)

    def test_reservation_consumes_nonce_atomically_without_granting_permissions(self):
        result = self.reserve()
        self.assertEqual(result["status"], "APPROVAL_RESERVED")
        self.assertTrue(result["nonce_consumed"])
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["install_permitted"])
        self.assertFalse(result["filesystem_modified"])
        pending = journal.inspect_recovery(journal_path=self.db)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["state"], "APPROVED_RESERVED")

    def test_replay_of_same_nonce_is_rejected(self):
        self.reserve()
        with self.assertRaises(journal.JournalError):
            self.reserve()

    def test_state_transition_is_checked_and_durable(self):
        result = self.reserve()
        txn = result["transaction_id"]
        changed = journal.transition_transaction(
            journal_path=self.db, transaction_id=txn, target_state="STAGING", now=1001)
        self.assertEqual(changed["previous_state"], "APPROVED_RESERVED")
        self.assertEqual(changed["state"], "STAGING")
        with self.assertRaises(journal.JournalError):
            journal.transition_transaction(
                journal_path=self.db, transaction_id=txn, target_state="VERIFIED", now=1002)
        self.assertEqual(journal.inspect_recovery(journal_path=self.db)[0]["state"], "STAGING")

    def test_activation_pending_cannot_claim_rollback_completed(self):
        result = self.reserve()
        txn = result["transaction_id"]
        for state in ("STAGING", "STAGED", "VERIFYING", "VERIFIED", "ACTIVATION_PENDING", "ROLLBACK_REQUIRED"):
            journal.transition_transaction(
                journal_path=self.db, transaction_id=txn, target_state=state, now=1001)
        with self.assertRaises(journal.JournalError):
            journal.transition_transaction(
                journal_path=self.db, transaction_id=txn, target_state="ROLLED_BACK", now=1002)

    def test_rejects_symlink_journal_path(self):
        alias = self.base / "alias.sqlite3"
        alias.symlink_to(self.db)
        with self.assertRaises(journal.JournalError):
            journal.inspect_recovery(journal_path=alias)

    def test_rejects_modified_plan_before_reservation(self):
        changed = dict(self.plan)
        changed["version"] = "9.9.9"
        with patch.object(journal, "verify_component_approval", return_value=self.verified):
            with self.assertRaises(journal.JournalError):
                journal.reserve_approved_transaction(
                    plan=changed, approval_path=self.approval_path,
                    trust_store_path=self.trust, journal_path=self.db, now=1000)
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
