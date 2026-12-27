#!/usr/bin/env python3
"""Fail-closed tests for the non-writing ALPHA component install planner."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT / "alpha-layer" / "component-sdk"
sys.path.insert(0, str(SDK))
import alpha_component_install_plan as planner


class InstallPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "components"
        self.root.mkdir()
        self.package = Path(self.temp.name) / "component.alpha.zip"
        self.package.write_bytes(b"fixture")
        self.signature = Path(self.temp.name) / "component.sig.json"
        self.signature.write_text("{}")
        self.attestation = Path(self.temp.name) / "build.attestation.json"
        self.attestation.write_text("{}")

    def tearDown(self):
        self.temp.cleanup()

    def valid_inspection(self):
        return {
            "status": "STRUCTURALLY_VALID_UNTRUSTED",
            "package_sha256": "a" * 64,
            "manifest": {
                "component_id": "org.jazbelx.example",
                "version": "1.2.3",
                "source_sha256": "b" * 64,
                "artifact_sha256": "c" * 64,
                "target_triple": planner.TARGETS.get(planner.platform.machine().lower()),
                "permissions_granted": False,
                "activation_performed": False,
            },
        }

    def test_plan_requires_both_independent_verifiers_and_never_authorizes(self):
        with patch.object(planner, "inspect_package", return_value=self.valid_inspection()), \
             patch.object(planner, "verify_package_signature", return_value={
                 "signature_verified": True, "install_permitted": False, "key_id": "release-key"
             }) as release, \
             patch.object(planner, "verify_build_provenance", return_value={
                 "provenance_signature_verified": True, "install_permitted": False,
                 "build_id": "build-20261226-01", "attestation_key_id": "builder-key"
             }) as provenance:
            before = sorted(p.name for p in self.root.iterdir())
            result = planner.create_install_plan(
                package_path=str(self.package), signature_path=str(self.signature),
                package_trust_store="trust-release.json", attestation_path=str(self.attestation),
                build_trust_store="trust-build.json", components_root=str(self.root))
            after = sorted(p.name for p in self.root.iterdir())
        self.assertEqual(before, after)
        self.assertEqual(result["status"], "READY_FOR_AUTHORIZED_TRANSACTION_REVIEW")
        self.assertTrue(result["signature_verified"])
        self.assertTrue(result["provenance_verified"])
        self.assertFalse(result["install_permitted"])
        self.assertFalse(result["filesystem_modified"])
        self.assertFalse(result["permissions_granted"])
        self.assertFalse(result["activation_performed"])
        release.assert_called_once()
        provenance.assert_called_once()

    def test_rejects_invalid_release_signature(self):
        with patch.object(planner, "inspect_package", return_value=self.valid_inspection()), \
             patch.object(planner, "verify_package_signature", side_effect=planner.SignatureError("bad signature")):
            with self.assertRaises(planner.InstallPlanError):
                planner.create_install_plan(
                    package_path=str(self.package), signature_path=str(self.signature),
                    package_trust_store="trust-release.json", attestation_path=str(self.attestation),
                    build_trust_store="trust-build.json", components_root=str(self.root))

    def test_rejects_invalid_build_provenance(self):
        with patch.object(planner, "inspect_package", return_value=self.valid_inspection()), \
             patch.object(planner, "verify_package_signature", return_value={
                 "signature_verified": True, "install_permitted": False, "key_id": "release-key"
             }), \
             patch.object(planner, "verify_build_provenance", side_effect=planner.ProvenanceError("bad attestation")):
            with self.assertRaises(planner.InstallPlanError):
                planner.create_install_plan(
                    package_path=str(self.package), signature_path=str(self.signature),
                    package_trust_store="trust-release.json", attestation_path=str(self.attestation),
                    build_trust_store="trust-build.json", components_root=str(self.root))

    def test_rejects_existing_version_without_overwrite(self):
        destination = self.root / "org.jazbelx.example" / "1.2.3"
        destination.mkdir(parents=True)
        with patch.object(planner, "inspect_package", return_value=self.valid_inspection()), \
             patch.object(planner, "verify_package_signature", return_value={
                 "signature_verified": True, "install_permitted": False, "key_id": "release-key"
             }), \
             patch.object(planner, "verify_build_provenance", return_value={
                 "provenance_signature_verified": True, "install_permitted": False,
                 "build_id": "build-20261226-01", "attestation_key_id": "builder-key"
             }):
            with self.assertRaises(planner.InstallPlanError):
                planner.create_install_plan(
                    package_path=str(self.package), signature_path=str(self.signature),
                    package_trust_store="trust-release.json", attestation_path=str(self.attestation),
                    build_trust_store="trust-build.json", components_root=str(self.root))

    def test_rejects_symlinked_component_root(self):
        alias = Path(self.temp.name) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(planner.InstallPlanError):
            planner.create_install_plan(
                package_path=str(self.package), signature_path=str(self.signature),
                package_trust_store="trust-release.json", attestation_path=str(self.attestation),
                build_trust_store="trust-build.json", components_root=str(alias))


if __name__ == "__main__":
    unittest.main()
