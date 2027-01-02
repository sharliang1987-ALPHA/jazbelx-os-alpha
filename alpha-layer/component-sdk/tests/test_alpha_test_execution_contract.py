from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SDK_ROOT = Path(__file__).resolve().parents[1]
if str(SDK_ROOT) not in sys.path:
    sys.path.insert(0, str(SDK_ROOT))

from alpha_test_design_validator import validate_test_design
from alpha_test_execution_contract import (
    TestExecutionContractError,
    prepare_test_execution_request,
    prepare_registered_test_execution_request,
)


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class TestExecutionContractTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "schema_version": 1,
            "artifact": "alpha-acceptance-test-design-plan",
            "component_id": "org.jazbelx.example",
            "source_request_sha256": "2" * 64,
            "cases": [{"test_case_id": "AT-001", "criterion_id": "AC-001"}],
        }
        self.plan["plan_sha256"] = digest(self.plan)
        raw_design = {
            "schema_version": 1,
            "source_plan_sha256": self.plan["plan_sha256"],
            "cases": [{
                "test_case_id": "AT-001",
                "criterion_id": "AC-001",
                "preconditions": ["Component is initialized."],
                "steps": ["Invoke the declared operation."],
                "expected_result": "The operation returns the expected value.",
                "assertions": [{
                    "assertion_id": "AS-001",
                    "subject": "result",
                    "operator": "equals",
                    "expected": 2,
                }],
            }],
        }
        self.design = validate_test_design(test_plan=self.plan, design=raw_design)
        self.component = {
            "component_id": "org.jazbelx.example",
            "version": "0.1.0",
            "source_sha256": "1" * 64,
        }

    def _prepare(self, **overrides):
        args = {
            "component": self.component,
            "acceptance_plan": self.plan,
            "validated_design": self.design,
            "runtime_profile_id": "alpha-runtime-v1",
            "test_runner_id": "alpha-test-runner-v1",
            "isolation_profile_id": "alpha-isolation-v1",
            "timeout_seconds": 120,
            "memory_limit_bytes": 268435456,
            "output_limit_bytes": 1048576,
        }
        args.update(overrides)
        return prepare_test_execution_request(**args)

    def test_creates_deterministic_blocked_request(self):
        first = self._prepare()
        second = self._prepare()
        self.assertEqual(first, second)
        self.assertEqual(first["artifact"], "alpha-test-execution-request")
        self.assertFalse(first["policy"]["test_code_execution_permitted"])
        self.assertFalse(first["policy"]["execution_authorized"])
        self.assertFalse(first["policy"]["execution_performed"])
        self.assertFalse(first["policy"]["network_enabled"])
        self.assertEqual(
            first["readiness"]["execution_status"],
            "BLOCKED_PENDING_TRUSTED_RUNTIME_AND_GUARDIAN_ADMISSION",
        )
        self.assertEqual(first["test_case_ids"], ["AT-001"])
        self.assertEqual(first["component"]["source_sha256"], self.component["source_sha256"])

    def test_rejects_tampered_design_receipt(self):
        bad = dict(self.design)
        bad["validation"] = {**bad["validation"], "tests_executed": True}
        bad.pop("design_sha256")
        bad["design_sha256"] = digest(bad)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(validated_design=bad)

    def test_rejects_design_bound_to_another_plan(self):
        other_plan = dict(self.plan)
        other_plan["cases"] = [{"test_case_id": "AT-002", "criterion_id": "AC-002"}]
        other_plan.pop("plan_sha256")
        other_plan["plan_sha256"] = digest(other_plan)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(acceptance_plan=other_plan)

    def test_rejects_invalid_resource_limits(self):
        with self.assertRaises(TestExecutionContractError):
            self._prepare(timeout_seconds=True)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(memory_limit_bytes=0)
        with self.assertRaises(TestExecutionContractError):
            self._prepare(output_limit_bytes=1 << 31)


    def _prepare_registered_snapshot(self, tmp):
        from alpha_component_registry import _tree_digest
        components_root = Path(tmp) / "components"
        component_dir = components_root / "org-jazbelx-example"
        tests_dir = component_dir / "tests"
        tests_dir.mkdir(parents=True)
        plan_path = tests_dir / "alpha_acceptance_test_plan.json"
        plan_path.write_text(json.dumps(self.plan, sort_keys=True), encoding="utf-8")
        plan_bytes = plan_path.read_bytes()
        manifest = {
            "schema_version": 1,
            "manifest": "alpha-component-generation-provenance",
            "component_id": self.component["component_id"],
            "source_request_sha256": self.plan["source_request_sha256"],
            "technical_specification_sha256": "3" * 64,
            "artifacts": [{
                "artifact_id": "acceptance-test-plan",
                "path": "tests/alpha_acceptance_test_plan.json",
                "sha256": hashlib.sha256(plan_bytes).hexdigest(),
                "size_bytes": len(plan_bytes),
                "generator": {"id": "acceptance-test-plan", "contract_version": "1"},
                "input_reference": "request.requirements.acceptance_criteria",
                "execution_status": "generated_not_executed",
            }],
            "traceability": {},
            "validation": {
                "artifact_hashes_computed": True,
                "generator_hashes_cross_checked": True,
                "source_compiled": False,
                "tests_executed": False,
                "runtime_behavior_verified": False,
                "build_execution_permitted": False,
            },
        }
        manifest["manifest_sha256"] = digest(manifest)
        manifest_path = component_dir / "alpha-generation-manifest.json"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        source_digest = _tree_digest(component_dir)[0]
        record = {
            "component_id": self.component["component_id"],
            "version": self.component["version"],
            "relative_path": "org-jazbelx-example",
            "source_sha256": source_digest,
        }
        design_path = Path(tmp) / "validated-design.json"
        design_path.write_text(json.dumps(self.design, sort_keys=True), encoding="utf-8")
        return components_root, component_dir, design_path, record

    def test_registered_entrypoint_binds_live_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            with patch("alpha_component_registry.list_components", return_value=[record]):
                request = prepare_registered_test_execution_request(
                    component_dir=str(component_dir),
                    components_root=str(components_root),
                    component_registry_path=str(Path(tmp) / "registry.json"),
                    validated_design_path=str(design_path),
                    runtime_profile_id="alpha-runtime-v1",
                    test_runner_id="alpha-test-runner-v1",
                    isolation_profile_id="alpha-isolation-v1",
                    timeout_seconds=120,
                    memory_limit_bytes=268435456,
                    output_limit_bytes=1048576,
                )
            self.assertEqual(request["component"]["source_sha256"], record["source_sha256"])
            self.assertFalse(request["policy"]["execution_authorized"])

    def test_registered_entrypoint_rejects_manifest_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            manifest_path = component_dir / "alpha-generation-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["component_id"] = "org.jazbelx.tampered"
            manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            from alpha_component_registry import _tree_digest
            record = {**record, "source_sha256": _tree_digest(component_dir)[0]}
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_plan_artifact_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            plan_path = component_dir / "tests" / "alpha_acceptance_test_plan.json"
            plan_path.write_text(plan_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
            from alpha_component_registry import _tree_digest
            record = {**record, "source_sha256": _tree_digest(component_dir)[0]}
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_plan_content_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            plan_path = component_dir / "tests" / "alpha_acceptance_test_plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["component_id"] = "org.jazbelx.tampered"
            plan_path.write_text(json.dumps(plan, sort_keys=True), encoding="utf-8")
            manifest_path = component_dir / "alpha-generation-manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            plan_bytes = plan_path.read_bytes()
            manifest["artifacts"][0]["sha256"] = hashlib.sha256(plan_bytes).hexdigest()
            manifest["artifacts"][0]["size_bytes"] = len(plan_bytes)
            manifest["manifest_sha256"] = digest({k: v for k, v in manifest.items() if k != "manifest_sha256"})
            manifest_path.write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            from alpha_component_registry import _tree_digest
            record = {**record, "source_sha256": _tree_digest(component_dir)[0]}
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_registry_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            escaped = {**record, "relative_path": "../org-jazbelx-example"}
            with patch("alpha_component_registry.list_components", return_value=[escaped]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_symlinked_registry_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            outside = Path(tmp) / "outside"
            outside.mkdir()
            alias = components_root / "alias"
            alias.symlink_to(outside, target_is_directory=True)
            escaped = {**record, "relative_path": "alias"}
            with patch("alpha_component_registry.list_components", return_value=[escaped]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_oversized_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            manifest_path = component_dir / "alpha-generation-manifest.json"
            manifest_path.write_bytes(b" " * (4 * 1024 * 1024 + 1))
            from alpha_component_registry import _tree_digest
            record = {**record, "source_sha256": _tree_digest(component_dir)[0]}
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_symlinked_design(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            target = Path(tmp) / "design-target.json"
            target.write_text(json.dumps(self.design), encoding="utf-8")
            design_path.unlink()
            design_path.symlink_to(target)
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir), components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path), runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1", isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120, memory_limit_bytes=268435456, output_limit_bytes=1048576,
                    )

    def test_registered_entrypoint_rejects_modified_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            components_root, component_dir, design_path, record = self._prepare_registered_snapshot(tmp)
            (component_dir / "tampered.toml").write_text("changed = true\\n", encoding="utf-8")
            with patch("alpha_component_registry.list_components", return_value=[record]):
                with self.assertRaises(TestExecutionContractError):
                    prepare_registered_test_execution_request(
                        component_dir=str(component_dir),
                        components_root=str(components_root),
                        component_registry_path=str(Path(tmp) / "registry.json"),
                        validated_design_path=str(design_path),
                        runtime_profile_id="alpha-runtime-v1",
                        test_runner_id="alpha-test-runner-v1",
                        isolation_profile_id="alpha-isolation-v1",
                        timeout_seconds=120,
                        memory_limit_bytes=268435456,
                        output_limit_bytes=1048576,
                    )

    def test_rejects_invalid_component_digest(self):
        bad_component = {**self.component, "source_sha256": "not-a-digest"}
        with self.assertRaises(TestExecutionContractError):
            self._prepare(component=bad_component)


if __name__ == "__main__":
    unittest.main()
