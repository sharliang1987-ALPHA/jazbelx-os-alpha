import hashlib
from pathlib import Path
import tempfile
import unittest
from alpha_build_engine.core import (
    EngineError, IsolationUnavailable, NativeBuildRunner, RegistryError,
    Toolchain, create_plan, load_registry, verify_toolchain,
)


class EngineFoundationTests(unittest.TestCase):
    def test_empty_registry_is_valid_but_has_no_toolchains(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.toml"
            path.write_text("schema_version = 1\n[toolchains]\n", encoding="utf-8")
            self.assertEqual(load_registry(path), {})

    def test_unknown_toolchain_is_rejected(self):
        with self.assertRaises(RegistryError):
            create_plan({"target":"alpha-amd64","toolchain":"missing","source":".","output":"out"}, {})

    def test_network_true_is_rejected(self):
        with self.assertRaises(EngineError):
            create_plan({"target":"alpha-amd64","toolchain":"native","source":".","output":"out","network":True},
                        {"native": object()})

    def test_invalid_timeout_is_rejected(self):
        with self.assertRaises(EngineError):
            create_plan({"target":"alpha-amd64","toolchain":"native","source":".","output":"out","timeout_seconds":0},
                        {"native": object()})

    def test_runner_fails_closed_without_isolation(self):
        with self.assertRaises(IsolationUnavailable):
            NativeBuildRunner().run(object())

    def test_toolchain_binary_hash_is_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "compiler"
            executable.write_bytes(b"compiler-binary")
            sysroot = Path(directory) / "sysroot"
            sysroot.mkdir()
            digest = hashlib.sha256(b"compiler-binary").hexdigest()
            toolchain = Toolchain("test","1",str(executable),digest,"0"*64,str(sysroot))
            verify_toolchain(toolchain)
            executable.write_bytes(b"tampered")
            with self.assertRaises(RegistryError):
                verify_toolchain(toolchain)


if __name__ == "__main__":
    unittest.main()
