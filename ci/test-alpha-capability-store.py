#!/usr/bin/env python3
"""Persistence and audit-history tests for the SQLite capability registry."""
from pathlib import Path
import sys
import sqlite3
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.capability_registry import CapabilityState, RegistryError
from alpha.capability_store import PersistentCapabilityRegistry

def manifest(capability_id="workspace.reader"):
    return {"id":capability_id,"name":"Workspace reader","category":"files",
        "version":"1.0.0","description":"Read files inside the workspace.",
        "inputs":{"path":"relative_path"},"effects":["read"],"source_digest":"a"*64}

class PersistentCapabilityStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"capabilities.sqlite3"
        self.store=PersistentCapabilityRegistry(self.db)
        self.addCleanup(self.temp.cleanup)

    def test_proposal_survives_reopen(self):
        self.store.propose(manifest(),raw_size=300)
        reopened=PersistentCapabilityRegistry(self.db)
        item=reopened.get("workspace.reader")
        self.assertEqual(item.state,CapabilityState.PROPOSED)
        self.assertEqual(item.source_digest,"a"*64)

    def test_lifecycle_and_event_history_survive_reopen(self):
        self.store.propose(manifest(),raw_size=300)
        self.store.record_validation("workspace.reader",source_digest="a"*64,
            test_report_digest="b"*64,sandbox_profile="bwrap-v1",sandbox_passed=True)
        self.store.record_review("workspace.reader",reviewer_id="owner-1",review_ref="review-001")
        self.store.mark_available("workspace.reader",permission_ref="broker-ref",runtime_profile="runtime-v1")
        reopened=PersistentCapabilityRegistry(self.db)
        item=reopened.get("workspace.reader")
        self.assertEqual(item.state,CapabilityState.AVAILABLE)
        self.assertEqual(len(reopened.events("workspace.reader")),4)

    def test_source_mismatch_does_not_advance_state(self):
        self.store.propose(manifest(),raw_size=300)
        with self.assertRaises(RegistryError):
            self.store.record_validation("workspace.reader",source_digest="c"*64,
                test_report_digest="b"*64,sandbox_profile="bwrap-v1",sandbox_passed=True)
        self.assertEqual(self.store.get("workspace.reader").state,CapabilityState.PROPOSED)

    def test_duplicate_capability_id_is_rejected(self):
        self.store.propose(manifest(),raw_size=300)
        with self.assertRaises(RegistryError):
            self.store.propose(manifest(),raw_size=300)

    def test_disable_is_persisted(self):
        self.store.propose(manifest(),raw_size=300)
        self.store.disable("workspace.reader")
        reopened=PersistentCapabilityRegistry(self.db)
        self.assertEqual(reopened.get("workspace.reader").state,CapabilityState.DISABLED)

    def test_tampered_lifecycle_state_fails_integrity_check(self):
        self.store.propose(manifest(),raw_size=300)
        connection=sqlite3.connect(self.db)
        try:
            connection.execute("UPDATE capabilities SET manifest_json=replace(manifest_json, \"proposed\", \"available\")")
            connection.commit()
        finally:
            connection.close()
        with self.assertRaises(RegistryError):
            self.store.get("workspace.reader")
    def test_event_limit_is_bounded(self):
        with self.assertRaises(RegistryError):
            self.store.events("workspace.reader",limit=501)

    def test_database_file_is_private(self):
        self.store.propose(manifest(),raw_size=300)
        self.assertEqual(self.db.stat().st_mode & 0o777,0o600)

if __name__=="__main__":
    unittest.main()
