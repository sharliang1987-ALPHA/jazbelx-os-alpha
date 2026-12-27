#!/usr/bin/env python3
"""Tests for deterministic component build-request preparation."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_factory import prepare_component
import alpha_component_build_request as build_request


class ComponentBuildRequestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir(mode=0o700)
        self.project = self.components / "org-jazbelx-image-tools"
        self.registry = self.base / "toolchains.toml"
        self.output = self.base / "build-output"
        self.output.mkdir(mode=0o700)
        prepare_component(
            components_root=self.components,
            component_id="org.jazbelx.image-tools",
            name="Image Tools",
            registry_path=self.base / "component-registry.json",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_empty_toolchain_registry_fails_closed(self):
        self.registry.write_text("schema_version = 1\n\n[toolchains]\n")
        with self.assertRaises(build_request.BuildRequestError):
            build_request.create_build_request(
                project_dir=self.project, toolchain_registry=self.registry,
                toolchain_name="rust-stable", output_root=self.output)

    def test_rejects_output_inside_source_tree(self):
        self.registry.write_text(
            'schema_version = 1\n[toolchains.rust-stable]\n'
            'version = "1.85.0"\nexecutable = "/tmp/rustc"\n'
            'executable_sha256 = "' + "a"*64 + '"\narchive_sha256 = "' + "b"*64 +
            '"\nsysroot = "/tmp/sysroot"\nsysroot_sha256 = "' + "c"*64 +
            '"\ntarget_triple = "x86_64-unknown-linux-gnu"\n')
        with patch.object(build_request, "verify_toolchain"):
            with self.assertRaises(build_request.BuildRequestError):
                build_request.create_build_request(
                    project_dir=self.project, toolchain_registry=self.registry,
                    toolchain_name="rust-stable", output_root=self.project / "out")

    def test_creates_deterministic_pending_request_with_verified_toolchain_record(self):
        self.registry.write_text(
            'schema_version = 1\n[toolchains.rust-stable]\n'
            'version = "1.85.0"\nexecutable = "/tmp/rustc"\n'
            'executable_sha256 = "' + "a"*64 + '"\narchive_sha256 = "' + "b"*64 +
            '"\nsysroot = "/tmp/sysroot"\nsysroot_sha256 = "' + "c"*64 +
            '"\ntarget_triple = "x86_64-unknown-linux-gnu"\n')
        with patch.object(build_request, "verify_toolchain"):
            first = build_request.create_build_request(
                project_dir=self.project, toolchain_registry=self.registry,
                toolchain_name="rust-stable", output_root=self.output)
            second = build_request.create_build_request(
                project_dir=self.project, toolchain_registry=self.registry,
                toolchain_name="rust-stable", output_root=self.output)
        self.assertEqual(first["request_sha256"], second["request_sha256"])
        self.assertEqual(first["state"], "BUILD_PENDING")
        self.assertFalse(first["execution_authorized"])
        self.assertFalse(first["permissions_granted"])
        self.assertEqual(first["source"]["sha256"], second["source"]["sha256"])
        self.assertEqual(first["toolchain"]["name"], "rust-stable")


if __name__ == "__main__":
    unittest.main()
