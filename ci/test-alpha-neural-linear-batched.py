"""Batched/sequence-shape gradient checks for ALPHA's affine layer."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import AutogradError, GradTensor, linear, sum_all


class BatchedLinearTests(unittest.TestCase):
    def test_rank_three_forward_and_gradients(self):
        x = GradTensor.from_values((1, 2, 2), [1.0, 2.0, 3.0, 4.0], requires_grad=True)
        w = GradTensor.from_values((2, 2), [2.0, 1.0, -1.0, 3.0], requires_grad=True)
        b = GradTensor.from_values((2,), [0.5, -0.5], requires_grad=True)
        y = linear(x, w, b)
        self.assertEqual(y.shape, (1, 2, 2))
        self.assertEqual(y.data, (4.5, 4.5, 10.5, 8.5))
        sum_all(y).backward()
        self.assertEqual(x.grad, (1.0, 4.0, 1.0, 4.0))
        self.assertEqual(w.grad, (4.0, 6.0, 4.0, 6.0))
        self.assertEqual(b.grad, (2.0, 2.0))

    def test_batched_weight_gradient_finite_difference(self):
        values = [1.0, 2.0, 3.0, 4.0]
        weight = [0.2, -0.3]
        x = GradTensor.from_values((2, 2), values)
        w = GradTensor.from_values((1, 2), weight, requires_grad=True)
        sum_all(linear(x, w)).backward()
        epsilon = 1e-6
        def objective(first):
            candidate = GradTensor.from_values((1, 2), [first, weight[1]])
            return sum(linear(x, candidate).data)
        numerical = (objective(weight[0] + epsilon) - objective(weight[0] - epsilon)) / (2 * epsilon)
        self.assertAlmostEqual(w.grad[0], numerical, places=6)

    def test_preserves_multiple_leading_dimensions(self):
        x = GradTensor.from_values((2, 3, 2), [1.0] * 12)
        w = GradTensor.from_values((4, 2), [0.0] * 8)
        self.assertEqual(linear(x, w).shape, (2, 3, 4))

    def test_rejects_invalid_shapes(self):
        with self.assertRaises(AutogradError):
            linear(GradTensor.from_values((2,), [1.0, 2.0]),
                   GradTensor.from_values((1, 2), [0.0, 0.0]))
        with self.assertRaises(AutogradError):
            linear(GradTensor.from_values((1, 2, 3), [0.0] * 6),
                   GradTensor.from_values((2, 4), [0.0] * 8))


if __name__ == "__main__":
    unittest.main()
