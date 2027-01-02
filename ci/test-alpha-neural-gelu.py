"""Gradient checks for ALPHA's differentiable GELU activation."""
from pathlib import Path
import math
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import AutogradError, GradTensor, gelu, sum_all


def reference(value):
    inner = math.sqrt(2.0 / math.pi) * (value + 0.044715 * value ** 3)
    return 0.5 * value * (1.0 + math.tanh(inner))


class GeluTests(unittest.TestCase):
    def test_forward_matches_cpu_reference(self):
        values = (-3.0, -0.5, 0.0, 0.75, 2.0)
        result = gelu(GradTensor.from_values((5,), values))
        for actual, value in zip(result.data, values):
            self.assertAlmostEqual(actual, reference(value), places=12)

    def test_gradient_matches_finite_difference(self):
        values = (-1.2, -0.1, 0.8, 1.7)
        x = GradTensor.from_values((4,), values, requires_grad=True)
        upstream = (0.3, -0.7, 1.1, 0.2)
        gelu(x).backward(upstream)
        delta = 1e-6
        for index, analytic in enumerate(x.grad):
            plus = list(values); plus[index] += delta
            minus = list(values); minus[index] -= delta
            yp = gelu(GradTensor.from_values((4,), plus)).data
            ym = gelu(GradTensor.from_values((4,), minus)).data
            numeric = sum((p - m) * g for p, m, g in zip(yp, ym, upstream)) / (2 * delta)
            self.assertAlmostEqual(analytic, numeric, places=6)

    def test_gradient_accumulates_through_shared_graph(self):
        x = GradTensor.from_values((2,), [0.2, -0.4], requires_grad=True)
        y = gelu(x)
        sum_all(y).backward()
        first = x.grad
        sum_all(y).backward()
        self.assertEqual(x.grad, tuple(2.0 * value for value in first))

    def test_rejects_non_finite_upstream_gradient(self):
        x = GradTensor.from_values((1,), [0.5], requires_grad=True)
        with self.assertRaises(AutogradError):
            gelu(x).backward((float("nan"),))


if __name__ == "__main__":
    unittest.main()
