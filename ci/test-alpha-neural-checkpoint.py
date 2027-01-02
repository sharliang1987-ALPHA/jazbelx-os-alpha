"""Integrity and architecture-contract tests for inference checkpoint loading."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.checkpoint import CheckpointLoadError, load_inference_weights


def write_checkpoint(path, parameters=None):
    payload = {
        "schema": "alpha.training-checkpoint.v1",
        "epoch": 2,
        "global_step": 8,
        "corpus_fingerprint": "corpus-test",
        "parameters": parameters if parameters is not None else [
            {"name": "embedding", "shape": [2, 2], "data": [0.1, 0.2, 0.3, 0.4]},
            {"name": "projection", "shape": [2, 2], "data": [0.5, 0.6, 0.7, 0.8]},
        ],
        "optimizer": {"schema": "unused-by-inference"},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False, allow_nan=False).encode("utf-8")
    document = {**payload, "sha256": hashlib.sha256(canonical).hexdigest()}
    path.write_text(json.dumps(document), encoding="utf-8")


class InferenceCheckpointTests(unittest.TestCase):
    def test_loads_exact_named_tensors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            write_checkpoint(path)
            weights = load_inference_weights(
                path, {"embedding": (2, 2), "projection": (2, 2)},
                corpus_fingerprint="corpus-test",
            )
            self.assertEqual(tuple(weights), ("embedding", "projection"))
            self.assertEqual(weights["embedding"].data, (0.1, 0.2, 0.3, 0.4))
            self.assertEqual(weights["projection"].shape, (2, 2))

    def test_rejects_digest_fingerprint_and_inventory_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            write_checkpoint(path)
            with self.assertRaises(CheckpointLoadError):
                load_inference_weights(path, {"embedding": (2, 2)}, corpus_fingerprint="wrong")
            with self.assertRaises(CheckpointLoadError):
                load_inference_weights(path, {"embedding": (2, 2)})
            doc = json.loads(path.read_text())
            doc["epoch"] = 3
            path.write_text(json.dumps(doc))
            with self.assertRaises(CheckpointLoadError):
                load_inference_weights(path, {"embedding": (2, 2), "projection": (2, 2)})

    def test_rejects_shape_nonfinite_and_duplicate_names(self):
        cases = [
            [{"name": "embedding", "shape": [4], "data": [1, 2, 3, 4]},
             {"name": "projection", "shape": [2, 2], "data": [1, 2, 3, 4]}],
            [{"name": "embedding", "shape": [2, 2], "data": [1, 2, float("nan"), 4]},
             {"name": "projection", "shape": [2, 2], "data": [1, 2, 3, 4]}],
            [{"name": "embedding", "shape": [2, 2], "data": [1, 2, 3, 4]},
             {"name": "embedding", "shape": [2, 2], "data": [1, 2, 3, 4]}],
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "checkpoint.json"
            for parameters in cases:
                write_checkpoint(path, parameters)
                with self.assertRaises(CheckpointLoadError):
                    load_inference_weights(path, {"embedding": (2, 2), "projection": (2, 2)})

    def test_rejects_invalid_expected_shapes_and_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            with self.assertRaises(CheckpointLoadError):
                load_inference_weights(path, {"embedding": (2, 2)})
            path.write_text("{}")
            with self.assertRaises(CheckpointLoadError):
                load_inference_weights(path, {"embedding": (0, 2)})


if __name__ == "__main__":
    unittest.main()
