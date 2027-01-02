"""Reverse-mode autodiff correctness tests."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.autograd import (
    AutogradError, GradTensor, add, matmul, mean, multiply, relu, sum_all,
)


class AutogradTests(unittest.TestCase):
    def test_elementwise_product_gradient(self):
        x = GradTensor.from_values((3,), [2, -3, 4], requires_grad=True)
        y = GradTensor.from_values((3,), [5, 2, -1], requires_grad=True)
        mean(multiply(x, y)).backward()
        for actual, expected in zip(x.grad, (5 / 3, 2 / 3, -1 / 3)):
            self.assertAlmostEqual(actual, expected, places=14)
        for actual, expected in zip(y.grad, (2 / 3, -1.0, 4 / 3)):
            self.assertAlmostEqual(actual, expected, places=14)

    def test_matmul_gradients(self):
        a = GradTensor.from_values((2, 2), [1, 2, 3, 4], requires_grad=True)
        b = GradTensor.from_values((2, 1), [5, 6], requires_grad=True)
        sum_all(matmul(a, b)).backward()
        self.assertEqual(a.grad, (5.0, 6.0, 5.0, 6.0))
        self.assertEqual(b.grad, (4.0, 6.0))

    def test_shared_graph_accumulates_gradients(self):
        x = GradTensor.from_values((1,), [3], requires_grad=True)
        y = add(x, x)
        sum_all(multiply(y, y)).backward()
        self.assertEqual(x.grad, (24.0,))

    def test_relu_gradient_at_and_around_zero(self):
        x = GradTensor.from_values((4,), [-2, 0, 3, 4], requires_grad=True)
        sum_all(relu(x)).backward()
        self.assertEqual(x.grad, (0.0, 0.0, 1.0, 1.0))

    def test_non_scalar_requires_explicit_seed_gradient(self):
        x = GradTensor.from_values((2,), [1, 2], requires_grad=True)
        with self.assertRaises(AutogradError):
            x.backward()
        x.backward((2, 3))
        self.assertEqual(x.grad, (2.0, 3.0))

    def test_gradient_accumulates_across_backward_calls_and_can_reset(self):
        x = GradTensor.from_values((1,), [2], requires_grad=True)
        y = multiply(x, x)
        y.backward()
        y.backward()
        self.assertEqual(x.grad, (8.0,))
        x.zero_grad()
        self.assertIsNone(x.grad)

    def test_invalid_shapes_and_non_finite_values(self):
        with self.assertRaises(AutogradError):
            add(GradTensor.from_values((2,), [1, 2]), GradTensor.from_values((1,), [1]))
        with self.assertRaises(AutogradError):
            GradTensor.from_values((1,), [float("nan")])

    def test_mean_gradient_is_normalized(self):
        x = GradTensor.from_values((2, 2), [1, 2, 3, 4], requires_grad=True)
        mean(x).backward()
        self.assertEqual(x.grad, (0.25, 0.25, 0.25, 0.25))


if __name__ == "__main__":
    unittest.main()
