"""Contract tests for the ALPHA self-development coordinator."""
from __future__ import annotations
import unittest
from unittest.mock import patch
import alpha_self_development_kernel as kernel


class SelfDevelopmentKernelTests(unittest.TestCase):
    def setUp(self):
        self.development = {
            "status": "COMPONENT_CREATED_STATIC_PLAN_READY",
            "request_sha256": "a" * 64,
            "component": {"component_id": "org.alpha.test", "version": "0.1.0",
                          "directory": "/workspace/components/org-alpha-test",
                          "source_sha256": "b" * 64},
            "dossier": {"dossier_sha256": "c" * 64},
            "actions_performed": ["REQUEST_VALIDATED", "STATIC_VALIDATION_PASSED"],
            "actions_not_performed": ["COMPILATION", "INSTALLATION", "ACTIVATION"],
        }
        self.plan = {
            "schema_version": 1, "planner": "alpha-declarative-development-planner",
            "capability_order": ["linker.native", "rust"],
            "decisions": {"toolchain_selected": False, "compiler_invoked": False,
                          "build_requested": False, "build_execution_permitted": False},
        }

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_plans_before_sdk_creation_and_returns_plan(self, plan, develop, build):
        plan.return_value = self.plan
        develop.return_value = self.development
        build.return_value = {"status": "BLOCKED", "reason_code": "TOOLCHAIN_NOT_REGISTERED",
                              "build_executed": False, "host_fallback": False}
        result = kernel.run_development_cycle(
            request_path="/requests/test.json", components_root="/workspace/components",
            registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml")
        plan.assert_called_once_with(request_path="/requests/test.json",
                                     toolchain_registry="/workspace/toolchains.toml",
                                     capability_catalog=None)
        develop.assert_called_once()
        build.assert_called_once_with(
            component_dir="/workspace/components/org-alpha-test",
            components_root="/workspace/components", registry_path="/workspace/registry.json",
            workspace_root="/workspace/builds", toolchain_registry="/workspace/toolchains.toml")
        self.assertEqual(result["development_plan"], self.plan)
        self.assertEqual(result["status"], "COMPONENT_CREATED_BUILD_BLOCKED")
        self.assertFalse(result["safety"]["build_executed"])
        self.assertFalse(result["safety"]["component_installed"])
        self.assertFalse(result["safety"]["component_activated"])
        self.assertFalse(result["safety"]["permissions_granted"])

    @patch("alpha_self_development_kernel.develop_from_request")
    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_rejected_plan_prevents_component_creation(self, plan, develop):
        plan.side_effect = kernel.SelfDevelopmentError("planner rejected request")
        with self.assertRaises(kernel.SelfDevelopmentError):
            kernel.run_development_cycle(
                request_path="/requests/test.json", components_root="/workspace/components",
                registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
                toolchain_registry="/workspace/toolchains.toml")
        develop.assert_not_called()

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_does_not_build_when_sdk_state_is_not_static_plan_ready(self, plan, develop, build):
        plan.return_value = self.plan
        develop.return_value = dict(self.development, status="REJECTED")
        with self.assertRaises(kernel.SelfDevelopmentError):
            kernel.run_development_cycle(
                request_path="/requests/test.json", components_root="/workspace/components",
                registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
                toolchain_registry="/workspace/toolchains.toml")
        build.assert_not_called()

    @patch("alpha_self_development_kernel.register_component_design_evidence")
    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_registers_only_explicit_validated_design_evidence(self, plan, develop, build, register):
        plan.return_value = self.plan
        develop.return_value = self.development
        build.return_value = {"status": "BLOCKED", "reason_code": "TOOLCHAIN_NOT_REGISTERED",
                              "build_executed": False, "host_fallback": False}
        register.return_value = {
            "evidence_id": "d" * 64,
            "evidence_type": "validated_test_design",
            "execution_status": "not_executed",
            "runtime_behavior_verified": False,
            "coverage_established": False,
            "approval_status": "not_approved",
        }
        result = kernel.run_development_cycle(
            request_path="/requests/test.json", components_root="/workspace/components",
            registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml",
            evidence_registry_path="/workspace/evidence.json",
            validated_design_path="/workspace/validated-design.json",
        )
        register.assert_called_once_with(
            component_dir="/workspace/components/org-alpha-test",
            components_root="/workspace/components",
            component_registry_path="/workspace/registry.json",
            evidence_registry_path="/workspace/evidence.json",
            validated_design_path="/workspace/validated-design.json",
        )
        self.assertEqual(result["evidence"]["status"], "DESIGN_EVIDENCE_REGISTERED")
        self.assertFalse(result["evidence"]["runtime_behavior_verified"])
        self.assertFalse(result["evidence"]["coverage_established"])
        self.assertEqual(result["evidence"]["approval_status"], "not_approved")

    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_requires_both_evidence_paths_or_neither(self, plan):
        with self.assertRaises(kernel.SelfDevelopmentError):
            kernel.run_development_cycle(
                request_path="/requests/test.json", components_root="/workspace/components",
                registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
                toolchain_registry="/workspace/toolchains.toml",
                evidence_registry_path="/workspace/evidence.json",
            )
        plan.assert_not_called()

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    @patch("alpha_self_development_kernel.prepare_development_plan")
    def test_build_adapter_exception_is_reported_as_blocked(self, plan, develop, build):
        plan.return_value = self.plan
        develop.return_value = self.development
        build.side_effect = kernel.ComponentBuildError("toolchain unavailable")
        result = kernel.run_development_cycle(
            request_path="/requests/test.json", components_root="/workspace/components",
            registry_path="/workspace/registry.json", workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml")
        self.assertEqual(result["status"], "COMPONENT_CREATED_BUILD_BLOCKED")
        self.assertEqual(result["build"]["reason_code"], "BUILD_ADAPTER_REJECTED")
        self.assertFalse(result["safety"]["build_executed"])
        self.assertFalse(result["safety"]["host_fallback"])


if __name__ == "__main__":
    unittest.main()
