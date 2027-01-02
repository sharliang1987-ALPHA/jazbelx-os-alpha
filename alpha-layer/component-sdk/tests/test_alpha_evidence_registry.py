from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_test_design_validator import validate_test_design
from alpha_evidence_registry import (
    EvidenceRegistryError,
    create_design_evidence_record,
    list_design_evidence,
    register_component_design_evidence,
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
        raw_design = {
            "schema_version": 1,
            "source_plan_sha256": self.plan["plan_sha256"],
            "cases": [{
                "test_case_id": "AT-001",
                "criterion_id": "AC-001",
                "preconditions": ["Component is initialized."],
                "steps": ["Invoke the declared operation."],
                "expected_result": "The operation returns the expected value.",
                "assertions": [
                    {"assertion_id": "AS-001", "operator": "equals", "expected": 2, "subject": "result"}
                ],
            }],
        }
        self.design = validate_test_design(test_plan=self.plan, design=raw_design)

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

    def _prepare_component_snapshot(self, tmp):
        components_root = Path(tmp) / "components"
        component_dir = components_root / "org-alpha-test"
        component_dir.mkdir(parents=True)
        (component_dir / "component.toml").write_text('schema_version = 1\n', encoding="utf-8")
        plan = dict(self.plan)
        plan_path = component_dir / "tests"
        plan_path.mkdir()
        (plan_path / "alpha_acceptance_test_plan.json").write_text(
            json.dumps(plan, sort_keys=True), encoding="utf-8"
        )
        manifest = dict(self.manifest)
        manifest["artifacts"] = [{
            "artifact_id": "acceptance-test-plan",
            "path": "tests/alpha_acceptance_test_plan.json",
        }]
        manifest["manifest_sha256"] = digest({k: v for k, v in manifest.items() if k != "manifest_sha256"})
        (component_dir / "alpha-generation-manifest.json").write_text(
            json.dumps(manifest, sort_keys=True), encoding="utf-8"
        )
        from alpha_component_registry import _tree_digest
        live_digest = _tree_digest(component_dir)[0]
        component_record = {
            "component_id": self.component["component_id"],
            "version": self.component["version"],
            "relative_path": "org-alpha-test",
            "source_sha256": live_digest,
        }
        design_path = Path(tmp) / "validated-design.json"
        design_path.write_text(json.dumps(self.design, sort_keys=True), encoding="utf-8")
        registry_path = Path(tmp) / "component-registry.json"
        registry_path.write_text("{}", encoding="utf-8")
        return components_root, component_dir, registry_path, design_path, component_record

    def test_component_helper_verifies_live_snapshot_and_registers_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
            with patch("alpha_component_registry.list_components", return_value=[record]):
                result = register_component_design_evidence(
                    component_dir=component_dir,
                    components_root=components_root,
                    component_registry_path=component_registry,
                    evidence_registry_path=Path(tmp) / "evidence.json",
                    validated_design_path=design_path,
                )
            self.assertEqual(result["component_source_sha256"], record["source_sha256"])
            self.assertFalse(result["test_execution_performed"])
            self.assertEqual(result["approval_status"], "not_approved")

    def test_component_helper_rejects_modified_registered_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
            (component_dir / "component.toml").write_text("tampered = true\n", encoding="utf-8")
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(EvidenceRegistryError):
                    register_component_design_evidence(
                        component_dir=component_dir,
                        components_root=components_root,
                        component_registry_path=component_registry,
                        evidence_registry_path=Path(tmp) / "evidence.json",
                        validated_design_path=design_path,
                    )

    def _register_snapshot(self, tmp):
        components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
        with patch("alpha_component_registry.list_components", return_value=[record]):
            result = register_component_design_evidence(
                component_dir=component_dir,
                components_root=components_root,
                component_registry_path=component_registry,
                evidence_registry_path=Path(tmp) / "evidence.json",
                validated_design_path=design_path,
            )
        return result, Path(tmp) / "evidence.json"

    def test_component_helper_appends_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, path = self._register_snapshot(tmp)
            second, _ = self._register_snapshot(tmp)
            self.assertEqual(first, second)
            self.assertEqual(list_design_evidence(path), [first])

    def test_no_public_unvalidated_append_api(self):
        import alpha_evidence_registry
        self.assertFalse(hasattr(alpha_evidence_registry, "register_design_evidence"))

    def test_component_helper_rejects_modified_registered_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
            (component_dir / "component.toml").write_text("tampered = true\\n", encoding="utf-8")
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(EvidenceRegistryError):
                    register_component_design_evidence(
                        component_dir=component_dir,
                        components_root=components_root,
                        component_registry_path=component_registry,
                        evidence_registry_path=Path(tmp) / "evidence.json",
                        validated_design_path=design_path,
                    )

    def test_component_helper_rejects_design_with_modified_validation_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
            bad = dict(self.design)
            bad["validation"] = {**bad["validation"], "tests_executed": True}
            bad.pop("design_sha256")
            bad["design_sha256"] = digest(bad)
            design_path.write_text(json.dumps(bad, sort_keys=True), encoding="utf-8")
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(EvidenceRegistryError):
                    register_component_design_evidence(
                        component_dir=component_dir,
                        components_root=components_root,
                        component_registry_path=component_registry,
                        evidence_registry_path=Path(tmp) / "evidence.json",
                        validated_design_path=design_path,
                    )

    def test_component_helper_rejects_plan_path_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, component_registry, design_path, record = self._prepare_component_snapshot(tmp)
            manifest_path = component_dir / "alpha-generation-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["artifacts"][0]["path"] = "../outside.json"
            manifest.pop("manifest_sha256")
            manifest["manifest_sha256"] = digest(manifest)
            manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(EvidenceRegistryError):
                    register_component_design_evidence(
                        component_dir=component_dir,
                        components_root=components_root,
                        component_registry_path=component_registry,
                        evidence_registry_path=Path(tmp) / "evidence.json",
                        validated_design_path=design_path,
                    )


if __name__ == "__main__":
    unittest.main()
