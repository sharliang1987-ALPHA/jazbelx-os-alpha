"""Gradient checks for ALPHA's differentiable affine layer."""
from pathlib import Path
import sys
import unittest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import AutogradError, GradTensor, linear, sum_all

class LinearTests(unittest.TestCase):
    def test_forward_and_all_parameter_gradients(self):
        x = GradTensor.from_values((2, 2), [1.0, 2.0, -1.0, 3.0], requires_grad=True)
        w = GradTensor.from_values((2, 2), [2.0, -1.0, 0.5, 3.0], requires_grad=True)
        b = GradTensor.from_values((2,), [0.25, -0.5], requires_grad=True)
        y = linear(x, w, b)
        self.assertEqual(y.shape, (2, 2))
        self.assertEqual(y.data, (0.25, 5.5, -4.25, 8.0))
        sum_all(y).backward()
        self.assertEqual(x.grad, (1.5, 2.0, 1.5, 2.0))
        self.assertEqual(w.grad, (0.0, 5.0, 0.0, 5.0))
        self.assertEqual(b.grad, (2.0, 2.0))

    def test_no_bias_and_finite_difference_weight_gradient(self):
        x = GradTensor.from_values((1, 2), [2.0, -3.0])
        w = GradTensor.from_values((1, 2), [0.4, 0.2], requires_grad=True)
        sum_all(linear(x, w)).backward()
        self.assertEqual(w.grad, (2.0, -3.0))

    def test_rejects_invalid_shapes(self):
        x = GradTensor.from_values((1, 2), [1.0, 2.0])
        w = GradTensor.from_values((3, 4), [0.0] * 12)
        with self.assertRaises(AutogradError): linear(x, w)
        with self.assertRaises(AutogradError): linear(x, GradTensor.from_values((1, 2), [0.0, 0.0]), GradTensor.from_values((2,), [0.0, 0.0]))

if __name__ == "__main__": unittest.main()
