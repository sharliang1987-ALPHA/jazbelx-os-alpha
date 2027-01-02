"""Tests for ALPHA's deterministic CPU optimizers."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.autograd import GradTensor
from alpha.neural_core.optim import AdamW, OptimizerError, SGD


class OptimizerTests(unittest.TestCase):
    def test_sgd_updates_parameter_and_zeroes_gradient_on_request(self):
        parameter = GradTensor.from_values((2,), [1, -2], requires_grad=True)
        parameter.grad = (0.5, -1.0)
        optimizer = SGD([parameter], learning_rate=0.1)
        optimizer.step()
        self.assertEqual(parameter.data, (0.95, -1.9))
        self.assertEqual(parameter.grad, (0.5, -1.0))
        optimizer.zero_grad()
        self.assertIsNone(parameter.grad)

    def test_sgd_momentum_accumulates(self):
        parameter = GradTensor.from_values((1,), [1], requires_grad=True)
        optimizer = SGD([parameter], learning_rate=0.1, momentum=0.5)
        parameter.grad = (2.0,)
        optimizer.step()
        parameter.grad = (2.0,)
        optimizer.step()
        self.assertAlmostEqual(parameter.data[0], 0.55)

    def test_adamw_first_step_and_decoupled_decay(self):
        parameter = GradTensor.from_values((1,), [1.0], requires_grad=True)
        parameter.grad = (0.5,)
        optimizer = AdamW([parameter], learning_rate=0.1, weight_decay=0.0)
        optimizer.step()
        self.assertAlmostEqual(parameter.data[0], 0.9, places=7)
        self.assertEqual(optimizer.step_count, 1)

        decayed = GradTensor.from_values((1,), [1.0], requires_grad=True)
        decayed.grad = (0.0,)
        AdamW([decayed], learning_rate=0.1, weight_decay=0.2).step()
        self.assertAlmostEqual(decayed.data[0], 0.98)

    def test_optimizer_skips_parameters_without_gradients(self):
        parameter = GradTensor.from_values((1,), [2], requires_grad=True)
        optimizer = AdamW([parameter])
        optimizer.step()
        self.assertEqual(parameter.data, (2.0,))
        self.assertEqual(optimizer.step_count, 0)

    def test_invalid_parameters_and_hyperparameters_are_rejected(self):
        parameter = GradTensor.from_values((1,), [1], requires_grad=True)
        with self.assertRaises(OptimizerError):
            SGD([], learning_rate=0.1)
        with self.assertRaises(OptimizerError):
            SGD([parameter, parameter], learning_rate=0.1)
        with self.assertRaises(OptimizerError):
            AdamW([parameter], learning_rate=0)
        with self.assertRaises(OptimizerError):
            AdamW([parameter], beta1=1.0)


if __name__ == "__main__":
    unittest.main()
