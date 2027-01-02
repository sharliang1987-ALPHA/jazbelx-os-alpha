from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_execution_evidence_registry import (
    ExecutionEvidenceError,
    create_unverified_execution_claim,
    register_unverified_execution_claim,
    list_execution_claims,
    validate_execution_claim_bindings,
)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def receipt():
    d = "a" * 64
    return {
        "schema_version": 1,
        "receipt_type": "alpha-test-execution-receipt-claim",
        "execution_id": "exec-0001",
        "execution_request_sha256": d,
        "component_id": "org.jazbelx.example",
        "component_version": "0.1.0",
        "component_source_sha256": d,
        "generation_manifest_sha256": d,
        "acceptance_plan_sha256": d,
        "validated_design_sha256": d,
        "runner_id": "runner-claim-v1",
        "runtime_id": "runtime-claim-v1",
        "isolation_profile_id": "isolation-claim-v1",
        "observed_at_utc": "2030-01-01T00:00:00Z",
        "duration_ms": 15,
        "exit_code": 0,
        "case_results": [{
            "test_case_id": "AT-001",
            "status": "passed",
            "duration_ms": 10,
            "diagnostic_sha256": d,
        }],
        "stdout_sha256": d,
        "stderr_sha256": d,
        "artifact_sha256": [d],
    }


def seal(document, field):
    payload = dict(document)
    payload[field] = digest(payload)
    return payload


def bound_documents():
    source_request_sha = "b" * 64
    component = {"component_id": "org.jazbelx.example", "version": "0.1.0", "source_sha256": "a" * 64}
    manifest = seal({
        "manifest": "alpha-component-generation-provenance",
        "component_id": component["component_id"],
        "source_request_sha256": source_request_sha,
    }, "manifest_sha256")
    plan = seal({
        "artifact": "alpha-acceptance-test-design-plan",
        "component_id": component["component_id"],
        "source_request_sha256": source_request_sha,
        "cases": [{"test_case_id": "AT-001"}],
    }, "plan_sha256")
    design = seal({
        "artifact": "alpha-validated-test-design",
        "source_plan_sha256": plan["plan_sha256"],
        "cases": [{"test_case_id": "AT-001"}],
    }, "design_sha256")
    request = seal({
        "schema_version": 1,
        "artifact": "alpha-test-execution-request",
        "component": component,
        "acceptance_plan_sha256": plan["plan_sha256"],
        "validated_design_sha256": design["design_sha256"],
        "test_case_ids": ["AT-001"],
        "runtime_profile_id": "runtime-claim-v1",
        "test_runner_id": "runner-claim-v1",
        "isolation_profile_id": "isolation-claim-v1",
        "resource_limits": {
            "timeout_seconds": 120,
            "memory_limit_bytes": 268435456,
            "output_limit_bytes": 1048576,
        },
        "policy": {
            "network_enabled": False,
            "host_fallback_allowed": False,
            "test_code_execution_permitted": False,
            "process_spawn_permitted": False,
            "execution_authorized": False,
            "execution_performed": False,
            "results_claimed": False,
            "coverage_claimed": False,
        },
        "readiness": {
            "design_validated": True,
            "component_snapshot_bound": True,
            "runtime_profile_verified": False,
            "test_runner_verified": False,
            "isolation_profile_verified": False,
            "guardian_admission_verified": False,
            "execution_status": "BLOCKED_PENDING_TRUSTED_RUNTIME_AND_GUARDIAN_ADMISSION",
        },
    }, "request_sha256")
    claim = receipt()
    claim.update({
        "execution_request_sha256": request["request_sha256"],
        "component_id": component["component_id"],
        "component_version": component["version"],
        "component_source_sha256": component["source_sha256"],
        "generation_manifest_sha256": manifest["manifest_sha256"],
        "acceptance_plan_sha256": plan["plan_sha256"],
        "validated_design_sha256": design["design_sha256"],
    })
    return claim, request, manifest, plan, design


