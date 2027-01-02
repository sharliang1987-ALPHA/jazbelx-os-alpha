import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.architecture import (
    ArchitectureError, build_decoder_parameters, expected_parameter_shapes,
    validate_architecture,
)
from alpha.neural_core.tensor import Tensor


def config(**changes):
    value = {
        "schema": "alpha.neural-architecture.v1",
        "model_id": "alpha-bootstrap",
        "tokenizer_fingerprint": "a" * 64,
        "vocab_size": 259,
        "hidden_size": 8,
        "num_layers": 2,
        "num_heads": 2,
        "intermediate_size": 16,
        "max_sequence_length": 128,
    }
    value.update(changes)
    return value


class ArchitectureTests(unittest.TestCase):
    def test_inventory_is_deterministic_and_complete(self):
        shapes = expected_parameter_shapes(config())
        self.assertEqual(shapes["embedding"], (259, 8))
        self.assertEqual(shapes["layers.0.q.weight"], (8, 8))
        self.assertEqual(shapes["layers.1.ff1.weight"], (16, 8))
        self.assertEqual(shapes["output.weight"], (259, 8))
        self.assertEqual(len(shapes), 1 + 2 * 16 + 2)

    def test_rejects_invalid_dimensions_and_schema(self):
        for changes in (
            {"num_heads": 3}, {"hidden_size": 0}, {"num_layers": -1},
            {"tokenizer_fingerprint": "bad"}, {"schema": "unknown"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ArchitectureError):
                validate_architecture(config(**changes))

    def test_assembles_decoder_arguments(self):
        cfg = config(num_layers=1)
        weights = {
            name: Tensor(shape, tuple(0.0 for _ in range(__import__("math").prod(shape))))
            for name, shape in expected_parameter_shapes(cfg).items()
        }
        assembled = build_decoder_parameters(weights, cfg)
        self.assertEqual(assembled["embedding_table"].shape, (259, 8))
        self.assertEqual(len(assembled["blocks"]), 1)
        self.assertEqual(assembled["blocks"][0]["heads"], 2)
        self.assertEqual(assembled["output_weight"].shape, (259, 8))

    def test_rejects_missing_or_misshaped_weights(self):
        cfg = config(num_layers=1)
        expected = expected_parameter_shapes(cfg)
        weights = {
            name: Tensor(shape, tuple(0.0 for _ in range(__import__("math").prod(shape))))
            for name, shape in expected.items()
        }
        missing = dict(weights)
        missing.pop("output.bias")
        with self.assertRaises(ArchitectureError):
            build_decoder_parameters(missing, cfg)
        wrong = dict(weights)
        wrong["embedding"] = Tensor((259, 7), tuple(0.0 for _ in range(259 * 7)))
        with self.assertRaises(ArchitectureError):
            build_decoder_parameters(wrong, cfg)


if __name__ == "__main__":
    unittest.main()
