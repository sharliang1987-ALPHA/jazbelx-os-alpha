import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from alpha_build_engine.toolchain_provision import (
    ProvisionError, validate_bundle, write_registry_entry, tree_sha256,
)
from alpha_build_engine.core import load_registry, verify_toolchain


class ToolchainProvisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.bundle = self.base / "bundle"
        self.bundle.mkdir()
        (self.bundle / "bin").mkdir()
        (self.bundle / "sysroot" / "include").mkdir(parents=True)
        self.archive = self.bundle / "toolchain.tar.zst"
        self.archive.write_bytes(b"offline archive fixture")
        self.compiler = self.bundle / "bin" / "rustc"
        self.compiler.write_bytes(b"compiler fixture")
        self.compiler.chmod(0o755)
        (self.bundle / "sysroot" / "include" / "alpha.h").write_text("typedef int alpha_t;\n", encoding="utf-8")
        self.manifest = self.base / "toolchain.toml"
        self._write_manifest()
        self.registry = self.base / "toolchains.toml"

    def tearDown(self):
        self.temp.cleanup()

    def _write_manifest(self):
        fields = {
            "archive_sha256": hashlib.sha256(self.archive.read_bytes()).hexdigest(),
            "executable_sha256": hashlib.sha256(self.compiler.read_bytes()).hexdigest(),
            "sysroot_sha256": tree_sha256(self.bundle / "sysroot"),
        }
        self.manifest.write_text(
            'schema_version = 1\n'
            'toolchain_id = "alpha-native"\n'
            'version = "1.0.0"\n'
            'target_triple = "x86_64-unknown-linux-gnu"\n'
            'archive = "toolchain.tar.zst"\n'
            f'archive_sha256 = "{fields["archive_sha256"]}"\n'
            'executable = "bin/rustc"\n'
            f'executable_sha256 = "{fields["executable_sha256"]}"\n'
            'sysroot = "sysroot"\n'
            f'sysroot_sha256 = "{fields["sysroot_sha256"]}"\n',
            encoding="utf-8",
        )

    def test_valid_bundle_is_verified_without_installing(self):
        result = validate_bundle(self.bundle, self.manifest)
        self.assertTrue(result["verified"])
        self.assertFalse(result["downloaded"])
        self.assertFalse(result["extracted"])
        self.assertFalse(result["installed"])
        self.assertFalse(result["build_executed"])

    def test_archive_tampering_is_rejected(self):
        self.archive.write_bytes(b"changed archive")
        with self.assertRaises(ProvisionError):
            validate_bundle(self.bundle, self.manifest)

    def test_compiler_tampering_is_rejected(self):
        self.compiler.write_bytes(b"changed compiler")
        with self.assertRaises(ProvisionError):
            validate_bundle(self.bundle, self.manifest)

    def test_sysroot_tampering_is_rejected(self):
        (self.bundle / "sysroot" / "include" / "alpha.h").write_text("changed", encoding="utf-8")
        with self.assertRaises(ProvisionError):
            validate_bundle(self.bundle, self.manifest)

    def test_symlink_inside_sysroot_is_rejected(self):
        link = self.bundle / "sysroot" / "include" / "escape"
        try:
            link.symlink_to(self.archive)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        # Keep the manifest hash from the clean fixture. Recomputing it here
        # would correctly reject the symlink before validate_bundle is exercised.
        with self.assertRaises(ProvisionError):
            validate_bundle(self.bundle, self.manifest)

    def test_registry_entry_is_loadable_and_runtime_verified(self):
        result = validate_bundle(self.bundle, self.manifest)
        write_registry_entry(self.registry, result)
        registry = load_registry(self.registry)
        self.assertIn("alpha-native", registry)
        verify_toolchain(registry["alpha-native"])

    def test_symlinked_bundle_is_rejected(self):
        alias = self.base / "bundle-link"
        try:
            alias.symlink_to(self.bundle, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ProvisionError):
            validate_bundle(alias, self.manifest)


if __name__ == "__main__":
    unittest.main()
