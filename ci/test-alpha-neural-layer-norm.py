"""Gradient checks for differentiable layer normalization."""
from pathlib import Path
import sys
import unittest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import AutogradError, GradTensor, layer_norm, sum_all

class LayerNormTests(unittest.TestCase):
    def test_forward_and_affine_parameter_gradients(self):
        x = GradTensor.from_values((2, 2), [1.0, 3.0, 2.0, 6.0], requires_grad=True)
        w = GradTensor.from_values((2,), [2.0, 0.5], requires_grad=True)
        b = GradTensor.from_values((2,), [0.1, -0.2], requires_grad=True)
        y = layer_norm(x, w, b)
        self.assertAlmostEqual(y.data[0], -1.89999, places=4)
        self.assertAlmostEqual(y.data[1], 0.2999975, places=4)
        sum_all(y).backward()
        self.assertAlmostEqual(w.grad[0], -1.99999, places=4)
        self.assertAlmostEqual(w.grad[1], 1.99999, places=4)
        self.assertEqual(b.grad, (2.0, 2.0))
        for value in x.grad: self.assertAlmostEqual(value, 0.0, delta=1e-5)

    def test_input_gradient_matches_finite_difference(self):
        x = GradTensor.from_values((1, 3), [0.2, 1.1, -0.4], requires_grad=True)
        weights = GradTensor.from_values((3,), [1.2, -0.7, 0.3])
        bias = GradTensor.from_values((3,), [0.1, 0.2, -0.1])
        y = layer_norm(x, weights, bias)
        y.backward((0.3, -0.2, 0.5))
        analytic = x.grad[0]
        delta = 1e-5
        plus = list(x.data); plus[0] += delta
        minus = list(x.data); minus[0] -= delta
        yp = layer_norm(GradTensor.from_values((1, 3), plus), weights, bias)
        ym = layer_norm(GradTensor.from_values((1, 3), minus), weights, bias)
        numeric = sum((p - m) * g for p, m, g in zip(yp.data, ym.data, (0.3, -0.2, 0.5))) / (2 * delta)
        self.assertAlmostEqual(analytic, numeric, places=5)

    def test_rejects_invalid_parameters(self):
        x = GradTensor.from_values((2, 3), [1, 2, 3, 4, 5, 6])
        with self.assertRaises(AutogradError): layer_norm(x, GradTensor.from_values((2,), [1, 1]))
        with self.assertRaises(AutogradError): layer_norm(x, epsilon=0)

if __name__ == "__main__": unittest.main()
