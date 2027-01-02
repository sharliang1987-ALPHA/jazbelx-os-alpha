from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from alpha_build_engine.runtime_supervisor import (
    RuntimeBinary,
    RuntimeSupervisorError,
    _request_frame,
    verify_runtime_binary,
)


class RuntimeSupervisorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = self.root / "alpha-isolation-runtime"
        self.runtime.write_bytes(b"\x7fELF" + b"runtime-test-image")
        self.runtime.chmod(0o500)
        self.digest = hashlib.sha256(self.runtime.read_bytes()).hexdigest()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_accepts_absolute_elf_with_matching_digest(self) -> None:
        self.assertEqual(
            verify_runtime_binary(RuntimeBinary(self.runtime, self.digest, os.getuid())),
            self.runtime,
        )

    def test_rejects_digest_mismatch(self) -> None:
        with self.assertRaises(RuntimeSupervisorError):
            verify_runtime_binary(RuntimeBinary(self.runtime, "0" * 64, os.getuid()))

    def test_rejects_symlink(self) -> None:
        link = self.root / "runtime-link"
        link.symlink_to(self.runtime)
        with self.assertRaises(RuntimeSupervisorError):
            verify_runtime_binary(RuntimeBinary(link, self.digest, os.getuid()))

    def test_rejects_group_or_world_writable_binary(self) -> None:
        self.runtime.chmod(0o522)
        with self.assertRaises(RuntimeSupervisorError):
            verify_runtime_binary(RuntimeBinary(self.runtime, self.digest, os.getuid()))

    def test_rejects_non_elf_and_non_executable(self) -> None:
        self.runtime.chmod(0o600)
        self.runtime.write_bytes(b"not-an-elf")
        self.runtime.chmod(0o500)
        digest = hashlib.sha256(self.runtime.read_bytes()).hexdigest()
        with self.assertRaises(RuntimeSupervisorError):
            verify_runtime_binary(RuntimeBinary(self.runtime, digest, os.getuid()))
        self.runtime.chmod(0o600)
        self.runtime.write_bytes(b"\x7fELF" + b"runtime-test-image")
        self.runtime.chmod(0o400)
        digest = hashlib.sha256(self.runtime.read_bytes()).hexdigest()
        with self.assertRaises(RuntimeSupervisorError):
            verify_runtime_binary(RuntimeBinary(self.runtime, digest, os.getuid()))

    def test_request_frame_is_bounded_and_correlated(self) -> None:
        frame = _request_frame("alpha-preflight-01")
        length = int.from_bytes(frame[:4], "big")
        self.assertEqual(length, len(frame) - 4)
        self.assertLessEqual(length, 64 * 1024)
        self.assertIn(b'"request_id":"alpha-preflight-01"', frame[4:])

    def test_rejects_invalid_request_id(self) -> None:
        for request_id in ("", "../escape", "has space", "é"):
            with self.subTest(request_id=request_id):
                with self.assertRaises(RuntimeSupervisorError):
                    _request_frame(request_id)


if __name__ == "__main__":
    unittest.main()
