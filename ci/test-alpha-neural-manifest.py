#!/usr/bin/env python3
"""N0 model manifest contract tests; stdlib only."""
from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] /
          "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/neural_core/manifest.py")
SPEC = importlib.util.spec_from_file_location("alpha_neural_manifest", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

def fixture():
    payload = b"ALPHA neural core deterministic fixture"
    return ({
        "schema_version": "alpha.model-manifest.v1",
        "model_id": "alpha-tiny-0.1",
        "architecture": "decoder-only-transformer",
        "architecture_version": "v1",
        "tokenizer_id": "alpha-bpe",
        "tokenizer_version": "v1",
        "weight_format": "alpha-tensor-binary",
        "weight_format_version": "v1",
        "tensor_inventory": [{"name": "layers.0.weight", "shape": [4, 4], "dtype": "f32"}],
        "context_length": 128,
        "parameter_count": 16,
        "quantization": "f32",
        "runtime_features": ["cpu-reference"],
        "files": {"weights.bin": hashlib.sha256(payload).hexdigest()},
    }, payload)

class NeuralManifestTests(unittest.TestCase):
    def test_accepts_valid_manifest(self):
        manifest, _ = fixture()
        result = MODULE.validate_manifest(manifest)
        self.assertEqual(result["model_id"], "alpha-tiny-0.1")

    def test_rejects_unknown_or_missing_fields(self):
        manifest, _ = fixture()
        manifest["remote_fallback"] = True
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)
        manifest.pop("remote_fallback")
        manifest.pop("quantization")
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)

    def test_rejects_invalid_tensor_shapes_and_duplicate_names(self):
        manifest, _ = fixture()
        manifest["tensor_inventory"][0]["shape"] = [4, 0]
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)
        manifest, _ = fixture()
        manifest["tensor_inventory"].append(dict(manifest["tensor_inventory"][0]))
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)

    def test_rejects_path_traversal_and_invalid_hash(self):
        manifest, _ = fixture()
        manifest["files"] = {"../weights.bin": "0" * 64}
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)
        manifest, _ = fixture()
        manifest["files"]["weights.bin"] = "not-a-hash"
        with self.assertRaises(MODULE.ModelManifestError):
            MODULE.validate_manifest(manifest)

    def test_verifies_artifact_hash(self):
        manifest, payload = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "weights.bin").write_bytes(payload)
            result = MODULE.verify_artifacts(manifest, tmp)
            self.assertEqual(result["weights.bin"], manifest["files"]["weights.bin"])

    def test_rejects_corrupt_and_missing_artifacts(self):
        manifest, _ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "weights.bin").write_bytes(b"corrupt")
            with self.assertRaises(MODULE.ModelManifestError):
                MODULE.verify_artifacts(manifest, tmp)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(MODULE.ModelManifestError):
                MODULE.verify_artifacts(manifest, tmp)

    def test_rejects_symlink_escape(self):
        manifest, payload = fixture()
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            (Path(outside) / "weights.bin").write_bytes(payload)
            (Path(tmp) / "weights.bin").symlink_to(Path(outside) / "weights.bin")
            with self.assertRaises(MODULE.ModelManifestError):
                MODULE.verify_artifacts(manifest, tmp)

if __name__ == "__main__":
    unittest.main()
