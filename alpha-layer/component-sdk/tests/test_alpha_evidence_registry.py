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

from alpha_evidence_registry import (
    EvidenceRegistryError,
    create_design_evidence_record,
    list_design_evidence,
    register_design_evidence,
)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


class EvidenceRegistryTests(unittest.TestCase):
    def setUp(self):
        self.component = {
            "component_id": "org.jazbelx.example",
            "version": "0.1.0",
            "source_sha256": "1" * 64,
        }
        manifest = {
            "schema_version": 1,
            "manifest": "alpha-component-generation-provenance",
            "component_id": self.component["component_id"],
            "source_request_sha256": "2" * 64,
            "validation": {"build_execution_permitted": False},
            "artifacts": [],
        }
        manifest["manifest_sha256"] = digest(manifest)
        self.manifest = manifest
        plan = {
            "schema_version": 1,
            "artifact": "alpha-acceptance-test-design-plan",
            "component_id": self.component["component_id"],
            "source_request_sha256": "2" * 64,
            "cases": [{"test_case_id": "AT-001", "criterion_id": "AC-001"}],
        }
        plan["plan_sha256"] = digest(plan)
        self.plan = plan
        design = {
            "schema_version": 1,
            "artifact": "alpha-validated-test-design",
            "source_plan_sha256": self.plan["plan_sha256"],
            "cases": [{
                "test_case_id": "AT-001",
                "criterion_id": "AC-001",
                "assertions": [
                    {"assertion_id": "AS-001", "operator": "equals", "expected": 2, "subject": "result"}
                ],
            }],
            "validation": {"tests_executed": False, "coverage_claimed": False},
        }
        design["design_sha256"] = digest(design)
        self.design = design

    def _record(self):
        return create_design_evidence_record(
            component=self.component,
            generation_manifest=self.manifest,
            acceptance_plan=self.plan,
            validated_design=self.design,
        )

    def test_creates_traceable_design_only_record(self):
        record = self._record()
        self.assertEqual(record["evidence_type"], "validated_test_design")
        self.assertEqual(record["case_ids"], ["AT-001"])
        self.assertEqual(record["criterion_ids"], ["AC-001"])
        self.assertEqual(record["assertion_count"], 1)
        self.assertEqual(record["execution_status"], "not_executed")
        self.assertFalse(record["test_execution_performed"])
        self.assertFalse(record["runtime_behavior_verified"])
        self.assertFalse(record["coverage_established"])
        self.assertEqual(record["approval_status"], "not_approved")

    def test_rejects_tampered_manifest(self):
        bad = {**self.manifest, "component_id": "org.other.component"}
        with self.assertRaises(EvidenceRegistryError):
            create_design_evidence_record(
                component=self.component, generation_manifest=bad,
                acceptance_plan=self.plan, validated_design=self.design,
            )

    def test_rejects_design_bound_to_different_plan(self):
        bad = dict(self.design)
        bad["source_plan_sha256"] = "f" * 64
        bad.pop("design_sha256")
        bad["design_sha256"] = digest(bad)
        with self.assertRaises(EvidenceRegistryError):
            create_design_evidence_record(
                component=self.component, generation_manifest=self.manifest,
                acceptance_plan=self.plan, validated_design=bad,
            )

    def test_rejects_missing_case_mapping(self):
        bad = dict(self.design)
        bad["cases"] = []
        bad.pop("design_sha256")
        bad["design_sha256"] = digest(bad)
        with self.assertRaises(EvidenceRegistryError):
            create_design_evidence_record(
                component=self.component, generation_manifest=self.manifest,
                acceptance_plan=self.plan, validated_design=bad,
            )

    def test_registry_append_and_idempotent_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.json"
            record = self._record()
            self.assertEqual(register_design_evidence(path, record), record)
            self.assertEqual(register_design_evidence(path, record), record)
            self.assertEqual(list_design_evidence(path), [record])

    def test_registry_rejects_execution_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.json"
            record = self._record()
            record["test_execution_performed"] = True
            with self.assertRaises(EvidenceRegistryError):
                register_design_evidence(path, record)
            self.assertEqual(list_design_evidence(path), [])

    def test_registry_rejects_unknown_fields(self):
        record = {**self._record(), "runtime_result": "passed"}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(EvidenceRegistryError):
                register_design_evidence(Path(tmp) / "evidence.json", record)

    def test_registry_rejects_relative_path(self):
        with self.assertRaises(EvidenceRegistryError):
            register_design_evidence("evidence.json", self._record())


if __name__ == "__main__":
    unittest.main()
