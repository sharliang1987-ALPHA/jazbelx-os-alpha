"""Tests for verified ALPHA model registration and promotion."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.architecture import expected_parameter_shapes
from alpha.neural_core.registry import ModelRegistry, ModelRegistryError


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


class ModelRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.architecture_path = self.root / "architecture.json"
        self.checkpoint_path = self.root / "checkpoint.json"
        self.registry = ModelRegistry(self.root / "registry.json")
        self.config = {
            "schema": "alpha.neural-architecture.v1",
            "model_id": "alpha-test-small",
            "tokenizer_fingerprint": "a" * 64,
            "vocab_size": 259,
            "hidden_size": 2,
            "num_layers": 1,
            "num_heads": 1,
            "intermediate_size": 3,
            "max_sequence_length": 8,
        }
        self.architecture_path.write_bytes(canonical(self.config))
        self.write_checkpoint(epoch=1)

    def tearDown(self):
        self.temp.cleanup()

    def write_checkpoint(self, *, epoch, corpus="b" * 64):
        parameters = []
        for name, shape in expected_parameter_shapes(self.config).items():
            count = 1
            for dim in shape:
                count *= dim
            parameters.append({"name": name, "shape": list(shape),
                               "data": [0.0] * count})
        payload = {
            "schema": "alpha.training-checkpoint.v1",
            "epoch": epoch,
            "global_step": epoch,
            "corpus_fingerprint": corpus,
            "parameters": parameters,
            "optimizer": {},
        }
        self.checkpoint_path.write_bytes(canonical({
            **payload, "sha256": hashlib.sha256(canonical(payload)).hexdigest()
        }))

    def register(self, loss, epoch=1, parent=None):
        return self.registry.register_candidate(
            architecture_path=self.architecture_path,
            checkpoint_path=self.checkpoint_path,
            corpus_fingerprint="b" * 64,
            validation_loss=loss,
            epoch=epoch,
            parent_version=parent,
        )

    def test_registers_verified_candidate_and_is_idempotent(self):
        first = self.register(1.25)
        second = self.register(1.25)
        self.assertEqual(first, second)
        snapshot = self.registry.snapshot()
        self.assertEqual(len(snapshot["models"]), 1)
        self.assertIsNone(snapshot["champion"])

    def test_promotes_first_candidate_then_only_improvement(self):
        first = self.register(1.25)
        self.assertEqual(self.registry.promote(first), first)
        self.write_checkpoint(epoch=2)
        second = self.register(0.95, epoch=2, parent=first)
        self.assertEqual(self.registry.promote(second), second)
        self.assertEqual(self.registry.snapshot()["champion"], second)

    def test_rejects_non_improving_candidate(self):
        first = self.register(1.0)
        self.registry.promote(first)
        self.write_checkpoint(epoch=2)
        second = self.register(1.1, epoch=2, parent=first)
        with self.assertRaises(ModelRegistryError):
            self.registry.promote(second)

    def test_rejects_checkpoint_tampering_and_wrong_epoch(self):
        self.checkpoint_path.write_text('{"schema":"alpha.training-checkpoint.v1"}')
        with self.assertRaises(ModelRegistryError):
            self.register(1.0)
        self.write_checkpoint(epoch=2)
        with self.assertRaises(ModelRegistryError):
            self.register(1.0, epoch=1)

    def test_rejects_different_corpus_for_comparison(self):
        first = self.register(1.0)
        self.registry.promote(first)
        self.write_checkpoint(epoch=2, corpus="c" * 64)
        second = self.register(0.5, epoch=2, parent=first)
        with self.assertRaises(ModelRegistryError):
            self.registry.promote(second)

    def test_rejects_unknown_parent_and_threshold(self):
        with self.assertRaises(ModelRegistryError):
            self.register(1.0, parent="sha256:unknown")
        first = self.register(1.0)
        with self.assertRaises(ModelRegistryError):
            self.registry.promote(first, max_validation_loss=0.5)

    def test_rejects_invalid_metrics(self):
        for value in (-1.0, float("nan"), True):
            with self.assertRaises(ModelRegistryError):
                self.register(value)
        with self.assertRaises(ModelRegistryError):
            self.register(1.0, epoch=0)


if __name__ == "__main__":
    unittest.main()
