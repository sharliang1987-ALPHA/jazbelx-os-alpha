"""Gradient and shape tests for ALPHA token and positional embeddings."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import (
    AutogradError, GradTensor, add_position_embeddings, sinusoidal_positions,
    token_embedding, sum_all,
)


class EmbeddingAutogradTests(unittest.TestCase):
    def test_lookup_and_repeated_token_gradient_accumulation(self):
        table = GradTensor.from_values(
            (3, 2), [0.1, 0.2, 0.3, 0.4, 0.5, 0.6], requires_grad=True
        )
        result = token_embedding(((2, 0), (2, 1)), table)
        self.assertEqual(result.shape, (2, 2, 2))
        self.assertEqual(result.data, (0.5, 0.6, 0.1, 0.2, 0.5, 0.6, 0.3, 0.4))
        sum_all(result).backward()
        self.assertEqual(table.grad, (1.0, 1.0, 1.0, 1.0, 2.0, 2.0))

    def test_position_values_and_batch_reduction(self):
        positions = sinusoidal_positions(2, 2)
        self.assertEqual(positions.shape, (1, 2, 2))
        self.assertAlmostEqual(positions.data[0], 0.0)
        self.assertAlmostEqual(positions.data[1], 1.0)
        tokens = GradTensor.from_values((2, 2, 2), [0.0] * 8, requires_grad=True)
        trainable_positions = GradTensor.from_values(
            positions.shape, positions.data, requires_grad=True
        )
        result = add_position_embeddings(tokens, trainable_positions)
        self.assertEqual(result.data, positions.data + positions.data)
        sum_all(result).backward()
        self.assertEqual(tokens.grad, (1.0,) * 8)
        self.assertEqual(trainable_positions.grad, (2.0,) * 4)

    def test_position_offset_matches_suffix(self):
        whole = sinusoidal_positions(4, 4)
        suffix = sinusoidal_positions(2, 4, offset=2)
        self.assertEqual(whole.data[8:16], suffix.data)

    def test_rejects_invalid_ids_and_shapes(self):
        table = GradTensor.from_values((2, 2), [0.0] * 4)
        with self.assertRaises(AutogradError):
            token_embedding(((2,),), table)
        with self.assertRaises(AutogradError):
            token_embedding(((1.0,),), table)
        with self.assertRaises(AutogradError):
            token_embedding(((0,), (0, 1)), table)
        with self.assertRaises(AutogradError):
            add_position_embeddings(
                GradTensor.from_values((1, 2, 2), [0.0] * 4),
                GradTensor.from_values((2, 2, 2), [0.0] * 8),
            )
        with self.assertRaises(AutogradError):
            sinusoidal_positions(0, 2)


if __name__ == "__main__":
    unittest.main()
