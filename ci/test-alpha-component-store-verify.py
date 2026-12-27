#!/usr/bin/env python3
"""Tests for read-only verification of immutable inactive component storage."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_store as store
import alpha_component_store_verify as verify


class FakeDB:
    def __init__(self, row): self.row = row
    def execute(self, *args):
        class Result:
            def __init__(self, row): self.row = row
            def fetchone(self): return self.row
        return Result(self.row)
    def close(self): pass


class StoreVerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stage = self.root / "stage"
        (self.stage / "payload").mkdir(parents=True)
        self.artifact = b"verified-alpha-component"
        (self.stage / "payload" / "component.bin").write_bytes(self.artifact)
        self.digest = hashlib.sha256(self.artifact).hexdigest()
        self.txid = "12345678-1234-1234-1234-123456789012"
        self.plan_digest = "a" * 64
        self.row = ("VERIFIED", self.plan_digest, "org.alpha.demo", "1.0.0")
        self.inventory = {
            "status": "STAGED_NOT_INSTALLED", "component_id": "org.alpha.demo",
            "version": "1.0.0", "plan_sha256": self.plan_digest,
            "staging_path": str(self.stage), "artifact_sha256": self.digest,
            "permissions_granted": False, "activation_performed": False,
            "install_permitted": False,
            "entries": [{"path": "payload/component.bin", "size": len(self.artifact), "sha256": self.digest}],
        }
        self.receipt = {"staging_path": str(self.stage), "inventory": self.inventory}
        self.components = self.root / "components"
        self.components.mkdir()

    def tearDown(self): self.temp.cleanup()

    def store_it(self):
        with patch.object(store, "load_stage_receipt", return_value=self.receipt), \
             patch.object(store, "_database", return_value=(FakeDB(self.row), None)):
            return store.store_verified_component(
                journal_path=self.root / "journal.db",
                transaction_id=self.txid, components_root=self.components)

    def verify_it(self):
        with patch.object(verify, "_database", return_value=(FakeDB(self.row), None)):
            return verify.verify_stored_component(
                journal_path=self.root / "journal.db",
                transaction_id=self.txid, components_root=self.components)

    def test_store_then_independently_verify(self):
        self.store_it()
        result = self.verify_it()
        self.assertEqual(result["status"], "STORED_INACTIVE_VERIFIED")
        self.assertEqual(result["artifact_sha256"], self.digest)
        self.assertFalse(result["activation_performed"])

    def test_detects_tampered_stored_artifact(self):
        stored = self.store_it()
        artifact = Path(stored["stored_path"]) / "component.bin"
        artifact.chmod(0o600)
        artifact.write_bytes(b"tampered")
        with self.assertRaises(verify.StoreVerificationError):
            self.verify_it()

    def test_rejects_transaction_not_verified(self):
        self.store_it()
        self.row = ("STAGED", self.plan_digest, "org.alpha.demo", "1.0.0")
        with self.assertRaises(verify.StoreVerificationError):
            self.verify_it()

    def test_rejects_missing_store(self):
        with self.assertRaises(verify.StoreVerificationError):
            self.verify_it()


if __name__ == "__main__":
    unittest.main()
