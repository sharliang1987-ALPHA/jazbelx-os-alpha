#!/usr/bin/env python3
"""Tests for deterministic, non-installing ALPHA component packaging."""
import hashlib
import json
import struct
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
from alpha_component_package import PackageError, build_package
from alpha_component_package_inspector import PackageInspectionError, inspect_package
from alpha_component_signature import SignatureError, verify_package_signature
from alpha_component_provenance import ProvenanceError, verify_build_provenance
from alpha_component_registry import register_component


def elf64():
    data = bytearray(64)
    data[:4] = b"\x7fELF"
    data[4] = 2
    data[5] = 1
    struct.pack_into("<H", data, 18, 62)
    return bytes(data)


class ComponentPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.components = self.base / "components"
        self.components.mkdir()
        self.project = self.components / "example"
        (self.project / "src").mkdir(parents=True)
        (self.project / "component.toml").write_text(
            'schema_version = 1\n\n[component]\nid = "org.jazbelx.example"\n'
            'name = "Example Native Component"\nversion = "0.1.0"\n'
            'kind = "rust-library"\napi_version = "1"\n\n[build]\n'
            'language = "rust"\nedition = "2021"\ntarget = "host"\nnetwork = false\n'
            '[permissions]\nrequested = []\n\n[effects]\ndeclared = ["read"]\n'
            '[dependencies]\npolicy = "locked-offline"\nlockfile = "Cargo.lock"\n',
            encoding="utf-8")
        (self.project / "Cargo.toml").write_text(
            '[package]\nname = "alpha_example_component"\nversion = "0.1.0"\n'
            'edition = "2021"\nlicense = "UNLICENSED"\n\n[lib]\n'
            'crate-type = ["rlib"]\n\n[dependencies]\n', encoding="utf-8")
        (self.project / "Cargo.lock").write_text("version = 4\n", encoding="utf-8")
        (self.project / "src" / "lib.rs").write_text("pub fn answer() -> u32 { 42 }\n", encoding="utf-8")
        self.registry = self.base / "registry.json"
        register_component(self.project, self.components, self.registry)
        self.artifacts = self.base / "artifacts"
        self.artifacts.mkdir()
        self.artifact = self.artifacts / "component.rlib"
        self.artifact.write_bytes(elf64() + b"fixture")
        self.digest = hashlib.sha256(self.artifact.read_bytes()).hexdigest()
        from alpha_component_registry import _tree_digest
        source_digest, _, _ = _tree_digest(self.project)
        self.evidence = self.base / "evidence"
        self.evidence.mkdir()
        artifact_record = {
            "schema_version": 1, "component_id": "org.jazbelx.example",
            "version": "0.1.0", "source_sha256": source_digest,
            "target_triple": "x86_64-unknown-linux-gnu", "artifact_format": "elf64",
            "artifact_size": self.artifact.stat().st_size, "artifact_sha256": self.digest,
            "abi_profile_sha256": "b" * 64, "build_executed": False,
            "artifact_executed": False, "installed": False,
        }
        build_record = {
            "schema_version": 1, "component_id": "org.jazbelx.example",
            "version": "0.1.0", "source_sha256": source_digest,
            "target_triple": artifact_record["target_triple"],
            "artifact_sha256": self.digest, "abi_profile_sha256": "b" * 64,
            "toolchain_sha256": "d" * 64, "build_executed": True,
            "isolation_verified": True, "toolchain_verified": True,
        }
        (self.evidence / "artifact.json").write_text(json.dumps(artifact_record), encoding="utf-8")
        (self.evidence / "build_record.json").write_text(json.dumps(build_record), encoding="utf-8")
        self.output = self.base / "packages" / "example.alpha.zip"
        (self.base / "packages").mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def build(self):
        return build_package(
            component_dir=self.project, components_root=self.components,
            registry_path=self.registry, artifact_path=self.artifact,
            artifact_evidence_path=self.evidence / "artifact.json",
            build_record_path=self.evidence / "build_record.json",
            output_path=self.output)

    def test_creates_package_with_manifest_source_artifact_and_evidence(self):
        result = self.build()
        self.assertEqual(result["status"], "PACKAGE_PREPARED")
        self.assertFalse(result["installed"])
        with zipfile.ZipFile(self.output) as archive:
            names = set(archive.namelist())
            self.assertIn("META/manifest.json", names)
            self.assertIn("source/component.toml", names)
            self.assertIn("source/src/lib.rs", names)
            self.assertIn("payload/component.bin", names)
            manifest = json.loads(archive.read("META/manifest.json"))
            self.assertEqual(manifest["artifact_sha256"], self.digest)
            self.assertEqual(manifest["package_state"], "PREPARED_NOT_INSTALLED")

    def test_package_bytes_are_reproducible_for_identical_inputs(self):
        first = self.build()
        second_path = self.base / "packages" / "second.alpha.zip"
        second = build_package(
            component_dir=self.project, components_root=self.components,
            registry_path=self.registry, artifact_path=self.artifact,
            artifact_evidence_path=self.evidence / "artifact.json",
            build_record_path=self.evidence / "build_record.json",
            output_path=second_path)
        self.assertEqual(first["sha256"], second["sha256"])
        self.assertEqual(self.output.read_bytes(), second_path.read_bytes())

    def test_inspector_accepts_package_without_extracting_or_authorizing_it(self):
        self.build()
        result = inspect_package(str(self.output))
        self.assertEqual(result["status"], "STRUCTURALLY_VALID_UNTRUSTED")
        self.assertFalse(result["signature_verified"])
        self.assertFalse(result["trusted_provenance_verified"])
        self.assertFalse(result["install_permitted"])

    def test_inspector_rejects_path_traversal_entry(self):
        malicious = self.base / "packages" / "malicious.alpha.zip"
        with zipfile.ZipFile(malicious, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("../escape", b"bad")
        with self.assertRaises(PackageInspectionError):
            inspect_package(str(malicious))

    def test_inspector_rejects_artifact_tampering(self):
        self.build()
        rewritten = self.base / "packages" / "tampered.alpha.zip"
        with zipfile.ZipFile(self.output, "r") as source, zipfile.ZipFile(rewritten, "w", compression=zipfile.ZIP_STORED) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "payload/component.bin": data += b"tamper"
                target.writestr(item, data)
        with self.assertRaises(PackageInspectionError):
            inspect_package(str(rewritten))
    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL is required for Ed25519 tests")
    def test_ed25519_signature_verifies_only_for_trusted_key_and_exact_package(self):
        self.build()
        keys = self.base / "trusted-keys"
        keys.mkdir()
        private_key = keys / "test-private.pem"
        public_key = keys / "test-public.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private_key)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)], check=True)
        os.chmod(private_key, 0o600)
        der = subprocess.run(["openssl", "pkey", "-pubin", "-in", str(public_key), "-outform", "DER"], check=True, stdout=subprocess.PIPE).stdout
        fingerprint = hashlib.sha256(der).hexdigest()
        package_digest = hashlib.sha256(self.output.read_bytes()).hexdigest()
        with zipfile.ZipFile(self.output, "r") as archive:
            manifest_digest = hashlib.sha256(archive.read("META/manifest.json")).hexdigest()
        key_id = "jazbelx-test-2026"
        payload = (b"ALPHA-COMPONENT-PACKAGE-SIGNATURE-V1\n" + key_id.encode("ascii") + b"\n" +
                   package_digest.encode("ascii") + b"\n" + manifest_digest.encode("ascii") + b"\n")
        payload_path = self.base / "payload.bin"
        signature_path = self.base / "signature.bin"
        payload_path.write_bytes(payload)
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(private_key), "-rawin",
                        "-in", str(payload_path), "-out", str(signature_path)], check=True)
        envelope_path = self.base / "package.sig.json"
        envelope_path.write_text(json.dumps({
            "schema_version": 1, "algorithm": "Ed25519", "key_id": key_id,
            "package_sha256": package_digest, "manifest_sha256": manifest_digest,
            "signature_base64": base64.b64encode(signature_path.read_bytes()).decode("ascii")
        }), encoding="utf-8")
        trust_path = self.base / "trust.json"
        trust_path.write_text(json.dumps({
            "schema_version": 1, "key_directory": str(keys),
            "keys": [{"key_id": key_id, "status": "trusted",
                      "public_key_path": str(public_key), "sha256_der": fingerprint}]
        }), encoding="utf-8")
        result = verify_package_signature(str(self.output), str(envelope_path), str(trust_path))
        self.assertEqual(result["status"], "SIGNATURE_VALID")
        self.assertTrue(result["signature_verified"])
        self.assertFalse(result["install_permitted"])

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL is required for Ed25519 tests")
    def test_ed25519_signature_rejects_package_byte_tampering(self):
        self.build()
        keys = self.base / "trusted-keys"
        keys.mkdir()
        private_key = keys / "private.pem"
        public_key = keys / "public.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(private_key)], check=True)
        subprocess.run(["openssl", "pkey", "-in", str(private_key), "-pubout", "-out", str(public_key)], check=True)
        der = subprocess.run(["openssl", "pkey", "-pubin", "-in", str(public_key), "-outform", "DER"], check=True, stdout=subprocess.PIPE).stdout
        fingerprint = hashlib.sha256(der).hexdigest()
        package_digest = hashlib.sha256(self.output.read_bytes()).hexdigest()
        with zipfile.ZipFile(self.output, "r") as archive:
            manifest_digest = hashlib.sha256(archive.read("META/manifest.json")).hexdigest()
        key_id = "jazbelx-test-tamper"
        payload = (b"ALPHA-COMPONENT-PACKAGE-SIGNATURE-V1\n" + key_id.encode("ascii") + b"\n" +
                   package_digest.encode("ascii") + b"\n" + manifest_digest.encode("ascii") + b"\n")
        payload_path = self.base / "payload.bin"
        signature_path = self.base / "signature.bin"
        payload_path.write_bytes(payload)
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(private_key), "-rawin",
                        "-in", str(payload_path), "-out", str(signature_path)], check=True)
        envelope_path = self.base / "package.sig.json"
        envelope_path.write_text(json.dumps({
            "schema_version": 1, "algorithm": "Ed25519", "key_id": key_id,
            "package_sha256": package_digest, "manifest_sha256": manifest_digest,
            "signature_base64": base64.b64encode(signature_path.read_bytes()).decode("ascii")
        }), encoding="utf-8")
        trust_path = self.base / "trust.json"
        trust_path.write_text(json.dumps({
            "schema_version": 1, "key_directory": str(keys),
            "keys": [{"key_id": key_id, "status": "trusted",
                      "public_key_path": str(public_key), "sha256_der": fingerprint}]
        }), encoding="utf-8")
        self.output.write_bytes(self.output.read_bytes() + b"tampered")
        with self.assertRaises(SignatureError):
            verify_package_signature(str(self.output), str(envelope_path), str(trust_path))

    def test_provenance_verifier_rejects_legacy_unsigned_build_record(self):
        self.build()
        with self.assertRaises(ProvenanceError):
            verify_build_provenance(
                str(self.output),
                str(self.base / "missing-attestation.json"),
                str(self.base / "missing-trust-store.json"))

    def test_rejects_modified_source_after_registration(self):
        (self.project / "src" / "lib.rs").write_text("tampered\n", encoding="utf-8")
        with self.assertRaises(PackageError):
            self.build()

    def test_rejects_artifact_bytes_that_do_not_match_evidence(self):
        self.artifact.write_bytes(elf64() + b"tampered")
        with self.assertRaises(PackageError):
            self.build()

    def test_refuses_overwrite_and_output_inside_component(self):
        self.build()
        with self.assertRaises(PackageError):
            self.build()
        nested = self.project / "package.zip"
        with self.assertRaises(PackageError):
            build_package(
                component_dir=self.project, components_root=self.components,
                registry_path=self.registry, artifact_path=self.artifact,
                artifact_evidence_path=self.evidence / "artifact.json",
                build_record_path=self.evidence / "build_record.json",
                output_path=nested)


if __name__ == "__main__":
    unittest.main()
