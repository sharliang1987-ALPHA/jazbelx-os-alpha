from __future__ import annotations
import base64
import copy
import json
import unittest

from alpha_build_engine.execution_admission import (
    AdmissionError, DOMAIN, verify_admission_envelope,
)


class AcceptingGuardian:
    def __init__(self, accepted: bool = True):
        self.accepted = accepted
        self.calls = []

    def verify_guardian_signature(self, authority_id, key_id, algorithm, message, signature):
        self.calls.append((authority_id, key_id, algorithm, message, signature))
        return self.accepted


def fixture():
    return {
        "schema_version": 1, "decision": "admit", "admission_id": "adm-001",
        "request_sha256": "a" * 64, "policy_revision": "guardian-policy-v1",
        "authority": {"authority_id": "guardian", "key_id": "owner-root-01", "algorithm": "Ed25519"},
        "issued_at": 1000, "expires_at": 1100, "nonce": "b" * 64,
        "runtime": {"binary_sha256": "c" * 64, "protocol_version": 1,
                    "isolation_profile_id": "linux-build-v1", "evidence_sha256": "d" * 64},
        "toolchain": {"name": "rust", "version": "stable-1",
                      "target_triple": "x86_64-unknown-linux-gnu",
                      "executable_sha256": "e" * 64, "sysroot_sha256": "f" * 64,
                      "archive_sha256": "1" * 64},
        "resources": {"cpu_quota_micros": 100000, "memory_max_bytes": 1073741824,
                      "pids_max": 64, "wall_time_seconds": 600, "workspace_max_bytes": 1073741824},
        "workspace": {"workspace_id": "ws-001", "source_sha256": "2" * 64,
                      "output_policy_id": "rlib-only-v1"},
        "network": {"enabled": False, "egress_profile": "none"},
        "capabilities": ["build.compile"],
        "artifact_policy": {"max_artifact_bytes": 268435456, "max_files": 16,
                            "allowed_relative_paths": ["out/component.rlib"]},
        "signature_base64": base64.b64encode(bytes(64)).decode("ascii"),
    }


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class ExecutionAdmissionTests(unittest.TestCase):
    def bindings(self, value):
        paths = (
            "request_sha256", "policy_revision",
            "runtime.binary_sha256", "runtime.protocol_version",
            "runtime.isolation_profile_id", "runtime.evidence_sha256",
            "toolchain.name", "toolchain.version", "toolchain.target_triple",
            "toolchain.executable_sha256", "toolchain.sysroot_sha256", "toolchain.archive_sha256",
            "resources.cpu_quota_micros", "resources.memory_max_bytes", "resources.pids_max",
            "resources.wall_time_seconds", "resources.workspace_max_bytes",
            "workspace.workspace_id", "workspace.source_sha256", "workspace.output_policy_id",
            "network.enabled", "network.egress_profile", "capabilities",
            "artifact_policy.max_artifact_bytes", "artifact_policy.max_files",
            "artifact_policy.allowed_relative_paths",
        )
        result = {}
        for path in paths:
            current = value
            for part in path.split("."):
                current = current[part]
            result[path] = current
        return result

    def verify(self, value=None, provider=None, expected=None, now=1050):
        value = fixture() if value is None else value
        return verify_admission_envelope(
            encode(value), expected_bindings=self.bindings(fixture()) if expected is None else expected,
            now_unix=now, trust_provider=provider,
        )

    def test_valid_signature_candidate_is_not_execution_authority(self):
        provider = AcceptingGuardian()
        result = self.verify(provider=provider)
        self.assertTrue(result.signature_verified)
        self.assertFalse(result.nonce_consumed)
        self.assertFalse(result.execution_authorized)
        self.assertEqual(result.nonce, "b" * 64)
        self.assertEqual(provider.calls[0][3][:len(DOMAIN)], DOMAIN)

    def test_missing_trust_provider_fails_closed(self):
        with self.assertRaises(AdmissionError):
            self.verify(provider=None)

    def test_rejected_or_unavailable_provider_fails_closed(self):
        with self.assertRaises(AdmissionError):
            self.verify(provider=AcceptingGuardian(False))

        class Broken:
            def verify_guardian_signature(self, *args):
                raise RuntimeError("crypto backend unavailable")
        with self.assertRaises(AdmissionError):
            self.verify(provider=Broken())

    def test_rejects_duplicate_json_keys_at_any_depth(self):
        raw = encode(fixture()).replace(b'"authority":{', b'"authority":{"key_id":"attacker",')
        with self.assertRaises(AdmissionError):
            verify_admission_envelope(raw, expected_bindings={}, now_unix=1050,
                                      trust_provider=AcceptingGuardian())

    def test_rejects_unknown_or_missing_fields(self):
        value = fixture()
        value["unexpected"] = True
        with self.assertRaises(AdmissionError):
            self.verify(value, AcceptingGuardian())
        value = fixture()
        del value["workspace"]
        with self.assertRaises(AdmissionError):
            self.verify(value, AcceptingGuardian())

    def test_rejects_expired_future_and_overlong_admissions(self):
        for issued, expires, now in ((900, 1000, 1000), (1100, 1200, 1050), (1000, 1301, 1050)):
            value = fixture()
            value["issued_at"], value["expires_at"] = issued, expires
            with self.subTest(issued=issued, expires=expires):
                with self.assertRaises(AdmissionError):
                    self.verify(value, AcceptingGuardian(), now=now)

    def test_rejects_mismatched_live_bindings(self):
        value = fixture()
        expected = self.bindings(value)
        expected["request_sha256"] = "9" * 64
        with self.assertRaises(AdmissionError):
            self.verify(provider=AcceptingGuardian(), expected=expected)

    def test_rejects_network_enablement_and_unsafe_artifact_paths(self):
        value = fixture()
        value["network"]["enabled"] = True
        with self.assertRaises(AdmissionError):
            self.verify(value, AcceptingGuardian())
        value = fixture()
        value["artifact_policy"]["allowed_relative_paths"] = ["../escape"]
        with self.assertRaises(AdmissionError):
            self.verify(value, AcceptingGuardian())

    def test_rejects_invalid_signature_encoding(self):
        value = fixture()
        value["signature_base64"] = "short"
        with self.assertRaises(AdmissionError):
            self.verify(value, AcceptingGuardian())

    def test_rejects_untrusted_clock_and_oversized_envelope(self):
        with self.assertRaises(AdmissionError):
            self.verify(provider=AcceptingGuardian(), now=0)
        with self.assertRaises(AdmissionError):
            verify_admission_envelope(b" " * 65537, expected_bindings={},
                                      now_unix=1050, trust_provider=AcceptingGuardian())


if __name__ == "__main__":
    unittest.main()
