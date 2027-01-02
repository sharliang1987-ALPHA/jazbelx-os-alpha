"""Reference CPU attention primitives for ALPHA's decoder-only Transformer."""
from __future__ import annotations

import math

from .tensor import Tensor, TensorError


def split_heads(tensor: Tensor, heads: int) -> Tensor:
    """Convert [batch, sequence, width] to [batch, heads, sequence, depth]."""
    if tensor.ndim != 3 or type(heads) is not int or heads <= 0:
        raise TensorError("split_heads requires rank-3 input and positive heads")
    batch, sequence, width = tensor.shape
    if width % heads:
        raise TensorError("embedding width must be divisible by heads")
    depth = width // heads
    output = []
    for batch_index in range(batch):
        for head in range(heads):
            for position in range(sequence):
                start = (batch_index * sequence + position) * width + head * depth
                output.extend(tensor.data[start:start + depth])
    return Tensor((batch, heads, sequence, depth), tuple(output))


def combine_heads(tensor: Tensor) -> Tensor:
    """Convert [batch, heads, sequence, depth] to [batch, sequence, width]."""
    if tensor.ndim != 4:
        raise TensorError("combine_heads requires rank-4 input")
    batch, heads, sequence, depth = tensor.shape
    width = heads * depth
    output = []
    for batch_index in range(batch):
        for position in range(sequence):
            for head in range(heads):
                start = ((batch_index * heads + head) * sequence + position) * depth
                output.extend(tensor.data[start:start + depth])
    return Tensor((batch, sequence, width), tuple(output))


def scaled_dot_product_attention(
    query: Tensor,
    key: Tensor,
    value: Tensor,
    *,
    causal: bool = False,
    mask: Tensor | None = None,
) -> Tensor:
    """Attention over [batch, heads, sequence, depth] tensors.

    A mask contains 1.0 for allowed query/key pairs and 0.0 for blocked pairs.
    A rank-2 mask is shared; a rank-4 mask is per batch and head. Causal mode
    supports cached keys: query positions are aligned to the final query-length
    positions of the key sequence.
    """
    if query.ndim != 4 or key.ndim != 4 or value.ndim != 4:
        raise TensorError("attention inputs must be rank-4 tensors")
    batch, heads, query_length, depth = query.shape
    key_batch, key_heads, key_length, key_depth = key.shape
    value_batch, value_heads, value_length, value_depth = value.shape
    if (batch, heads) != (key_batch, key_heads) or (batch, heads) != (value_batch, value_heads):
        raise TensorError("attention batch and head dimensions must match")
    if depth != key_depth or key_length != value_length:
        raise TensorError("attention query/key depth or key/value length mismatch")
    if query_length <= 0 or key_length <= 0:
        raise TensorError("attention sequence dimensions must be positive")
    if causal and query_length > key_length:
        raise TensorError("causal attention query length cannot exceed key length")
    if mask is not None and mask.shape not in (
        (query_length, key_length),
        (batch, heads, query_length, key_length),
    ):
        raise TensorError("attention mask must be [query,key] or [batch,heads,query,key]")
    if mask is not None and any(item not in (0.0, 1.0) for item in mask.data):
        raise TensorError("attention mask values must be 0.0 or 1.0")

    factor = 1.0 / math.sqrt(depth)
    output = []
    causal_offset = key_length - query_length
    for batch_index in range(batch):
        for head in range(heads):
            q_base = (batch_index * heads + head) * query_length * depth
            k_base = (batch_index * heads + head) * key_length * depth
            v_base = (batch_index * heads + head) * value_length * value_depth
            for q_index in range(query_length):
                scores = []
                allowed = []
                for k_index in range(key_length):
                    is_allowed = True
                    if causal and k_index > causal_offset + q_index:
                        is_allowed = False
                    if mask is not None:
                        if mask.ndim == 2:
                            mask_index = q_index * key_length + k_index
                        else:
                            mask_index = (((batch_index * heads + head) * query_length + q_index)
                                          * key_length + k_index)
                        if mask.data[mask_index] == 0.0:
                            is_allowed = False
                    dot = 0.0
                    for feature in range(depth):
                        dot += (query.data[q_base + q_index * depth + feature] *
                                key.data[k_base + k_index * depth + feature])
                    scores.append(dot * factor if is_allowed else float("-inf"))
                    allowed.append(is_allowed)
                if not any(allowed):
                    raise TensorError("attention mask blocks every key for a query")
                peak = max(score for score in scores if math.isfinite(score))
                weights = [math.exp(score - peak) if ok else 0.0
                           for score, ok in zip(scores, allowed)]
                denominator = sum(weights)
                weights = [weight / denominator for weight in weights]
                for feature in range(value_depth):
                    total = 0.0
                    for k_index, weight in enumerate(weights):
                        total += weight * value.data[v_base + k_index * value_depth + feature]
                    output.append(total)
    return Tensor((batch, heads, query_length, value_depth), tuple(output))
