#!/usr/bin/env python3
"""Tests for the ALPHA component preparation orchestrator."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_transaction as transaction


class ComponentTransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stage = self.root / "stage"
        self.stage.mkdir(mode=0o700)
        (self.stage / "payload").mkdir(mode=0o700)
        self.artifact = b"fixture-native-component"
        (self.stage / "payload" / "component.bin").write_bytes(self.artifact)
        (self.stage / "payload" / "component.bin").chmod(0o444)
        self.digest = hashlib.sha256(self.artifact).hexdigest()
        self.inventory = {
            "status": "STAGED_NOT_INSTALLED",
            "staging_path": str(self.stage),
            "entry_count": 1,
            "total_bytes": len(self.artifact),
            "entries": [{
                "path": "payload/component.bin",
                "size": len(self.artifact),
                "sha256": self.digest,
            }],
            "artifact_sha256": self.digest,
            "permissions_granted": False,
            "activation_performed": False,
            "install_permitted": False,
        }
        self.reservation = {
            "transaction_id": "12345678-1234-1234-1234-123456789012",
            "plan_sha256": "a" * 64,
            "approval_id": "approval-1",
        }

    def tearDown(self):
        self.temp.cleanup()

    def run_transaction(self):
        with patch.object(transaction, "reserve_approved_transaction", return_value=self.reservation), \
             patch.object(transaction, "stage_verified_package", return_value=self.inventory), \
             patch.object(transaction, "record_stage_receipt"), \
             patch.object(transaction, "transition_transaction") as transition:
            result = transaction.prepare_component_transaction(
                package_path="unused", plan={}, approval_path="unused",
                trust_store_path="unused", journal_path="unused",
                staging_root=self.root, now=1000)
        return result, transition

    def test_happy_path_reaches_verified_but_not_installed(self):
        result, transition = self.run_transaction()
        self.assertEqual(result["status"], "COMPONENT_PREPARED_NOT_INSTALLED")
        self.assertEqual(result["journal_state"], "VERIFIED")
        self.assertTrue(result["nonce_consumed"])
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["install_permitted"])
        self.assertFalse(result["activation_performed"])
        states = [call.kwargs["target_state"] for call in transition.call_args_list]
        self.assertEqual(states, ["STAGING", "STAGED", "VERIFYING", "VERIFIED"])

    def test_stage_failure_aborts_reserved_transaction(self):
        with patch.object(transaction, "reserve_approved_transaction", return_value=self.reservation), \
             patch.object(transaction, "stage_verified_package", side_effect=transaction.StageError("bad package")), \
             patch.object(transaction, "record_stage_receipt"), \
             patch.object(transaction, "transition_transaction") as transition:
            with self.assertRaises(transaction.TransactionError):
                transaction.prepare_component_transaction(
                    package_path="unused", plan={}, approval_path="unused",
                    trust_store_path="unused", journal_path="unused",
                    staging_root=self.root, now=1000)
        states = [call.kwargs["target_state"] for call in transition.call_args_list]
        self.assertEqual(states, ["STAGING", "ABORTED"])

    def test_post_stage_verification_failure_requires_recovery(self):
        with patch.object(transaction, "reserve_approved_transaction", return_value=self.reservation), \
             patch.object(transaction, "stage_verified_package", return_value=self.inventory), \
             patch.object(transaction, "record_stage_receipt"), \
             patch.object(transaction, "_verify_stage_inventory", side_effect=transaction.TransactionError("tampered")), \
             patch.object(transaction, "transition_transaction") as transition:
            with self.assertRaises(transaction.TransactionError):
                transaction.prepare_component_transaction(
                    package_path="unused", plan={}, approval_path="unused",
                    trust_store_path="unused", journal_path="unused",
                    staging_root=self.root, now=1000)
        states = [call.kwargs["target_state"] for call in transition.call_args_list]
        self.assertEqual(states, ["STAGING", "STAGED", "VERIFYING", "RECOVERY_REQUIRED"])

    def test_modified_staged_file_is_detected(self):
        (self.stage / "payload" / "component.bin").chmod(0o600)
        (self.stage / "payload" / "component.bin").write_bytes(b"modified")
        with self.assertRaises(transaction.TransactionError):
            transaction._verify_stage_inventory(self.inventory)

    def test_symlink_in_staged_path_is_detected(self):
        outside = self.root / "outside.bin"
        outside.write_bytes(self.artifact)
        target = self.stage / "payload" / "component.bin"
        target.unlink()
        target.symlink_to(outside)
        with self.assertRaises(transaction.TransactionError):
            transaction._verify_stage_inventory(self.inventory)


if __name__ == "__main__":
    unittest.main()
