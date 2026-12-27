#!/usr/bin/env python3
"""Tests for read-only native artifact verification."""
import struct
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_artifact import ArtifactError, verify_artifact

def elf64(machine=62):
    data = bytearray(64)
    data[:4] = b"\\x7fELF"
    data[4] = 2
    data[5] = 1
    struct.pack_into("<H", data, 18, machine)
    return bytes(data)

def ar_member(name, payload):
    name_field = (name[:16]).ljust(16)
    fields = [name_field, "0".ljust(12), "0".ljust(6), "0".ljust(6), "100644".ljust(8), str(len(payload)).ljust(10), "`\\n"]
    header = "".join(fields).encode("ascii")
    assert len(header) == 60
    return header + payload + (b"\\n" if len(payload) & 1 else b"")

class ArtifactVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.artifacts = self.root / "artifacts"
        self.artifacts.mkdir()
        self.common = dict(component_id="org.jazbelx.example", version="0.1.0",
            source_sha256="a" * 64, target_triple="x86_64-unknown-linux-gnu",
            abi_profile_sha256="b" * 64)

    def tearDown(self):
        self.temp.cleanup()

    def verify(self, path):
        return verify_artifact(artifact_path=path, artifact_root=self.artifacts, **self.common)

    def test_verifies_real_elf_header_and_computes_artifact_digest(self):
        path = self.artifacts / "component.so"
        path.write_bytes(elf64() + b"payload")
        report = self.verify(path)
        self.assertEqual(report["artifact_format"], "elf64")
        self.assertEqual(report["architecture"], "x86_64")
        self.assertEqual(len(report["artifact_sha256"]), 64)
        self.assertFalse(report["artifact_executed"])

    def test_rejects_wrong_machine_and_big_endian_elf(self):
        path = self.artifacts / "wrong.so"
        path.write_bytes(elf64(183))
        with self.assertRaises(ArtifactError):
            self.verify(path)
        data = bytearray(elf64())
        data[5] = 2
        path.write_bytes(data)
        with self.assertRaises(ArtifactError):
            self.verify(path)

    def test_verifies_archive_only_when_it_contains_matching_elf_object(self):
        path = self.artifacts / "component.rlib"
        path.write_bytes(b"!<arch>\\n" + ar_member("unit.o/", elf64()))
        report = self.verify(path)
        self.assertEqual(report["artifact_format"], "ar-elf64")
        self.assertEqual(report["verified_elf_objects"], 1)

    def test_rejects_archive_with_wrong_architecture_or_no_objects(self):
        path = self.artifacts / "component.rlib"
        path.write_bytes(b"!<arch>\\n" + ar_member("unit.o/", elf64(183)))
        with self.assertRaises(ArtifactError):
            self.verify(path)
        path.write_bytes(b"!<arch>\\n" + ar_member("metadata/", b"metadata"))
        with self.assertRaises(ArtifactError):
            self.verify(path)

    def test_rejects_artifact_outside_root_and_symlink(self):
        outside = self.root / "outside.so"
        outside.write_bytes(elf64())
        with self.assertRaises(ArtifactError):
            self.verify(outside)
        link = self.artifacts / "link.so"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(ArtifactError):
            self.verify(link)

    def test_rejects_invalid_hash_and_unsupported_target(self):
        path = self.artifacts / "component.so"
        path.write_bytes(elf64())
        bad = dict(self.common)
        bad["source_sha256"] = "not-a-hash"
        with self.assertRaises(ArtifactError):
            verify_artifact(artifact_path=path, artifact_root=self.artifacts, **bad)
        bad = dict(self.common)
        bad["target_triple"] = "unknown-target"
        with self.assertRaises(ArtifactError):
            verify_artifact(artifact_path=path, artifact_root=self.artifacts, **bad)

if __name__ == "__main__":
    unittest.main()