import hashlib
from pathlib import Path
import stat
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
            executable.chmod(0o755)
            sysroot = Path(directory) / "sysroot"
            sysroot.mkdir()
            (sysroot / "include").mkdir()
            (sysroot / "include" / "stdint.h").write_text("typedef int32_t alpha_i32;\\n", encoding="utf-8")
            tree = hashlib.sha256()
            for entry in sorted(sysroot.rglob("*"), key=lambda p: p.relative_to(sysroot).as_posix()):
                relative = entry.relative_to(sysroot).as_posix()
                info = entry.lstat()
                if stat.S_ISDIR(info.st_mode):
                    tree.update(b"D" + relative.encode("utf-8") + b"\0")
                else:
                    tree.update(b"F" + relative.encode("utf-8") + b"\0")
                    tree.update(str(info.st_size).encode("ascii") + b"\0")
                    tree.update(bytes.fromhex(hashlib.sha256(entry.read_bytes()).hexdigest()))
            digest = hashlib.sha256(b"compiler-binary").hexdigest()
            toolchain = Toolchain("test","1",str(executable),digest,"0"*64,str(sysroot),tree.hexdigest(),"x86_64-unknown-linux-gnu")
            verify_toolchain(toolchain)
            executable.write_bytes(b"tampered")
            with self.assertRaises(RegistryError):
                verify_toolchain(toolchain)
            executable.write_bytes(b"compiler-binary")
            (sysroot / "include" / "stdint.h").write_text("tampered", encoding="utf-8")
            with self.assertRaises(RegistryError):
                verify_toolchain(toolchain)


if __name__ == "__main__":
    unittest.main()