class ExecutionEvidenceRegistryTests(unittest.TestCase):
    def test_claim_is_always_unverified(self):
        record = create_unverified_execution_claim(receipt())
        self.assertEqual(record["evidence_status"], "unverified_execution_claim")
        self.assertTrue(record["execution_claimed"])
        for field in (
            "runner_identity_verified", "runtime_attestation_verified", "isolation_attested",
            "guardian_admission_verified", "results_verified", "coverage_established",
        ):
            self.assertFalse(record[field])
        self.assertEqual(record["approval_status"], "not_approved")

    def test_rejects_unknown_fields(self):
        bad = {**receipt(), "guardian_approved": True}
        with self.assertRaises(ExecutionEvidenceError):
            create_unverified_execution_claim(bad)

    def test_rejects_duplicate_case_ids(self):
        bad = receipt()
        bad["case_results"] = [bad["case_results"][0], dict(bad["case_results"][0])]
        with self.assertRaises(ExecutionEvidenceError):
            create_unverified_execution_claim(bad)

    def test_rejects_invalid_digest(self):
        bad = receipt()
        bad["stdout_sha256"] = "not-a-digest"
        with self.assertRaises(ExecutionEvidenceError):
            create_unverified_execution_claim(bad)

    def test_claim_binds_to_exact_request_and_artifacts_without_trust_upgrade(self):
        claim, request, manifest, plan, design = bound_documents()
        record = validate_execution_claim_bindings(
            claim, execution_request=request, generation_manifest=manifest,
            acceptance_plan=plan, validated_design=design,
        )
        self.assertEqual(record["evidence_status"], "unverified_execution_claim")
        self.assertFalse(record["results_verified"])
        self.assertFalse(record["guardian_admission_verified"])

    def test_claim_rejects_request_digest_mismatch(self):
        claim, request, manifest, plan, design = bound_documents()
        claim["execution_request_sha256"] = "c" * 64
        with self.assertRaises(ExecutionEvidenceError):
            validate_execution_claim_bindings(
                claim, execution_request=request, generation_manifest=manifest,
                acceptance_plan=plan, validated_design=design,
            )

    def test_claim_rejects_request_that_claims_execution_authorization(self):
        claim, request, manifest, plan, design = bound_documents()
        request["policy"]["execution_authorized"] = True
        request["request_sha256"] = digest({k: v for k, v in request.items() if k != "request_sha256"})
        with self.assertRaises(ExecutionEvidenceError):
            validate_execution_claim_bindings(
                claim, execution_request=request, generation_manifest=manifest,
                acceptance_plan=plan, validated_design=design,
            )

    def test_claim_rejects_runner_profile_mismatch(self):
        claim, request, manifest, plan, design = bound_documents()
        claim["runner_id"] = "different-runner"
        with self.assertRaises(ExecutionEvidenceError):
            validate_execution_claim_bindings(
                claim, execution_request=request, generation_manifest=manifest,
                acceptance_plan=plan, validated_design=design,
            )

    def test_claim_rejects_case_set_mismatch(self):
        claim, request, manifest, plan, design = bound_documents()
        claim["case_results"][0]["test_case_id"] = "AT-999"
        with self.assertRaises(ExecutionEvidenceError):
            validate_execution_claim_bindings(
                claim, execution_request=request, generation_manifest=manifest,
                acceptance_plan=plan, validated_design=design,
            )

    def test_registry_append_is_idempotent_and_lists_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "execution-evidence.json"
            first = register_unverified_execution_claim(path, receipt())
            second = register_unverified_execution_claim(path, receipt())
            self.assertEqual(first, second)
            self.assertEqual(list_execution_claims(path), [first])

    def test_registry_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "target.json"
            target.write_text(json.dumps({"schema_version": 1, "records": []}), encoding="utf-8")
            alias = Path(tmp) / "alias.json"
            alias.symlink_to(target)
            with self.assertRaises(ExecutionEvidenceError):
                register_unverified_execution_claim(alias, receipt())

    def test_registry_detects_tampered_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "execution-evidence.json"
            register_unverified_execution_claim(path, receipt())
            document = json.loads(path.read_text(encoding="utf-8"))
            document["records"][0]["coverage_established"] = True
            path.write_text(json.dumps(document), encoding="utf-8")
            with self.assertRaises(ExecutionEvidenceError):
                list_execution_claims(path)


if __name__ == "__main__":
    unittest.main()
