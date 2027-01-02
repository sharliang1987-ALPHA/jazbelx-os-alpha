"""Tests for deterministic ALPHA trainable parameter initialization."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.architecture import expected_parameter_shapes
from alpha.neural_core.initialization import InitializationError, initialize_parameters
from alpha.neural_core.tokenizer import ByteTokenizer


def config():
    return {
        "schema": "alpha.neural-architecture.v1",
        "model_id": "alpha-init-test",
        "tokenizer_fingerprint": ByteTokenizer().fingerprint,
        "vocab_size": 259,
        "hidden_size": 8,
        "num_layers": 2,
        "num_heads": 2,
        "intermediate_size": 16,
        "max_sequence_length": 32,
    }


class InitializationTests(unittest.TestCase):
    def test_seed_reproduces_identical_named_parameters(self):
        first = initialize_parameters(config(), seed=41)
        second = initialize_parameters(config(), seed=41)
        self.assertEqual(tuple(first), tuple(second))
        for name in first:
            self.assertEqual(first[name].shape, second[name].shape)
            self.assertEqual(first[name].data, second[name].data)

    def test_different_seed_changes_random_weights(self):
        first = initialize_parameters(config(), seed=1)
        second = initialize_parameters(config(), seed=2)
        self.assertNotEqual(first["embedding"].data, second["embedding"].data)

    def test_inventory_and_shapes_match_architecture(self):
        parameters = initialize_parameters(config())
        expected = expected_parameter_shapes(config())
        self.assertEqual(set(parameters), set(expected))
        self.assertEqual({name: value.shape for name, value in parameters.items()}, expected)
        self.assertTrue(all(value.requires_grad for value in parameters.values()))

    def test_biases_zero_and_layer_norm_scales_one(self):
        parameters = initialize_parameters(config())
        for name, parameter in parameters.items():
            if name.endswith(".bias") or name == "output.bias":
                self.assertTrue(all(value == 0.0 for value in parameter.data), name)
            if name.endswith(".norm1.weight") or name.endswith(".norm2.weight"):
                self.assertTrue(all(value == 1.0 for value in parameter.data), name)

    def test_does_not_mutate_global_random_state(self):
        import random
        random.seed(123)
        before = random.getstate()
        initialize_parameters(config(), seed=9)
        self.assertEqual(random.getstate(), before)

    def test_invalid_seed_is_rejected(self):
        with self.assertRaises(InitializationError):
            initialize_parameters(config(), seed=True)

    def test_invalid_architecture_is_rejected(self):
        broken = dict(config())
        broken["hidden_size"] = 7
        with self.assertRaises(InitializationError):
            initialize_parameters(broken)


if __name__ == "__main__":
    unittest.main()
