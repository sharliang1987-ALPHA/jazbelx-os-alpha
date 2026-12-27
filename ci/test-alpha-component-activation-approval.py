#!/usr/bin/env python3
"""Tests for activation-approval intent binding before signature verification."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_activation_approval as approval


class ActivationApprovalBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.intent = {
            "schema_version": 1,
            "status": "ACTIVATION_REVIEW_REQUIRED",
            "transaction_id": "12345678-1234-1234-1234-123456789012",
            "plan_sha256": "a" * 64,
            "component_id": "org.alpha.demo",
            "version": "1.2.3",
            "artifact_sha256": "b" * 64,
            "stored_path": "/var/lib/alpha/components/org/alpha/demo/1.2.3",
            "active_pointer_path": "/var/lib/alpha/active.json",
            "expected_active_generation": 7,
            "expected_active_pointer_sha256": "c" * 64,
            "target_pointer": {
                "schema_version": 1, "component_id": "org.alpha.demo",
                "version": "1.2.3", "artifact_sha256": "b" * 64, "generation": 8,
            },
            "target_pointer_sha256": hashlib.sha256(
                json.dumps({
                    "schema_version": 1, "component_id": "org.alpha.demo",
                    "version": "1.2.3", "artifact_sha256": "b" * 64, "generation": 8,
                }, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "activation_authorization_required": True,
            "activation_performed": False,
            "permissions_granted": False,
            "service_started": False,
            "code_executed": False,
        }
        canonical = json.dumps(self.intent, sort_keys=True, separators=(",", ":")).encode()
        self.intent["activation_intent_sha256"] = hashlib.sha256(canonical).hexdigest()

    def tearDown(self): self.temp.cleanup()

    def approval_record(self):
        return {
            "schema_version": 1, "algorithm": "Ed25519", "decision": "approve",
            "key_id": "activation-key-01", "approval_id": "approval-0001",
            "intent_sha256": "e" * 64,
            "transaction_id": self.intent["transaction_id"],
            "component_id": self.intent["component_id"],
            "version": self.intent["version"],
            "artifact_sha256": self.intent["artifact_sha256"],
            "expected_active_generation": self.intent["expected_active_generation"],
            "expected_active_pointer_sha256": self.intent["expected_active_pointer_sha256"],
            "target_pointer_sha256": self.intent["target_pointer_sha256"],
            "issued_at": 100, "expires_at": 200, "nonce": "nonce-0001",
            "signature_base64": "A" * 88,
        }

    def test_accepts_canonical_intent_digest(self):
        self.assertEqual(approval._intent_digest(self.intent), self.intent["activation_intent_sha256"])

    def test_rejects_modified_intent(self):
        modified = dict(self.intent)
        modified["version"] = "9.9.9"
        with self.assertRaises(approval.ActivationApprovalError):
            approval._intent_digest(modified)

    def test_rejects_activation_intent_with_wrong_target_identity(self):
        modified = dict(self.intent)
        modified["target_pointer"] = dict(self.intent["target_pointer"], version="9.9.9")
        body = dict(modified)
        body.pop("activation_intent_sha256")
        modified["activation_intent_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with self.assertRaises(approval.ActivationApprovalError):
            approval._intent_digest(modified)

    def test_rejects_approval_for_another_intent_before_trust_lookup(self):
        record = self.approval_record()
        approval_path = self.root / "approval.json"
        approval_path.write_text(json.dumps(record))
        trust_path = self.root / "trust.json"
        trust_path.write_text("{}")
        with self.assertRaises(approval.ActivationApprovalError):
            approval.verify_activation_approval(
                self.intent, approval_path, trust_path, now=150)

    def test_rejects_malformed_pointer_hash_in_intent(self):
        modified = dict(self.intent)
        modified["expected_active_pointer_sha256"] = "not-a-hash"
        body = dict(modified)
        body.pop("activation_intent_sha256")
        modified["activation_intent_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with self.assertRaises(approval.ActivationApprovalError):
            approval._intent_digest(modified)



    def signed_fixture(self, *, now=150, usage="component-activation-approval"):
        import base64
        import subprocess
        private = self.root / "private.pem"
        public = self.root / "public.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        der = subprocess.run(["openssl", "pkey", "-pubin", "-in", str(public), "-outform", "DER"],
                             check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
        keys = self.root / "trusted-keys"
        keys.mkdir()
        trusted_key = keys / "activation.pem"
        trusted_key.write_bytes(public.read_bytes())
        trust = self.root / "trust.json"
        trust.write_text(json.dumps({
            "schema_version": 1, "key_directory": str(keys),
            "keys": [{"key_id": "activation-key-01", "status": "trusted",
                      "usage": usage, "public_key_path": str(trusted_key),
                      "sha256_der": hashlib.sha256(der).hexdigest()}],
        }))
        trust.chmod(0o600)
        record = {
            "schema_version": 1, "algorithm": "Ed25519", "decision": "approve",
            "key_id": "activation-key-01", "approval_id": "approval-0001",
            "intent_sha256": self.intent["activation_intent_sha256"],
            "transaction_id": self.intent["transaction_id"],
            "component_id": self.intent["component_id"], "version": self.intent["version"],
            "artifact_sha256": self.intent["artifact_sha256"],
            "expected_active_generation": self.intent["expected_active_generation"],
            "expected_active_pointer_sha256": self.intent["expected_active_pointer_sha256"],
            "target_pointer_sha256": self.intent["target_pointer_sha256"],
            "issued_at": now - 10, "expires_at": now + 60, "nonce": "nonce-0001",
        }
        digest = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":"),
                                           ensure_ascii=False).encode()).hexdigest()
        message = approval.DOMAIN + record["key_id"].encode("ascii") + b"\\n" + digest.encode("ascii") + b"\\n"
        message_path, signature_path = self.root / "message.bin", self.root / "signature.bin"
        message_path.write_bytes(message)
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(private),
                        "-rawin", "-in", str(message_path), "-out", str(signature_path)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        record["signature_base64"] = base64.b64encode(signature_path.read_bytes()).decode("ascii")
        approval_path = self.root / "approval.json"
        approval_path.write_text(json.dumps(record))
        approval_path.chmod(0o600)
        return approval_path, trust

    def test_valid_ed25519_approval_verifies_without_consuming_nonce(self):
        approval_path, trust = self.signed_fixture()
        result = approval.verify_activation_approval(self.intent, approval_path, trust, now=150)
        self.assertEqual(result["status"], "ACTIVATION_APPROVAL_SIGNATURE_VALID")
        self.assertTrue(result["approval_signature_verified"])
        self.assertFalse(result["nonce_consumed"])
        self.assertFalse(result["active_pointer_changed"])

    def test_rejects_wrong_key_usage(self):
        approval_path, trust = self.signed_fixture(usage="component-install-approval")
        with self.assertRaises(approval.ActivationApprovalError):
            approval.verify_activation_approval(self.intent, approval_path, trust, now=150)

    def test_rejects_expired_signed_approval(self):
        approval_path, trust = self.signed_fixture(now=300)
        with self.assertRaises(approval.ActivationApprovalError):
            approval.verify_activation_approval(self.intent, approval_path, trust, now=400)


if __name__ == "__main__":
    unittest.main()
