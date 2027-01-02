"""Small reverse-mode autodiff engine for ALPHA's CPU training path.

Separate from immutable inference Tensor. Supports exact-shape elementwise
operations, rank-2 matmul, reductions and ReLU. No broadcasting, higher
derivatives or GPU execution.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Callable, Iterable, Sequence


class AutogradError(ValueError):
    """Raised for invalid differentiable tensor operations."""


def _count(shape: tuple[int, ...]) -> int:
    if not shape or any(type(dim) is not int or dim <= 0 for dim in shape):
        raise AutogradError("shape must contain positive integer dimensions")
    result = 1
    for dim in shape:
        result *= dim
    return result


@dataclass(slots=True, eq=False)
class GradTensor:
    shape: tuple[int, ...]
    data: tuple[float, ...]
    requires_grad: bool = False
    grad: tuple[float, ...] | None = field(default=None, init=False)
    _parents: tuple["GradTensor", ...] = field(default=(), repr=False, init=False)
    _backward: Callable[[tuple[float, ...]], tuple[tuple[float, ...] | None, ...]] = field(
        default=lambda _gradient: (), repr=False, init=False
    )

    def __post_init__(self) -> None:
        if len(self.data) != _count(self.shape):
            raise AutogradError("data length does not match shape")
        if any(not math.isfinite(value) for value in self.data):
            raise AutogradError("tensor data must be finite")

    @classmethod
    def from_values(cls, shape: Sequence[int], values: Iterable[float],
                    *, requires_grad: bool = False) -> "GradTensor":
        return cls(tuple(shape), tuple(float(value) for value in values), requires_grad)

    def zero_grad(self) -> None:
        self.grad = None

    def backward(self, gradient: Iterable[float] | None = None) -> None:
        if not self.requires_grad:
            raise AutogradError("backward target does not require gradients")
        if gradient is None:
            if len(self.data) != 1:
                raise AutogradError("non-scalar backward requires an explicit gradient")
            initial = (1.0,)
        else:
            initial = tuple(float(value) for value in gradient)
            if len(initial) != len(self.data):
                raise AutogradError("initial gradient shape does not match output")
            if any(not math.isfinite(value) for value in initial):
                raise AutogradError("initial gradient must be finite")

        order: list[GradTensor] = []
        visited: set[int] = set()

        def visit(node: GradTensor) -> None:
            if id(node) in visited:
                return
            visited.add(id(node))
            for parent in node._parents:
                visit(parent)
            order.append(node)

        visit(self)
        gradients: dict[int, tuple[float, ...]] = {id(self): initial}
        for node in reversed(order):
            upstream = gradients.get(id(node))
            if upstream is None:
                continue
            if node.requires_grad:
                node.grad = _accumulate(node.grad, upstream)
            parent_gradients = node._backward(upstream)
            if len(parent_gradients) != len(node._parents):
                raise AutogradError("internal backward graph contract violated")
            for parent, parent_gradient in zip(node._parents, parent_gradients):
                if parent_gradient is None or not parent.requires_grad:
                    continue
                if len(parent_gradient) != len(parent.data):
                    raise AutogradError("backward produced a gradient with invalid shape")
                gradients[id(parent)] = _accumulate(
                    gradients.get(id(parent)), parent_gradient
                )

        for node in order:
            if node.grad is not None and any(not math.isfinite(v) for v in node.grad):
                raise AutogradError("backward produced a non-finite gradient")


def _accumulate(current: tuple[float, ...] | None,
                incoming: tuple[float, ...]) -> tuple[float, ...]:
    return incoming if current is None else tuple(a + b for a, b in zip(current, incoming))


def add(left: GradTensor, right: GradTensor) -> GradTensor:
    if left.shape != right.shape:
        raise AutogradError("add requires identical shapes")
    output = GradTensor(left.shape, tuple(a + b for a, b in zip(left.data, right.data)),
                        left.requires_grad or right.requires_grad)
    output._parents = (left, right)
    output._backward = lambda g: (g, g)
    return output


def multiply(left: GradTensor, right: GradTensor) -> GradTensor:
    if left.shape != right.shape:
        raise AutogradError("multiply requires identical shapes")
    output = GradTensor(left.shape, tuple(a * b for a, b in zip(left.data, right.data)),
                        left.requires_grad or right.requires_grad)
    output._parents = (left, right)
    output._backward = lambda g: (
        tuple(v * b for v, b in zip(g, right.data)),
        tuple(v * a for v, a in zip(g, left.data)),
    )
    return output


def matmul(left: GradTensor, right: GradTensor) -> GradTensor:
    if len(left.shape) != 2 or len(right.shape) != 2:
        raise AutogradError("matmul supports rank-2 tensors only")
    rows, inner = left.shape
    other_inner, columns = right.shape
    if inner != other_inner:
        raise AutogradError("matmul inner dimensions do not match")
    values = tuple(
        sum(left.data[row * inner + k] * right.data[k * columns + col]
            for k in range(inner))
        for row in range(rows) for col in range(columns)
    )
    output = GradTensor((rows, columns), values,
                        left.requires_grad or right.requires_grad)
    output._parents = (left, right)

    def backward(g: tuple[float, ...]):
        grad_left = tuple(
            sum(g[row * columns + col] * right.data[k * columns + col]
                for col in range(columns))
            for row in range(rows) for k in range(inner)
        )
        grad_right = tuple(
            sum(left.data[row * inner + k] * g[row * columns + col]
                for row in range(rows))
            for k in range(inner) for col in range(columns)
        )
        return grad_left, grad_right

    output._backward = backward
    return output


def sum_all(tensor: GradTensor) -> GradTensor:
    output = GradTensor((1,), (sum(tensor.data),), tensor.requires_grad)
    output._parents = (tensor,)
    output._backward = lambda g: ((g[0],) * len(tensor.data),)
    return output


def mean(tensor: GradTensor) -> GradTensor:
    total = sum_all(tensor)
    divisor = float(len(tensor.data))
    output = GradTensor((1,), (total.data[0] / divisor,), tensor.requires_grad)
    output._parents = (total,)
    output._backward = lambda g: ((g[0] / divisor,),)
    return output


def relu(tensor: GradTensor) -> GradTensor:
    output = GradTensor(tensor.shape, tuple(max(0.0, x) for x in tensor.data),
                        tensor.requires_grad)
    output._parents = (tensor,)
    output._backward = lambda g: (
        tuple(v if x > 0.0 else 0.0 for v, x in zip(g, tensor.data)),
    )
    return output


def cross_entropy(logits: GradTensor, targets: Sequence[int], *,
                  ignore_index: int | None = None) -> GradTensor:
    """Mean next-token cross-entropy for rank-2 [tokens, vocabulary] logits.

    Targets contain one integer class per row. The optional ignore_index is
    excluded from both the loss and its gradient (useful for padded batches).
    Computation uses a per-row log-sum-exp for numerical stability.
    """
    if len(logits.shape) != 2:
        raise AutogradError("cross_entropy logits must be rank-2 [tokens, vocabulary]")
    rows, vocabulary = logits.shape
    if len(targets) != rows:
        raise AutogradError("cross_entropy requires one target per logits row")
    selected: list[tuple[int, int]] = []
    for row, target in enumerate(targets):
        if type(target) is not int:
            raise AutogradError("cross_entropy targets must be integers")
        if ignore_index is not None and target == ignore_index:
            continue
        if target < 0 or target >= vocabulary:
            raise AutogradError("cross_entropy target is outside vocabulary")
        selected.append((row, target))
    if not selected:
        raise AutogradError("cross_entropy requires at least one non-ignored target")

    probabilities: list[tuple[float, ...]] = []
    losses: list[float] = []
    for row, target in selected:
        values = logits.data[row * vocabulary:(row + 1) * vocabulary]
        maximum = max(values)
        exponents = tuple(math.exp(value - maximum) for value in values)
        denominator = sum(exponents)
        probabilities.append(tuple(value / denominator for value in exponents))
        losses.append(math.log(denominator) + maximum - values[target])
    count = float(len(selected))
    output = GradTensor((1,), (sum(losses) / count,), logits.requires_grad)
    output._parents = (logits,)

    def backward(g: tuple[float, ...]):
        gradient = [0.0] * len(logits.data)
        for (row, target), probs in zip(selected, probabilities):
            start = row * vocabulary
            for column, probability in enumerate(probs):
                gradient[start + column] = (probability - (1.0 if column == target else 0.0)) * g[0] / count
        return (tuple(gradient),)

    output._backward = backward
    return output


def linear(tensor: GradTensor, weight: GradTensor,
           bias: GradTensor | None = None) -> GradTensor:
    """Differentiable affine projection over the final input dimension.

    Input may have any rank >= 2, e.g. [N,I] or [B,S,I]. Weight is [O,I]
    and optional bias is [O]. Leading dimensions are preserved.
    """
    if len(tensor.shape) < 2 or len(weight.shape) != 2:
        raise AutogradError("linear input must have rank >= 2 and weight rank 2")
    input_width = tensor.shape[-1]
    leading_shape = tensor.shape[:-1]
    rows = len(tensor.data) // input_width
    output_width, weight_input_width = weight.shape
    if input_width != weight_input_width:
        raise AutogradError("linear input and weight dimensions do not match")
    if bias is not None and bias.shape != (output_width,):
        raise AutogradError("linear bias must have shape [output_width]")

    values = tuple(
        sum(tensor.data[row * input_width + feature] *
            weight.data[out_feature * input_width + feature]
            for feature in range(input_width)) +
        (bias.data[out_feature] if bias is not None else 0.0)
        for row in range(rows) for out_feature in range(output_width)
    )
    parents = (tensor, weight) if bias is None else (tensor, weight, bias)
    output = GradTensor(leading_shape + (output_width,), values,
                        any(parent.requires_grad for parent in parents))
    output._parents = parents

    def backward(g: tuple[float, ...]):
        grad_input = tuple(
            sum(g[row * output_width + out_feature] *
                weight.data[out_feature * input_width + feature]
                for out_feature in range(output_width))
            for row in range(rows) for feature in range(input_width)
        )
        grad_weight = tuple(
            sum(tensor.data[row * input_width + feature] *
                g[row * output_width + out_feature]
                for row in range(rows))
            for out_feature in range(output_width) for feature in range(input_width)
        )
        if bias is None:
            return grad_input, grad_weight
        grad_bias = tuple(
            sum(g[row * output_width + out_feature] for row in range(rows))
            for out_feature in range(output_width)
        )
        return grad_input, grad_weight, grad_bias

    output._backward = backward
    return output


def layer_norm(tensor: GradTensor, weight: GradTensor | None = None,
               bias: GradTensor | None = None, *, epsilon: float = 1e-5) -> GradTensor:
    """Normalize each final-dimension row with differentiable affine parameters."""
    if len(tensor.shape) < 2:
        raise AutogradError("layer_norm input must have at least two dimensions")
    width = tensor.shape[-1]
    rows = len(tensor.data) // width
    if weight is not None and weight.shape != (width,):
        raise AutogradError("layer_norm weight must match final dimension")
    if bias is not None and bias.shape != (width,):
        raise AutogradError("layer_norm bias must match final dimension")
    if not math.isfinite(epsilon) or epsilon <= 0.0:
        raise AutogradError("layer_norm epsilon must be finite and positive")

    normalized_rows: list[tuple[float, ...]] = []
    inverse_stds: list[float] = []
    output_values: list[float] = []
    for row in range(rows):
        values = tensor.data[row * width:(row + 1) * width]
        average = sum(values) / width
        variance = sum((value - average) ** 2 for value in values) / width
        inverse = 1.0 / math.sqrt(variance + epsilon)
        normalized = tuple((value - average) * inverse for value in values)
        normalized_rows.append(normalized)
        inverse_stds.append(inverse)
        output_values.extend(
            normalized[column] * (weight.data[column] if weight is not None else 1.0)
            + (bias.data[column] if bias is not None else 0.0)
            for column in range(width)
        )

    parents = (tensor,) + ((weight,) if weight is not None else ()) + ((bias,) if bias is not None else ())
    output = GradTensor(tensor.shape, tuple(output_values),
                        any(parent.requires_grad for parent in parents))
    output._parents = parents

    def backward(g: tuple[float, ...]):
        grad_input = [0.0] * len(tensor.data)
        grad_weight = [0.0] * width
        grad_bias = [0.0] * width
        for row in range(rows):
            start = row * width
            upstream = g[start:start + width]
            normalized = normalized_rows[row]
            scaled = tuple(upstream[column] * (weight.data[column] if weight is not None else 1.0)
                           for column in range(width))
            sum_scaled = sum(scaled)
            sum_projected = sum(scaled[column] * normalized[column] for column in range(width))
            inverse = inverse_stds[row]
            for column in range(width):
                grad_input[start + column] = inverse / width * (
                    width * scaled[column] - sum_scaled - normalized[column] * sum_projected
                )
                grad_weight[column] += upstream[column] * normalized[column]
                grad_bias[column] += upstream[column]
        result: list[tuple[float, ...]] = [tuple(grad_input)]
        if weight is not None:
            result.append(tuple(grad_weight))
        if bias is not None:
            result.append(tuple(grad_bias))
        return tuple(result)

    output._backward = backward
    return output

def gelu(tensor: GradTensor) -> GradTensor:
    """Differentiable tanh-approximate GELU used by the ALPHA CPU reference."""
    coefficient = math.sqrt(2.0 / math.pi)
    cubic = 0.044715
    values: list[float] = []
    derivatives: list[float] = []
    for value in tensor.data:
        inner = coefficient * (value + cubic * value ** 3)
        tangent = math.tanh(inner)
        values.append(0.5 * value * (1.0 + tangent))
        derivatives.append(
            0.5 * (1.0 + tangent)
            + 0.5 * value * (1.0 - tangent * tangent)
            * coefficient * (1.0 + 3.0 * cubic * value * value)
        )
    output = GradTensor(tensor.shape, tuple(values), tensor.requires_grad)
    output._parents = (tensor,)
    output._backward = lambda gradient: (
        tuple(upstream * derivative
              for upstream, derivative in zip(gradient, derivatives)),
    )
    return output

def split_heads(tensor: GradTensor, heads: int) -> GradTensor:
    """Differentiably reshape [B,S,W] into [B,H,S,D] and permute heads."""
    if len(tensor.shape) != 3 or type(heads) is not int or heads <= 0:
        raise AutogradError("split_heads requires rank-3 input and positive heads")
    batch, sequence, width = tensor.shape
    if width % heads:
        raise AutogradError("embedding width must be divisible by heads")
    depth = width // heads
    indices = tuple(
        (batch_index * sequence + position) * width + head * depth + feature
        for batch_index in range(batch) for head in range(heads)
        for position in range(sequence) for feature in range(depth)
    )
    output = GradTensor((batch, heads, sequence, depth),
                        tuple(tensor.data[index] for index in indices),
                        tensor.requires_grad)
    output._parents = (tensor,)
    inverse = [0] * len(indices)
    for destination, source in enumerate(indices):
        inverse[source] = destination
    output._backward = lambda g: (tuple(g[inverse[index]] for index in range(len(inverse))),)
    return output


def combine_heads(tensor: GradTensor) -> GradTensor:
    """Differentiably reshape [B,H,S,D] into [B,S,H*D]."""
    if len(tensor.shape) != 4:
        raise AutogradError("combine_heads requires rank-4 input")
    batch, heads, sequence, depth = tensor.shape
    width = heads * depth
    indices = tuple(
        ((batch_index * heads + head) * sequence + position) * depth + feature
        for batch_index in range(batch) for position in range(sequence)
        for head in range(heads) for feature in range(depth)
    )
    output = GradTensor((batch, sequence, width),
                        tuple(tensor.data[index] for index in indices),
                        tensor.requires_grad)
    output._parents = (tensor,)
    inverse = [0] * len(indices)
    for destination, source in enumerate(indices):
        inverse[source] = destination
    output._backward = lambda g: (tuple(g[inverse[index]] for index in range(len(inverse))),)
    return output


def scaled_dot_product_attention(
    query: GradTensor, key: GradTensor, value: GradTensor, *,
    causal: bool = False, mask: GradTensor | None = None,
) -> GradTensor:
    """Differentiable attention on [batch, heads, sequence, depth] tensors.

    Masks use 1.0 for allowed and 0.0 for blocked pairs. Mask tensors are
    constants (no mask gradient). Causal queries align to the suffix of keys,
    supporting cached key/value sequences.
    """
    if any(len(item.shape) != 4 for item in (query, key, value)):
        raise AutogradError("attention inputs must be rank-4 tensors")
    batch, heads, query_length, depth = query.shape
    kb, kh, key_length, key_depth = key.shape
    vb, vh, value_length, value_depth = value.shape
    if (batch, heads) != (kb, kh) or (batch, heads) != (vb, vh):
        raise AutogradError("attention batch and head dimensions must match")
    if depth != key_depth or key_length != value_length:
        raise AutogradError("attention query/key depth or key/value length mismatch")
    if causal and query_length > key_length:
        raise AutogradError("causal query length cannot exceed key length")
    if mask is not None:
        if mask.shape not in ((query_length, key_length),
                              (batch, heads, query_length, key_length)):
            raise AutogradError("attention mask must be [Q,K] or [B,H,Q,K]")
        if any(item not in (0.0, 1.0) for item in mask.data):
            raise AutogradError("attention mask values must be 0.0 or 1.0")

    factor = 1.0 / math.sqrt(depth)
    probabilities: list[tuple[float, ...]] = []
    output_values: list[float] = []
    causal_offset = key_length - query_length
    for batch_index in range(batch):
        for head in range(heads):
            qbase = (batch_index * heads + head) * query_length * depth
            kbase = (batch_index * heads + head) * key_length * depth
            vbase = (batch_index * heads + head) * value_length * value_depth
            for qi in range(query_length):
                scores: list[float] = []
                allowed: list[bool] = []
                for ki in range(key_length):
                    ok = not causal or ki <= causal_offset + qi
                    if mask is not None:
                        mi = qi * key_length + ki if len(mask.shape) == 2 else (
                            ((batch_index * heads + head) * query_length + qi)
                            * key_length + ki
                        )
                        ok = ok and mask.data[mi] == 1.0
                    dot = sum(query.data[qbase + qi * depth + d] *
                              key.data[kbase + ki * depth + d] for d in range(depth))
                    scores.append(dot * factor if ok else float("-inf"))
                    allowed.append(ok)
                if not any(allowed):
                    raise AutogradError("attention mask blocks every key for a query")
                peak = max(score for score in scores if math.isfinite(score))
                exps = tuple(math.exp(score - peak) if ok else 0.0
                             for score, ok in zip(scores, allowed))
                denominator = sum(exps)
                weights = tuple(item / denominator for item in exps)
                probabilities.append(weights)
                for feature in range(value_depth):
                    output_values.append(sum(
                        weights[ki] * value.data[vbase + ki * value_depth + feature]
                        for ki in range(key_length)
                    ))

    parents = (query, key, value)
    output = GradTensor((batch, heads, query_length, value_depth),
                        tuple(output_values),
                        any(parent.requires_grad for parent in parents))
    output._parents = parents

    def backward(g: tuple[float, ...]):
        grad_query = [0.0] * len(query.data)
        grad_key = [0.0] * len(key.data)
        grad_value = [0.0] * len(value.data)
        probability_index = 0
        for bi in range(batch):
            for hi in range(heads):
                qb = (bi * heads + hi) * query_length * depth
                kb0 = (bi * heads + hi) * key_length * depth
                vb0 = (bi * heads + hi) * value_length * value_depth
                for qi in range(query_length):
                    weights = probabilities[probability_index]
                    probability_index += 1
                    out_start = ((bi * heads + hi) * query_length + qi) * value_depth
                    grad_weights = [
                        sum(g[out_start + f] * value.data[vb0 + ki * value_depth + f]
                            for f in range(value_depth))
                        for ki in range(key_length)
                    ]
                    weighted_mean = sum(weights[ki] * grad_weights[ki]
                                        for ki in range(key_length))
                    grad_scores = [
                        weights[ki] * (grad_weights[ki] - weighted_mean)
                        for ki in range(key_length)
                    ]
                    for ki in range(key_length):
                        for d in range(depth):
                            grad_query[qb + qi * depth + d] += (
                                grad_scores[ki] * key.data[kb0 + ki * depth + d] * factor
                            )
                            grad_key[kb0 + ki * depth + d] += (
                                grad_scores[ki] * query.data[qb + qi * depth + d] * factor
                            )
                        for f in range(value_depth):
                            grad_value[vb0 + ki * value_depth + f] += (
                                weights[ki] * g[out_start + f]
                            )
        return tuple(grad_query), tuple(grad_key), tuple(grad_value)

    output._backward = backward
    return output


def decoder_block(
    tensor: GradTensor, *, heads: int,
    q_weight: GradTensor, k_weight: GradTensor, v_weight: GradTensor,
    o_weight: GradTensor, ff1_weight: GradTensor, ff2_weight: GradTensor,
    q_bias: GradTensor | None = None, k_bias: GradTensor | None = None,
    v_bias: GradTensor | None = None, o_bias: GradTensor | None = None,
    ff1_bias: GradTensor | None = None, ff2_bias: GradTensor | None = None,
    norm1_weight: GradTensor | None = None, norm1_bias: GradTensor | None = None,
    norm2_weight: GradTensor | None = None, norm2_bias: GradTensor | None = None,
) -> GradTensor:
    """Trainable pre-norm causal decoder block on [batch, sequence, width].

    All projection, normalization, attention and feed-forward parameters are
    ordinary GradTensors, so gradients flow through the complete block.
    """
    if len(tensor.shape) != 3:
        raise AutogradError("decoder block input must be [batch, sequence, width]")
    width = tensor.shape[-1]
    if type(heads) is not int or heads <= 0 or width % heads:
        raise AutogradError("heads must be positive and divide embedding width")

    normalized = layer_norm(tensor, norm1_weight, norm1_bias)
    query = split_heads(linear(normalized, q_weight, q_bias), heads)
    key = split_heads(linear(normalized, k_weight, k_bias), heads)
    value = split_heads(linear(normalized, v_weight, v_bias), heads)
    attended = combine_heads(
        scaled_dot_product_attention(query, key, value, causal=True)
    )
    attention_output = linear(attended, o_weight, o_bias)
    residual = add(tensor, attention_output)

    normalized = layer_norm(residual, norm2_weight, norm2_bias)
    feed_forward = gelu(linear(normalized, ff1_weight, ff1_bias))
    feed_forward = linear(feed_forward, ff2_weight, ff2_bias)
    return add(residual, feed_forward)


def token_embedding(token_ids: Sequence[Sequence[int]], table: GradTensor) -> GradTensor:
    """Differentiable lookup from [vocabulary,width] into [batch,sequence,width].

    Token IDs are discrete inputs; repeated IDs accumulate into the same table
    row during backward, as required for embedding training.
    """
    if len(table.shape) != 2:
        raise AutogradError("embedding table must be rank-2 [vocabulary,width]")
    if not token_ids or any(not row for row in token_ids):
        raise AutogradError("token_ids must contain non-empty batch rows")
    sequence_length = len(token_ids[0])
    if any(len(row) != sequence_length for row in token_ids):
        raise AutogradError("token_ids rows must have equal sequence length")
    vocabulary, width = table.shape
    flattened: list[int] = []
    values: list[float] = []
    for row in token_ids:
        for token_id in row:
            if type(token_id) is not int or token_id < 0 or token_id >= vocabulary:
                raise AutogradError("token id is outside embedding vocabulary")
            flattened.append(token_id)
            start = token_id * width
            values.extend(table.data[start:start + width])
    output = GradTensor((len(token_ids), sequence_length, width), tuple(values),
                        table.requires_grad)
    output._parents = (table,)

    def backward(g: tuple[float, ...]):
        gradient = [0.0] * len(table.data)
        for token_position, token_id in enumerate(flattened):
            source_start = token_position * width
            target_start = token_id * width
            for feature in range(width):
                gradient[target_start + feature] += g[source_start + feature]
        return (tuple(gradient),)

    output._backward = backward
    return output


def sinusoidal_positions(sequence_length: int, width: int, *, offset: int = 0) -> GradTensor:
    """Create fixed sinusoidal position values [1,sequence,width] for addition."""
    if (type(sequence_length) is not int or sequence_length <= 0 or
            type(width) is not int or width <= 0 or type(offset) is not int or offset < 0):
        raise AutogradError("position dimensions must be positive and offset non-negative")
    values: list[float] = []
    for position in range(offset, offset + sequence_length):
        for feature in range(width):
            pair = feature // 2
            angle = position / (10000.0 ** (2.0 * pair / width))
            values.append(math.sin(angle) if feature % 2 == 0 else math.cos(angle))
    return GradTensor((1, sequence_length, width), tuple(values), False)


def add_position_embeddings(tokens: GradTensor, positions: GradTensor) -> GradTensor:
    """Add [1,S,W] positions to [B,S,W] token embeddings with batch reduction."""
    if len(tokens.shape) != 3 or len(positions.shape) != 3:
        raise AutogradError("position addition requires rank-3 tensors")
    batch, sequence, width = tokens.shape
    if positions.shape != (1, sequence, width):
        raise AutogradError("positions must have shape [1,sequence,width]")
    row_size = sequence * width
    values = tuple(
        tokens.data[index] + positions.data[index % row_size]
        for index in range(len(tokens.data))
    )
    output = GradTensor(tokens.shape, values,
                        tokens.requires_grad or positions.requires_grad)
    output._parents = (tokens, positions)

    def backward(g: tuple[float, ...]):
        grad_positions = [0.0] * row_size
        for index, value in enumerate(g):
            grad_positions[index % row_size] += value
        return g, tuple(grad_positions)

    output._backward = backward
    return output


def reshape(tensor: GradTensor, shape: Sequence[int]) -> GradTensor:
    """Reshape without changing element order; backward restores the input shape."""
    target_shape = tuple(shape)
    if _count(target_shape) != len(tensor.data):
        raise AutogradError("reshape must preserve the number of elements")
    output = GradTensor(target_shape, tensor.data, tensor.requires_grad)
    output._parents = (tensor,)
    output._backward = lambda g: (g,)
    return output


def decoder_language_model(
    token_ids: Sequence[Sequence[int]], embedding_table: GradTensor,
    blocks: Sequence[dict[str, object]], output_weight: GradTensor,
    output_bias: GradTensor | None = None, *, position_offset: int = 0,
) -> GradTensor:
    """Run an embedding + positional + stacked causal decoder + vocabulary head.

    Returns logits shaped [batch, sequence, vocabulary]. Each block dictionary
    contains the keyword parameters accepted by decoder_block, including heads.
    The vocabulary projection is independent; weight tying is not implicit.
    """
    hidden = token_embedding(token_ids, embedding_table)
    _, sequence, width = hidden.shape
    positions = sinusoidal_positions(sequence, width, offset=position_offset)
    hidden = add_position_embeddings(hidden, positions)
    for index, parameters in enumerate(blocks):
        if not isinstance(parameters, dict):
            raise AutogradError(f"decoder block {index} parameters must be a dictionary")
        hidden = decoder_block(hidden, **parameters)
    return linear(hidden, output_weight, output_bias)


def next_token_loss(
    logits: GradTensor, targets: Sequence[Sequence[int]], *,
    ignore_index: int | None = None,
) -> GradTensor:
    """Mean next-token cross-entropy for [B,S,V] logits and [B,S] targets."""
    if len(logits.shape) != 3:
        raise AutogradError("language-model logits must have shape [batch,sequence,vocabulary]")
    batch, sequence, vocabulary = logits.shape
    if len(targets) != batch or any(len(row) != sequence for row in targets):
        raise AutogradError("targets must match logits batch and sequence dimensions")
    flattened_targets = tuple(target for row in targets for target in row)
    flat_logits = reshape(logits, (batch * sequence, vocabulary))
    return cross_entropy(flat_logits, flattened_targets, ignore_index=ignore_index)
