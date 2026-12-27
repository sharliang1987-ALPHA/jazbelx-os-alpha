#!/usr/bin/env python3
"""Tests for plan-bound component approval verification."""
import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_approval as approval


class ComponentApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.key_dir = self.base / "keys"
        self.key_dir.mkdir()
        self.key = self.key_dir / "approval.pub"
        self.key.write_bytes(b"test public key placeholder")
        self.trust = self.base / "trust.json"
        self.trust.write_text(json.dumps({
            "schema_version": 1,
            "key_directory": str(self.key_dir),
            "keys": [{
                "key_id": "admin-approval",
                "status": "trusted",
                "usage": "component-approval",
                "public_key_path": str(self.key),
                "sha256_der": "d" * 64,
            }],
        }), encoding="utf-8")
        os.chmod(self.trust, 0o600)
        self.plan = {
            "schema_version": 1,
            "status": "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW",
            "component_id": "org.jazbelx.example",
            "version": "1.2.3",
            "permissions_requested": ["filesystem.read.workspace"],
            "filesystem_modified": False,
            "install_permitted": False,
        }
        canonical = json.dumps(self.plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.plan["plan_sha256"] = hashlib.sha256(canonical).hexdigest()
        self.approval = {
            "schema_version": 1,
            "algorithm": "Ed25519",
            "decision": "approve",
            "key_id": "admin-approval",
            "approval_id": "approval-2026-0001",
            "plan_sha256": self.plan["plan_sha256"],
            "component_id": self.plan["component_id"],
            "version": self.plan["version"],
            "capabilities": ["filesystem.read.workspace"],
            "issued_at": 1000,
            "expires_at": 1100,
            "nonce": "nonce-unique-0001",
            "signature_base64": base64.b64encode(b"x" * 64).decode("ascii"),
        }
        self.approval_path = self.base / "approval.json"
        self.write_approval()

    def tearDown(self):
        self.temp.cleanup()

    def write_approval(self):
        self.approval_path.write_text(json.dumps(self.approval), encoding="utf-8")
        os.chmod(self.approval_path, 0o600)

    def mocked_crypto(self):
        return patch.object(approval, "_fingerprint", return_value="d" * 64), \
               patch.object(approval, "_openssl", return_value=b"verified")

    def test_accepts_valid_plan_bound_approval_without_granting(self):
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl:
            result = approval.verify_component_approval(
                self.plan, self.approval_path, self.trust, now=1050)
        self.assertEqual(result["status"], "APPROVAL_SIGNATURE_VALID")
        self.assertTrue(result["approval_signature_verified"])
        self.assertFalse(result["nonce_consumed"])
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["install_permitted"])

    def test_rejects_modified_plan_digest(self):
        changed = dict(self.plan)
        changed["destination"] = "/different/location"
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl, self.assertRaises(approval.ApprovalError):
            approval.verify_component_approval(changed, self.approval_path, self.trust, now=1050)

    def test_rejects_approval_for_another_plan(self):
        self.approval["plan_sha256"] = "e" * 64
        self.write_approval()
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl, self.assertRaises(approval.ApprovalError):
            approval.verify_component_approval(self.plan, self.approval_path, self.trust, now=1050)

    def test_rejects_expired_approval(self):
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl, self.assertRaises(approval.ApprovalError):
            approval.verify_component_approval(self.plan, self.approval_path, self.trust, now=1200)

    def test_rejects_capability_not_requested_by_component(self):
        self.approval["capabilities"] = ["filesystem.read.workspace", "system.service.manage"]
        self.approval["capabilities"].sort()
        self.write_approval()
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl, self.assertRaises(approval.ApprovalError):
            approval.verify_component_approval(self.plan, self.approval_path, self.trust, now=1050)

    def test_rejects_key_not_trusted_for_component_approval(self):
        trust = json.loads(self.trust.read_text(encoding="utf-8"))
        trust["keys"][0]["usage"] = "package-release"
        self.trust.write_text(json.dumps(trust), encoding="utf-8")
        os.chmod(self.trust, 0o600)
        fingerprint, openssl = self.mocked_crypto()
        with fingerprint, openssl, self.assertRaises(approval.ApprovalError):
            approval.verify_component_approval(self.plan, self.approval_path, self.trust, now=1050)


if __name__ == "__main__":
    unittest.main()
