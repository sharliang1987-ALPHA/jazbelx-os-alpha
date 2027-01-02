"""Differentiable stable cross-entropy tests for ALPHA."""
from pathlib import Path
import sys
import unittest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import AutogradError, GradTensor, cross_entropy

class CrossEntropyTests(unittest.TestCase):
    def test_known_loss_and_gradient(self):
        logits = GradTensor.from_values((1, 3), [2.0, 1.0, 0.0], requires_grad=True)
        loss = cross_entropy(logits, (0,))
        self.assertAlmostEqual(loss.data[0], 0.4076059644, places=8)
        loss.backward()
        self.assertAlmostEqual(sum(logits.grad), 0.0, places=12)
        self.assertAlmostEqual(logits.grad[0], -0.3347590442, places=8)

    def test_mean_over_rows(self):
        logits = GradTensor.from_values((2, 2), [0.0, 0.0, 0.0, 0.0], requires_grad=True)
        loss = cross_entropy(logits, (0, 1))
        self.assertAlmostEqual(loss.data[0], 0.69314718056, places=10)
        loss.backward()
        self.assertEqual(logits.grad, (-0.25, 0.25, 0.25, -0.25))

    def test_ignore_index_excludes_loss_and_gradient(self):
        logits = GradTensor.from_values((2, 2), [0.0, 0.0, 9.0, -9.0], requires_grad=True)
        loss = cross_entropy(logits, (1, 99), ignore_index=99)
        self.assertAlmostEqual(loss.data[0], 0.69314718056, places=10)
        loss.backward()
        self.assertEqual(logits.grad, (0.5, -0.5, 0.0, 0.0))

    def test_rejects_invalid_targets_and_empty_selection(self):
        logits = GradTensor.from_values((1, 2), [0.0, 0.0])
        with self.assertRaises(AutogradError): cross_entropy(logits, (2,))
        with self.assertRaises(AutogradError): cross_entropy(logits, (99,), ignore_index=99)
        with self.assertRaises(AutogradError): cross_entropy(logits, (0, 1))

    def test_rejects_wrong_rank_and_non_integer_target(self):
        with self.assertRaises(AutogradError): cross_entropy(GradTensor.from_values((2,), [0.0, 1.0]), (0,))
        with self.assertRaises(AutogradError): cross_entropy(GradTensor.from_values((1, 2), [0.0, 1.0]), (0.0,))

if __name__ == "__main__": unittest.main()
