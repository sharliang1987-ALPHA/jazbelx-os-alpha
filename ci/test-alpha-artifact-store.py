#!/usr/bin/env python3
"""Tests for content-addressed artifact storage."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
AGENT=ROOT/"alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0,str(AGENT))
from alpha.artifact_store import ArtifactStore, ArtifactStoreError

class ArtifactStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)/"artifacts"
        self.payload=b"wheel-fixture-not-executed"
        self.digest=hashlib.sha256(self.payload).hexdigest()
        self.package=SimpleNamespace(sha256s=(self.digest,))
        self.store=ArtifactStore(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def test_verified_artifact_is_stored_by_content_hash(self):
        result=self.store.put(self.package,io.BytesIO(self.payload))
        self.assertTrue(result.created)
        self.assertEqual(result.sha256,self.digest)
        self.assertEqual((self.root/(self.digest+".whl")).read_bytes(),self.payload)

    def test_same_artifact_is_idempotent(self):
        first=self.store.put(self.package,io.BytesIO(self.payload))
        second=self.store.put(self.package,io.BytesIO(self.payload))
        self.assertTrue(first.created)
        self.assertFalse(second.created)
        self.assertEqual(first.sha256,second.sha256)

    def test_hash_mismatch_is_rejected_and_not_published(self):
        wrong=SimpleNamespace(sha256s=("0"*64,))
        with self.assertRaises(ArtifactStoreError):
            self.store.put(wrong,io.BytesIO(self.payload))
        self.assertEqual(list(self.root.glob("*.whl")),[])

    def test_empty_artifact_is_rejected(self):
        with self.assertRaises(ArtifactStoreError):
            self.store.put(self.package,io.BytesIO(b""))

    def test_verify_detects_corruption(self):
        result=self.store.put(self.package,io.BytesIO(self.payload))
        target=self.root/result.storage_name
        target.write_bytes(b"tampered")
        with self.assertRaises(ArtifactStoreError):
            self.store.verify(self.digest)

    def test_invalid_digest_is_rejected(self):
        with self.assertRaises(ArtifactStoreError):
            self.store.verify("../bad")

if __name__=="__main__":
    unittest.main()
