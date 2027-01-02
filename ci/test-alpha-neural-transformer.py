"""Tests for ALPHA decoder-only Transformer reference building blocks."""
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.tensor import Tensor, TensorError
from alpha.neural_core.transformer import decoder_block, decoder_language_model, sinusoidal_positions, token_embedding


class TransformerTests(unittest.TestCase):
    def test_token_embedding_lookup_and_shape(self):
        table = Tensor.from_values((3, 2), [1, 2, 3, 4, 5, 6])
        result = token_embedding(((2, 0), (1, 2)), table)
        self.assertEqual(result.shape, (2, 2, 2))
        self.assertEqual(result.data, (5, 6, 1, 2, 3, 4, 5, 6))

    def test_token_embedding_rejects_invalid_ids_and_table(self):
        table = Tensor.zeros((3, 2))
        with self.assertRaises(TensorError):
            token_embedding(((3,),), table)
        with self.assertRaises(TensorError):
            token_embedding(((1.0,),), table)
        with self.assertRaises(TensorError):
            token_embedding(((1,),), Tensor.zeros((2, 2, 2)))

    def test_sinusoidal_positions_are_deterministic_and_offset(self):
        first = sinusoidal_positions(3, 4)
        again = sinusoidal_positions(3, 4)
        shifted = sinusoidal_positions(2, 4, offset=1)
        self.assertEqual(first, again)
        self.assertEqual(first.data[4:8], shifted.data[:4])
        self.assertEqual(first.shape, (1, 3, 4))

    def test_positions_reject_invalid_dimensions(self):
        for args in ((0, 4, 0), (2, 0, 0), (2, 4, -1)):
            with self.assertRaises(TensorError):
                sinusoidal_positions(*args)

    @staticmethod
    def zero_weights(width=4, hidden=8):
        return dict(
            heads=2,
            q_weight=Tensor.zeros((width, width)),
            k_weight=Tensor.zeros((width, width)),
            v_weight=Tensor.zeros((width, width)),
            o_weight=Tensor.zeros((width, width)),
            ff1_weight=Tensor.zeros((hidden, width)),
            ff2_weight=Tensor.zeros((width, hidden)),
        )

    def test_inference_language_model_logits_shape(self):
        embedding = Tensor.from_values((4, 2), [0.1, 0.2, 0.3, 0.4,
                                                0.5, 0.6, 0.7, 0.8])
        output = Tensor.from_values((3, 2), [0.2, 0.1, 0.0, 0.3, 0.4, 0.5])
        logits = decoder_language_model(((1, 2),), embedding, (), output)
        self.assertEqual(logits.shape, (1, 2, 3))
        self.assertTrue(all(math.isfinite(value) for value in logits.data))

    def test_inference_language_model_supports_batch(self):
        embedding = Tensor.from_values((4, 2), [0.1, 0.2, 0.3, 0.4,
                                                0.5, 0.6, 0.7, 0.8])
        output = Tensor.from_values((3, 2), [0.2, 0.1, 0.0, 0.3, 0.4, 0.5])
        logits = decoder_language_model(((1, 2), (2, 3)), embedding, (), output)
        self.assertEqual(logits.shape, (2, 2, 3))
        self.assertNotEqual(logits.data[:6], logits.data[6:])

    def test_decoder_block_preserves_shape_and_residual(self):
        source = Tensor.from_values((1, 2, 4), [1, 2, 3, 4, 4, 3, 2, 1])
        result = decoder_block(source, **self.zero_weights())
        self.assertEqual(result.shape, source.shape)
        self.assertEqual(result.data, source.data)

    def test_decoder_block_causal_future_invariance(self):
        weights = self.zero_weights()
        weights.update(
            q_weight=Tensor.from_values((4, 4), [0.1] * 16),
            k_weight=Tensor.from_values((4, 4), [0.2] * 16),
            v_weight=Tensor.from_values((4, 4), [0.1] * 16),
            o_weight=Tensor.from_values((4, 4), [0.1] * 16),
            ff1_weight=Tensor.from_values((8, 4), [0.05] * 32),
            ff2_weight=Tensor.from_values((4, 8), [0.05] * 32),
        )
        left = Tensor.from_values((1, 3, 4), [1, 0, 0, 1, 0, 1, 1, 0, 1, 1, 1, 1])
        right = Tensor.from_values((1, 3, 4), [1, 0, 0, 1, 0, 1, 1, 0, 9, -4, 8, -7])
        out_left = decoder_block(left, **weights)
        out_right = decoder_block(right, **weights)
        self.assertEqual(out_left.data[:8], out_right.data[:8])


if __name__ == "__main__":
    unittest.main()
