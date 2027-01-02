"""End-to-end forward, loss, and parameter-update tests for ALPHA's own model."""
from pathlib import Path
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import (
    AutogradError, GradTensor, decoder_language_model, next_token_loss,
)
from alpha.neural_core.optim import AdamW


class LanguageModelTests(unittest.TestCase):
    def make_parameters(self):
        def parameter(shape, values):
            return GradTensor.from_values(shape, values, requires_grad=True)
        embedding = parameter((4, 2), [
            0.05, 0.02, 0.1, -0.03, -0.04, 0.08, 0.03, 0.06,
        ])
        block = {
            "heads": 1,
            "q_weight": parameter((2, 2), [0.12, 0.03, -0.04, 0.09]),
            "k_weight": parameter((2, 2), [0.08, -0.02, 0.05, 0.11]),
            "v_weight": parameter((2, 2), [0.1, 0.04, -0.03, 0.07]),
            "o_weight": parameter((2, 2), [0.09, 0.02, 0.01, 0.08]),
            "ff1_weight": parameter((3, 2), [0.1, 0.02, -0.04, 0.08, 0.03, 0.06]),
            "ff2_weight": parameter((2, 3), [0.05, 0.03, -0.02, 0.04, 0.07, 0.01]),
            "norm1_weight": parameter((2,), [1.0, 1.0]),
            "norm2_weight": parameter((2,), [1.0, 1.0]),
        }
        output_weight = parameter((4, 2), [
            0.03, 0.01, -0.02, 0.04, 0.05, -0.01, 0.02, 0.06,
        ])
        return embedding, block, output_weight

    def test_end_to_end_logits_loss_gradients_and_adamw(self):
        embedding, block, output_weight = self.make_parameters()
        logits = decoder_language_model(
            ((1, 2),), embedding, (block,), output_weight
        )
        self.assertEqual(logits.shape, (1, 2, 4))
        loss = next_token_loss(logits, ((2, 3),))
        self.assertEqual(loss.shape, (1,))
        self.assertTrue(math.isfinite(loss.data[0]))
        loss.backward()
        parameters = [embedding, output_weight, *block.values()]
        for parameter in parameters:
            if isinstance(parameter, GradTensor):
                self.assertIsNotNone(parameter.grad)
                self.assertTrue(all(math.isfinite(value) for value in parameter.grad))
        before = embedding.data
        optimizer = AdamW(parameters, learning_rate=1e-3, weight_decay=0.0)
        optimizer.step()
        self.assertNotEqual(embedding.data, before)
        optimizer.zero_grad()
        self.assertIsNone(embedding.grad)

    def test_rejects_mismatched_targets(self):
        embedding, block, output_weight = self.make_parameters()
        logits = decoder_language_model(((1, 2),), embedding, (block,), output_weight)
        with self.assertRaises(AutogradError):
            next_token_loss(logits, ((2,),))

    def test_empty_block_stack_is_valid(self):
        embedding, _, output_weight = self.make_parameters()
        logits = decoder_language_model(((1, 2),), embedding, (), output_weight)
        self.assertEqual(logits.shape, (1, 2, 4))


if __name__ == "__main__":
    unittest.main()
