#!/usr/bin/env python3
"""Tests for inactive immutable component storage."""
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


class FakeDB:
    def __init__(self, row): self.row = row
    def execute(self, *args):
        class Result:
            def __init__(self, row): self.row = row
            def fetchone(self): return self.row
        return Result(self.row)
    def close(self): pass


class ComponentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stage = self.root / "stage"
        (self.stage / "payload").mkdir(parents=True)
        self.artifact = b"native-alpha-component-fixture"
        (self.stage / "payload" / "component.bin").write_bytes(self.artifact)
        self.digest = hashlib.sha256(self.artifact).hexdigest()
        self.txid = "12345678-1234-1234-1234-123456789012"
        self.inventory = {
            "status": "STAGED_NOT_INSTALLED", "component_id": "org.alpha.demo",
            "version": "1.0.0", "plan_sha256": "a"*64,
            "staging_path": str(self.stage), "artifact_sha256": self.digest,
            "entries": [{
                "path": "payload/component.bin",
                "size": len(self.artifact),
                "sha256": self.digest,
            }],
            "permissions_granted": False, "activation_performed": False,
            "install_permitted": False,
        }
        self.receipt = {"staging_path": str(self.stage), "inventory": self.inventory}

    def tearDown(self): self.temp.cleanup()

    def run_store(self, state="VERIFIED"):
        components = self.root / "components"
        components.mkdir(exist_ok=True)
        with patch.object(store, "load_stage_receipt", return_value=self.receipt), \
             patch.object(store, "_database", return_value=(FakeDB((state, "a"*64, "org.alpha.demo", "1.0.0")), None)):
            return store.store_verified_component(
                journal_path=self.root / "journal.sqlite3",
                transaction_id=self.txid, components_root=components)

    def test_stores_verified_artifact_inactive(self):
        result = self.run_store()
        stored = Path(result["stored_path"]) / "component.bin"
        self.assertEqual(stored.read_bytes(), self.artifact)
        self.assertEqual(result["status"], "STORED_INACTIVE")
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["activation_performed"])

    def test_rejects_non_verified_transaction(self):
        with self.assertRaises(store.ComponentStoreError):
            self.run_store(state="STAGED")

    def test_detects_changed_staged_artifact(self):
        (self.stage / "payload" / "component.bin").write_bytes(b"tampered")
        with self.assertRaises(store.ComponentStoreError):
            self.run_store()

    def test_refuses_existing_immutable_version(self):
        components = self.root / "components"
        target = components / "org/alpha/demo/1.0.0" / self.digest
        target.mkdir(parents=True)
        with self.assertRaises(store.ComponentStoreError):
            self.run_store()


if __name__ == "__main__":
    unittest.main()
