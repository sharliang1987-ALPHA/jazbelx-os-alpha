#!/usr/bin/env python3
"""N1 CPU reference tensor tests; stdlib only."""
from __future__ import annotations

import importlib.util
import math
import sys
import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[1] /
          "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/neural_core/tensor.py")
SPEC = importlib.util.spec_from_file_location("alpha_neural_tensor", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class TensorReferenceTests(unittest.TestCase):
    def test_shape_and_data_validation(self):
        with self.assertRaises(MODULE.TensorError):
            MODULE.Tensor((2, 2), (1.0, 2.0))
        with self.assertRaises(MODULE.TensorError):
            MODULE.Tensor((2, 0), ())
        with self.assertRaises(MODULE.TensorError):
            MODULE.Tensor((1,), (float("nan"),))

    def test_add_and_scale(self):
        left = MODULE.Tensor.from_values((2,), [1, -2])
        right = MODULE.Tensor.from_values((2,), [3, 5])
        self.assertEqual(MODULE.add(left, right).data, (4.0, 3.0))
        self.assertEqual(MODULE.scale(left, 2).data, (2.0, -4.0))

    def test_matmul_known_result(self):
        left = MODULE.Tensor.from_values((2, 3), [1, 2, 3, 4, 5, 6])
        right = MODULE.Tensor.from_values((3, 2), [7, 8, 9, 10, 11, 12])
        result = MODULE.matmul(left, right)
        self.assertEqual(result.shape, (2, 2))
        self.assertEqual(result.data, (58.0, 64.0, 139.0, 154.0))

    def test_matmul_rejects_invalid_rank_and_inner_dimension(self):
        a = MODULE.Tensor.from_values((2, 2), [1, 2, 3, 4])
        with self.assertRaises(MODULE.TensorError):
            MODULE.matmul(MODULE.Tensor.from_values((2,), [1, 2]), a)
        with self.assertRaises(MODULE.TensorError):
            MODULE.matmul(a, MODULE.Tensor.from_values((3, 1), [1, 2, 3]))

    def test_linear_with_bias_and_batched_leading_dimensions(self):
        values = MODULE.Tensor.from_values((2, 2, 3), [1, 2, 3, 4, 5, 6,
                                                          -1, 0, 1, 2, 1, 0])
        weight = MODULE.Tensor.from_values((2, 3), [1, 0, -1, 0, 2, 1])
        bias = MODULE.Tensor.from_values((2,), [0.5, -0.5])
        result = MODULE.linear(values, weight, bias)
        self.assertEqual(result.shape, (2, 2, 2))
        self.assertEqual(result.data, (-1.5, 6.5, -1.5, 15.5,
                                       -1.5, -0.5, 2.5, 3.5))

    def test_linear_rejects_bad_dimensions(self):
        x = MODULE.Tensor.from_values((2, 3), [1, 2, 3, 4, 5, 6])
        w = MODULE.Tensor.from_values((4, 2), [1] * 8)
        with self.assertRaises(MODULE.TensorError):
            MODULE.linear(x, w)
        with self.assertRaises(MODULE.TensorError):
            MODULE.linear(x, MODULE.Tensor.from_values((2, 3), [1] * 6),
                          MODULE.Tensor.from_values((3,), [0] * 3))

    def test_layer_norm_rows_and_affine_parameters(self):
        x = MODULE.Tensor.from_values((2, 2), [1, 3, 2, 6])
        result = MODULE.layer_norm(x, eps=1e-12)
        self.assertAlmostEqual(result.data[0], -1.0)
        self.assertAlmostEqual(result.data[1], 1.0)
        self.assertAlmostEqual(result.data[2], -1.0)
        self.assertAlmostEqual(result.data[3], 1.0)
        weight = MODULE.Tensor.from_values((2,), [2, 3])
        bias = MODULE.Tensor.from_values((2,), [1, -1])
        affine = MODULE.layer_norm(x, weight, bias, eps=1e-12)
        self.assertAlmostEqual(affine.data[0], -1.0)
        self.assertAlmostEqual(affine.data[1], 2.0)

    def test_layer_norm_rejects_invalid_parameters(self):
        x = MODULE.Tensor.from_values((1, 2), [1, 2])
        with self.assertRaises(MODULE.TensorError):
            MODULE.layer_norm(x, eps=0)
        with self.assertRaises(MODULE.TensorError):
            MODULE.layer_norm(x, weight=MODULE.Tensor.from_values((3,), [1, 1, 1]))

    def test_gelu_reference_values(self):
        x = MODULE.Tensor.from_values((5,), [-2, -1, 0, 1, 2])
        result = MODULE.gelu(x)
        expected = (-0.045402, -0.158808, 0.0, 0.841192, 1.954598)
        for actual, reference in zip(result.data, expected):
            self.assertAlmostEqual(actual, reference, places=5)

    def test_transpose_and_relu(self):
        tensor = MODULE.Tensor.from_values((2, 3), [-1, 2, -3, 4, -5, 6])
        self.assertEqual(MODULE.transpose(tensor).shape, (3, 2))
        self.assertEqual(MODULE.transpose(tensor).data, (-1.0, 4.0, 2.0, -5.0, -3.0, 6.0))
        self.assertEqual(MODULE.relu(tensor).data, (0.0, 2.0, 0.0, 4.0, 0.0, 6.0))

    def test_softmax_is_stable_and_normalized_per_row(self):
        tensor = MODULE.Tensor.from_values((2, 3), [1000, 1001, 1002, -1000, -1001, -1002])
        result = MODULE.softmax(tensor)
        self.assertTrue(all(math.isfinite(value) for value in result.data))
        for start in (0, 3):
            self.assertAlmostEqual(sum(result.data[start:start + 3]), 1.0)
        self.assertGreater(result.data[2], result.data[1])

    def test_softmax_singleton_and_shape_preservation(self):
        tensor = MODULE.Tensor.from_values((2, 1), [9, -9])
        result = MODULE.softmax(tensor)
        self.assertEqual(result.shape, (2, 1))
        self.assertEqual(result.data, (1.0, 1.0))


if __name__ == "__main__":
    unittest.main()
