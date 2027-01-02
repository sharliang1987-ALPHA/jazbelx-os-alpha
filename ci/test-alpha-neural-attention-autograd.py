"""Gradient and layout tests for differentiable ALPHA attention."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import (
    AutogradError, GradTensor, combine_heads, scaled_dot_product_attention,
    split_heads, sum_all,
)


class DifferentiableAttentionTests(unittest.TestCase):
    def test_head_split_combine_round_trip_and_gradient(self):
        x = GradTensor.from_values((1, 2, 4), range(1, 9), requires_grad=True)
        joined = combine_heads(split_heads(x, 2))
        self.assertEqual(joined.shape, x.shape)
        self.assertEqual(joined.data, x.data)
        sum_all(joined).backward()
        self.assertEqual(x.grad, (1.0,) * 8)

    def test_attention_forward_and_gradients_for_q_k_v(self):
        q = GradTensor.from_values((1, 1, 1, 2), [0.2, -0.1], requires_grad=True)
        k = GradTensor.from_values((1, 1, 2, 2), [0.3, 0.4, -0.2, 0.5], requires_grad=True)
        v = GradTensor.from_values((1, 1, 2, 2), [1.0, 2.0, -1.0, 0.5], requires_grad=True)
        y = scaled_dot_product_attention(q, k, v)
        self.assertEqual(y.shape, (1, 1, 1, 2))
        sum_all(y).backward()
        for tensor in (q, k, v):
            self.assertIsNotNone(tensor.grad)
            self.assertTrue(all(abs(item) < 10.0 for item in tensor.grad))

    def test_query_gradient_matches_finite_difference(self):
        q_values = [0.2, -0.1]
        q = GradTensor.from_values((1, 1, 1, 2), q_values, requires_grad=True)
        k = GradTensor.from_values((1, 1, 2, 2), [0.3, 0.4, -0.2, 0.5])
        v = GradTensor.from_values((1, 1, 2, 1), [1.0, -1.0])
        sum_all(scaled_dot_product_attention(q, k, v)).backward()
        delta = 1e-6
        for index, analytic in enumerate(q.grad):
            plus = q_values.copy(); plus[index] += delta
            minus = q_values.copy(); minus[index] -= delta
            yp = scaled_dot_product_attention(
                GradTensor.from_values((1, 1, 1, 2), plus), k, v).data[0]
            ym = scaled_dot_product_attention(
                GradTensor.from_values((1, 1, 1, 2), minus), k, v).data[0]
            self.assertAlmostEqual(analytic, (yp - ym) / (2 * delta), places=6)

    def test_causal_cache_mask_and_blocked_rejection(self):
        q = GradTensor.from_values((1, 1, 1, 1), [0.0])
        k = GradTensor.from_values((1, 1, 3, 1), [0.0, 0.0, 0.0])
        v = GradTensor.from_values((1, 1, 3, 1), [2.0, 4.0, 8.0])
        result = scaled_dot_product_attention(q, k, v, causal=True)
        self.assertAlmostEqual(result.data[0], 14.0 / 3.0)
        blocked = GradTensor.from_values((1, 3), [0, 0, 0])
        with self.assertRaises(AutogradError):
            scaled_dot_product_attention(q, k, v, mask=blocked)


if __name__ == "__main__":
    unittest.main()
