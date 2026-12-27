#!/usr/bin/env python3
"""Filesystem/SQLite recovery tests for the active-pointer switch."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_activation_switch as switch
from alpha_component_journal import _database


class ActivationSwitchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.pointer_dir = self.root / "active"
        self.pointer_dir.mkdir(mode=0o700)
        self.pointer = self.pointer_dir / "component.json"
        self.db_path = self.root / "journal.sqlite"
        self.components = self.root / "components"
        self.components.mkdir(mode=0o700)
        self.target = {
            "schema_version": 1, "component_id": "org.alpha.demo",
            "version": "1.0.0", "artifact_sha256": "a" * 64, "generation": 1,
        }
        self.target_raw = json.dumps(self.target, sort_keys=True, separators=(",", ":")).encode()
        self.target_digest = hashlib.sha256(self.target_raw).hexdigest()
        db, _ = _database(self.db_path)
        db.execute(
            """INSERT INTO transactions
            (transaction_id,plan_sha256,component_id,version,approval_id,nonce,state,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            ("tx-0001", "b"*64, "org.alpha.demo", "1.0.0",
             "install-approval", "install-nonce", "ACTIVATION_PENDING", 1, 1))
        db.execute("""CREATE TABLE activation_operations (
            operation_id TEXT PRIMARY KEY, transaction_id TEXT NOT NULL UNIQUE,
            nonce TEXT NOT NULL UNIQUE, intent_sha256 TEXT NOT NULL UNIQUE,
            component_id TEXT NOT NULL, version TEXT NOT NULL, artifact_sha256 TEXT NOT NULL,
            pointer_path TEXT NOT NULL, expected_generation INTEGER NOT NULL,
            expected_pointer_sha256 TEXT, target_pointer_json TEXT NOT NULL,
            target_pointer_sha256 TEXT NOT NULL, approval_expires_at INTEGER NOT NULL,
            state TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""")
        db.execute("""INSERT INTO activation_operations VALUES
            (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            ("activation-01", "tx-0001", "nonce-01", "c"*64, "org.alpha.demo",
             "1.0.0", "a"*64, str(self.pointer), 0, None,
             self.target_raw.decode(), self.target_digest, 1000, "PREPARED", 1, 1))
        db.close()

    def tearDown(self):
        self.temp.cleanup()

    def run_switch(self, now=10):
        with patch.object(switch, "_verify_stored_artifact", return_value=self.components / "dummy"):
            return switch.switch_active_component(
                operation_id="activation-01", journal_path=self.db_path,
                components_root=self.components, now=now)

    def test_switches_pointer_and_records_pointer_switched(self):
        result = self.run_switch()
        self.assertEqual(result["status"], "POINTER_SWITCHED")
        self.assertEqual(self.pointer.read_bytes(), self.target_raw)
        db = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(db.execute("SELECT state FROM activation_operations").fetchone()[0],
                             "POINTER_SWITCHED")
        finally:
            db.close()

    def test_reconciles_crash_after_pointer_replace_before_journal_commit(self):
        self.pointer.write_bytes(self.target_raw)
        result = self.run_switch()
        self.assertEqual(result["status"], "POINTER_SWITCHED_RECONCILED")
        self.assertEqual(self.pointer.read_bytes(), self.target_raw)

    def test_compare_and_swap_conflict_does_not_overwrite_pointer(self):
        foreign = b'{"foreign":true}'
        self.pointer.write_bytes(foreign)
        with self.assertRaises(switch.ActivationSwitchError):
            self.run_switch()
        self.assertEqual(self.pointer.read_bytes(), foreign)
        db = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(db.execute("SELECT state FROM activation_operations").fetchone()[0],
                             "RECOVERY_REQUIRED")
        finally:
            db.close()

    def test_rejects_tampered_persisted_target(self):
        db = sqlite3.connect(self.db_path)
        db.execute("UPDATE activation_operations SET target_pointer_json=?",
                   (json.dumps(dict(self.target, version="9.9.9")),))
        db.commit()
        db.close()
        with self.assertRaises(switch.ActivationSwitchError):
            self.run_switch()
        self.assertFalse(self.pointer.exists())

    def test_rejects_expired_prepared_approval(self):
        with self.assertRaises(switch.ActivationSwitchError):
            self.run_switch(now=1000)
        self.assertFalse(self.pointer.exists())


if __name__ == "__main__":
    unittest.main()
