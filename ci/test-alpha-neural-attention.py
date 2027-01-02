#!/usr/bin/env python3
"""CPU reference tests for ALPHA multi-head attention primitives."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha/neural_core"
sys.path.insert(0, str(CORE.parent.parent.parent.parent.parent.parent.parent.parent))
# Load as a package so relative imports resolve without installing ALPHA.
PACKAGE_ROOT = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(PACKAGE_ROOT))
from alpha.neural_core.tensor import Tensor, TensorError
from alpha.neural_core.attention import split_heads, combine_heads, scaled_dot_product_attention


class AttentionTests(unittest.TestCase):
    def test_split_and_combine_heads_round_trip(self):
        source = Tensor.from_values((1, 2, 4), [1, 2, 3, 4, 5, 6, 7, 8])
        split = split_heads(source, 2)
        self.assertEqual(split.shape, (1, 2, 2, 2))
        self.assertEqual(combine_heads(split), source)

    def test_split_heads_rejects_non_divisible_width(self):
        source = Tensor.from_values((1, 1, 3), [1, 2, 3])
        with self.assertRaises(TensorError):
            split_heads(source, 2)

    def test_attention_uniform_values(self):
        q = Tensor.from_values((1, 1, 1, 2), [0, 0])
        k = Tensor.from_values((1, 1, 2, 2), [1, 0, 0, 1])
        v = Tensor.from_values((1, 1, 2, 2), [2, 4, 6, 8])
        result = scaled_dot_product_attention(q, k, v)
        self.assertEqual(result.shape, (1, 1, 1, 2))
        self.assertAlmostEqual(result.data[0], 4.0)
        self.assertAlmostEqual(result.data[1], 6.0)

    def test_causal_mask_blocks_future_tokens(self):
        q = Tensor.from_values((1, 1, 2, 1), [0, 0])
        k = Tensor.from_values((1, 1, 2, 1), [0, 0])
        v = Tensor.from_values((1, 1, 2, 1), [3, 9])
        result = scaled_dot_product_attention(q, k, v, causal=True)
        self.assertAlmostEqual(result.data[0], 3.0)
        self.assertAlmostEqual(result.data[1], 6.0)

    def test_cached_causal_attention_aligns_to_key_suffix(self):
        q = Tensor.from_values((1, 1, 1, 1), [0])
        k = Tensor.from_values((1, 1, 3, 1), [0, 0, 0])
        v = Tensor.from_values((1, 1, 3, 1), [2, 4, 8])
        result = scaled_dot_product_attention(q, k, v, causal=True)
        self.assertAlmostEqual(result.data[0], 14.0 / 3.0)

    def test_explicit_mask_and_all_blocked_rejection(self):
        q = Tensor.from_values((1, 1, 1, 1), [0])
        k = Tensor.from_values((1, 1, 2, 1), [0, 0])
        v = Tensor.from_values((1, 1, 2, 1), [5, 11])
        mask = Tensor.from_values((1, 2), [1, 0])
        self.assertEqual(scaled_dot_product_attention(q, k, v, mask=mask).data, (5.0,))
        blocked = Tensor.from_values((1, 2), [0, 0])
        with self.assertRaises(TensorError):
            scaled_dot_product_attention(q, k, v, mask=blocked)

    def test_attention_rejects_incompatible_shapes(self):
        q = Tensor.from_values((1, 1, 1, 2), [0, 0])
        k = Tensor.from_values((1, 2, 1, 2), [0, 0, 0, 0])
        v = Tensor.from_values((1, 1, 1, 1), [1])
        with self.assertRaises(TensorError):
            scaled_dot_product_attention(q, k, v)


if __name__ == "__main__":
    unittest.main()
