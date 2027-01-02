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
            "component": {
                "component_id": "org.alpha.test",
                "version": "0.1.0",
                "directory": "/workspace/components/org-alpha-test",
                "source_sha256": "b" * 64,
            },
            "dossier": {"dossier_sha256": "c" * 64},
            "actions_performed": ["REQUEST_VALIDATED", "STATIC_VALIDATION_PASSED"],
            "actions_not_performed": ["COMPILATION", "INSTALLATION", "ACTIVATION"],
        }

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    def test_connects_sdk_output_to_existing_build_adapter(self, develop, build):
        develop.return_value = self.development
        build.return_value = {
            "status": "BLOCKED",
            "reason_code": "TOOLCHAIN_NOT_REGISTERED",
            "build_executed": False,
            "host_fallback": False,
        }

        result = kernel.run_development_cycle(
            request_path="/requests/test.json",
            components_root="/workspace/components",
            registry_path="/workspace/registry.json",
            workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml",
        )

        develop.assert_called_once()
        build.assert_called_once_with(
            component_dir="/workspace/components/org-alpha-test",
            components_root="/workspace/components",
            registry_path="/workspace/registry.json",
            workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml",
        )
        self.assertEqual(result["status"], "COMPONENT_CREATED_BUILD_BLOCKED")
        self.assertFalse(result["safety"]["build_executed"])
        self.assertFalse(result["safety"]["component_installed"])
        self.assertFalse(result["safety"]["component_activated"])
        self.assertFalse(result["safety"]["permissions_granted"])

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    def test_does_not_build_when_sdk_state_is_not_static_plan_ready(self, develop, build):
        invalid = dict(self.development, status="REJECTED")
        develop.return_value = invalid

        with self.assertRaises(kernel.SelfDevelopmentError):
            kernel.run_development_cycle(
                request_path="/requests/test.json",
                components_root="/workspace/components",
                registry_path="/workspace/registry.json",
                workspace_root="/workspace/builds",
                toolchain_registry="/workspace/toolchains.toml",
            )

        build.assert_not_called()

    @patch("alpha_self_development_kernel.prepare_build")
    @patch("alpha_self_development_kernel.develop_from_request")
    def test_build_adapter_exception_is_reported_as_blocked(self, develop, build):
        develop.return_value = self.development
        build.side_effect = kernel.ComponentBuildError("toolchain unavailable")

        result = kernel.run_development_cycle(
            request_path="/requests/test.json",
            components_root="/workspace/components",
            registry_path="/workspace/registry.json",
            workspace_root="/workspace/builds",
            toolchain_registry="/workspace/toolchains.toml",
        )

        self.assertEqual(result["status"], "COMPONENT_CREATED_BUILD_BLOCKED")
        self.assertEqual(result["build"]["reason_code"], "BUILD_ADAPTER_REJECTED")
        self.assertFalse(result["safety"]["build_executed"])
        self.assertFalse(result["safety"]["host_fallback"])


if __name__ == "__main__":
    unittest.main()
