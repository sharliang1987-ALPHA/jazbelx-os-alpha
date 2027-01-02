"""End-to-end gradient checks for ALPHA's trainable causal decoder block."""
from pathlib import Path
import sys
import math
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import GradTensor, decoder_block, sum_all


class DifferentiableDecoderTests(unittest.TestCase):
    def setUp(self):
        self.source = (0.2, -0.1, 0.4, 0.3, -0.2, 0.5, 0.1, -0.4)
        self.values = {
            "q_weight": (0.2, -0.1, 0.05, 0.15),
            "k_weight": (0.1, 0.08, -0.12, 0.2),
            "v_weight": (0.3, 0.04, 0.1, -0.2),
            "o_weight": (0.15, -0.05, 0.07, 0.18),
            "ff1_weight": (0.1, -0.2, 0.05, 0.08, 0.12, -0.04),
            "ff2_weight": (0.07, 0.11, -0.09, 0.13, 0.04, -0.06),
            "norm1_weight": (1.0, 0.9),
            "norm2_weight": (0.95, 1.05),
        }

    def run_block(self, values, requires_grad):
        shapes = {
            "q_weight": (2, 2), "k_weight": (2, 2),
            "v_weight": (2, 2), "o_weight": (2, 2),
            "ff1_weight": (3, 2), "ff2_weight": (2, 3),
            "norm1_weight": (2,), "norm2_weight": (2,),
        }
        parameters = {
            name: GradTensor.from_values(shapes[name], data, requires_grad=requires_grad)
            for name, data in values.items()
        }
        source = GradTensor.from_values((1, 2, 2), self.source, requires_grad=requires_grad)
        output = decoder_block(
            source, heads=1,
            q_weight=parameters["q_weight"], k_weight=parameters["k_weight"],
            v_weight=parameters["v_weight"], o_weight=parameters["o_weight"],
            ff1_weight=parameters["ff1_weight"], ff2_weight=parameters["ff2_weight"],
            norm1_weight=parameters["norm1_weight"], norm2_weight=parameters["norm2_weight"],
        )
        return output, source, parameters

    def test_full_block_shape_and_parameter_gradients(self):
        output, source, parameters = self.run_block(self.values, True)
        self.assertEqual(output.shape, (1, 2, 2))
        sum_all(output).backward()
        self.assertIsNotNone(source.grad)
        for parameter in parameters.values():
            self.assertIsNotNone(parameter.grad)
            self.assertTrue(all(math.isfinite(value) for value in parameter.grad))

    def test_query_weight_gradient_matches_finite_difference(self):
        output, _, parameters = self.run_block(self.values, True)
        sum_all(output).backward()
        analytic = parameters["q_weight"].grad[0]
        epsilon = 1e-6
        plus = dict(self.values)
        minus = dict(self.values)
        plus["q_weight"] = (self.values["q_weight"][0] + epsilon,) + self.values["q_weight"][1:]
        minus["q_weight"] = (self.values["q_weight"][0] - epsilon,) + self.values["q_weight"][1:]
        plus_loss = sum(self.run_block(plus, False)[0].data)
        minus_loss = sum(self.run_block(minus, False)[0].data)
        numerical = (plus_loss - minus_loss) / (2 * epsilon)
        self.assertAlmostEqual(analytic, numerical, places=5)


if __name__ == "__main__":
    unittest.main()
