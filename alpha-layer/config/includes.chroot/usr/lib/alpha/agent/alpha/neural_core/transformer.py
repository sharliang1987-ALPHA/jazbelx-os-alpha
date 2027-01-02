"""Small decoder-only Transformer building blocks for ALPHA (CPU reference)."""
from __future__ import annotations

import math

from .attention import combine_heads, scaled_dot_product_attention, split_heads
from .tensor import Tensor, TensorError, add, gelu, layer_norm, linear


def token_embedding(token_ids: tuple[tuple[int, ...], ...], table: Tensor) -> Tensor:
    """Look up token IDs in a [vocabulary, width] embedding table."""
    if table.ndim != 2:
        raise TensorError("embedding table must be rank-2")
    if not token_ids or any(not row for row in token_ids):
        raise TensorError("token_ids must contain non-empty batch rows")
    if any(len(row) != len(token_ids[0]) for row in token_ids):
        raise TensorError("token_ids rows must have equal sequence length")
    vocabulary, width = table.shape
    output = []
    for row in token_ids:
        for token_id in row:
            if type(token_id) is not int or token_id < 0 or token_id >= vocabulary:
                raise TensorError("token id is outside embedding vocabulary")
            start = token_id * width
            output.extend(table.data[start:start + width])
    return Tensor((len(token_ids), len(token_ids[0]), width), tuple(output))


def sinusoidal_positions(sequence_length: int, width: int, offset: int = 0) -> Tensor:
    """Return deterministic sinusoidal positions with shape [1, sequence, width]."""
    if (type(sequence_length) is not int or sequence_length <= 0 or
            type(width) is not int or width <= 0 or type(offset) is not int or offset < 0):
        raise TensorError("position dimensions must be positive and offset non-negative")
    values = []
    for position in range(offset, offset + sequence_length):
        row = []
        for feature in range(width):
            pair = feature // 2
            angle = position / (10000.0 ** (2.0 * pair / width))
            row.append(math.sin(angle) if feature % 2 == 0 else math.cos(angle))
        values.extend(row)
    return Tensor((1, sequence_length, width), tuple(values))


def decoder_block(
    tensor: Tensor,
    *,
    heads: int,
    q_weight: Tensor,
    k_weight: Tensor,
    v_weight: Tensor,
    o_weight: Tensor,
    ff1_weight: Tensor,
    ff2_weight: Tensor,
    q_bias: Tensor | None = None,
    k_bias: Tensor | None = None,
    v_bias: Tensor | None = None,
    o_bias: Tensor | None = None,
    ff1_bias: Tensor | None = None,
    ff2_bias: Tensor | None = None,
    norm1_weight: Tensor | None = None,
    norm1_bias: Tensor | None = None,
    norm2_weight: Tensor | None = None,
    norm2_bias: Tensor | None = None,
) -> Tensor:
    """Apply one pre-norm causal decoder block to [batch, sequence, width]."""
    if tensor.ndim != 3:
        raise TensorError("decoder block input must be [batch, sequence, width]")
    width = tensor.shape[-1]
    if type(heads) is not int or heads <= 0 or width % heads:
        raise TensorError("heads must be positive and divide embedding width")

    normalized = layer_norm(tensor, norm1_weight, norm1_bias)
    query = split_heads(linear(normalized, q_weight, q_bias), heads)
    key = split_heads(linear(normalized, k_weight, k_bias), heads)
    value = split_heads(linear(normalized, v_weight, v_bias), heads)
    attended = combine_heads(scaled_dot_product_attention(query, key, value, causal=True))
    attention_output = linear(attended, o_weight, o_bias)
    residual = add(tensor, attention_output)

    normalized = layer_norm(residual, norm2_weight, norm2_bias)
    feed_forward = gelu(linear(normalized, ff1_weight, ff1_bias))
    feed_forward = linear(feed_forward, ff2_weight, ff2_bias)
    return add(residual, feed_forward)



def decoder_language_model(
    token_ids: tuple[tuple[int, ...], ...],
    embedding_table: Tensor,
    blocks: tuple[dict[str, object], ...] | list[dict[str, object]],
    output_weight: Tensor,
    output_bias: Tensor | None = None,
    *,
    position_offset: int = 0,
) -> Tensor:
    """Run the CPU inference decoder and return [batch, sequence, vocabulary] logits."""
    hidden = token_embedding(token_ids, embedding_table)
    _, sequence, width = hidden.shape
    positions = sinusoidal_positions(sequence, width, offset=position_offset)
    if hidden.shape[0] == 1:
        hidden = add(hidden, positions)
    else:
        expanded_positions = Tensor(
            hidden.shape,
            positions.data * hidden.shape[0],
        )
        hidden = add(hidden, expanded_positions)
    for index, parameters in enumerate(blocks):
        if not isinstance(parameters, dict):
            raise TensorError(f"decoder block {index} parameters must be a dictionary")
        hidden = decoder_block(hidden, **parameters)
    return linear(hidden, output_weight, output_bias)
