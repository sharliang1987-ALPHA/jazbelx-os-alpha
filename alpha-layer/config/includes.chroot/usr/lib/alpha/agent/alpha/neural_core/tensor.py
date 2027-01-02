"""Deterministic, dependency-free CPU tensor reference backend (N1).

This backend is intentionally small and correctness-oriented. It is not a model
runtime and does not yet provide training, autograd, GPU kernels, or serialization.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Sequence


class TensorError(ValueError):
    """Raised for invalid tensor shapes or numerical inputs."""


def _element_count(shape: tuple[int, ...]) -> int:
    if not shape or any(type(dim) is not int or dim <= 0 for dim in shape):
        raise TensorError("shape must contain positive integer dimensions")
    count = 1
    for dim in shape:
        count *= dim
    return count


@dataclass(frozen=True, slots=True)
class Tensor:
    shape: tuple[int, ...]
    data: tuple[float, ...]

    def __post_init__(self) -> None:
        count = _element_count(self.shape)
        if len(self.data) != count:
            raise TensorError("data length does not match tensor shape")
        if any(not math.isfinite(value) for value in self.data):
            raise TensorError("tensor values must be finite")

    @classmethod
    def from_values(cls, shape: Sequence[int], values: Iterable[float]) -> "Tensor":
        normalized_shape = tuple(shape)
        normalized_values = tuple(float(value) for value in values)
        return cls(normalized_shape, normalized_values)

    @classmethod
    def zeros(cls, shape: Sequence[int]) -> "Tensor":
        normalized_shape = tuple(shape)
        return cls(normalized_shape, (0.0,) * _element_count(normalized_shape))

    @property
    def ndim(self) -> int:
        return len(self.shape)

    @property
    def size(self) -> int:
        return len(self.data)


def add(left: Tensor, right: Tensor) -> Tensor:
    if left.shape != right.shape:
        raise TensorError("add requires identical shapes")
    return Tensor(left.shape, tuple(a + b for a, b in zip(left.data, right.data)))


def scale(tensor: Tensor, factor: float) -> Tensor:
    factor = float(factor)
    if not math.isfinite(factor):
        raise TensorError("scale factor must be finite")
    return Tensor(tensor.shape, tuple(value * factor for value in tensor.data))


def matmul(left: Tensor, right: Tensor) -> Tensor:
    if left.ndim != 2 or right.ndim != 2:
        raise TensorError("matmul currently supports rank-2 tensors only")
    rows, inner = left.shape
    right_inner, columns = right.shape
    if inner != right_inner:
        raise TensorError("matmul inner dimensions do not match")
    output = []
    for row in range(rows):
        for column in range(columns):
            total = 0.0
            for index in range(inner):
                total += left.data[row * inner + index] * right.data[index * columns + column]
            output.append(total)
    return Tensor((rows, columns), tuple(output))


def linear(tensor: Tensor, weight: Tensor, bias: Tensor | None = None) -> Tensor:
    """Apply y = x @ weight.T + bias to every final-dimension feature row."""
    if weight.ndim != 2 or tensor.ndim < 1:
        raise TensorError("linear requires input rank >= 1 and rank-2 weight")
    output_width, input_width = weight.shape
    if tensor.shape[-1] != input_width:
        raise TensorError("linear input and weight dimensions do not match")
    if bias is not None and bias.shape != (output_width,):
        raise TensorError("linear bias must match output width")
    rows = tensor.size // input_width
    output = []
    for row in range(rows):
        for out_index in range(output_width):
            total = 0.0 if bias is None else bias.data[out_index]
            for in_index in range(input_width):
                total += (tensor.data[row * input_width + in_index] *
                          weight.data[out_index * input_width + in_index])
            output.append(total)
    return Tensor(tensor.shape[:-1] + (output_width,), tuple(output))


def layer_norm(
    tensor: Tensor,
    weight: Tensor | None = None,
    bias: Tensor | None = None,
    eps: float = 1e-5,
) -> Tensor:
    """Normalize each final-dimension row using population variance."""
    eps = float(eps)
    if not math.isfinite(eps) or eps <= 0.0:
        raise TensorError("layer_norm eps must be finite and positive")
    width = tensor.shape[-1]
    if weight is not None and weight.shape != (width,):
        raise TensorError("layer_norm weight must match final dimension")
    if bias is not None and bias.shape != (width,):
        raise TensorError("layer_norm bias must match final dimension")
    output = []
    for start in range(0, tensor.size, width):
        values = tensor.data[start:start + width]
        mean = sum(values) / width
        variance = sum((value - mean) ** 2 for value in values) / width
        inverse_std = 1.0 / math.sqrt(variance + eps)
        for index, value in enumerate(values):
            normalized = (value - mean) * inverse_std
            if weight is not None:
                normalized *= weight.data[index]
            if bias is not None:
                normalized += bias.data[index]
            output.append(normalized)
    return Tensor(tensor.shape, tuple(output))


def gelu(tensor: Tensor) -> Tensor:
    """GELU using the standard tanh approximation."""
    coefficient = math.sqrt(2.0 / math.pi)
    return Tensor(tensor.shape, tuple(
        0.5 * value * (1.0 + math.tanh(
            coefficient * (value + 0.044715 * value ** 3)
        ))
        for value in tensor.data
    ))


def transpose(tensor: Tensor) -> Tensor:
    if tensor.ndim != 2:
        raise TensorError("transpose currently supports rank-2 tensors only")
    rows, columns = tensor.shape
    return Tensor((columns, rows), tuple(
        tensor.data[row * columns + column]
        for column in range(columns)
        for row in range(rows)
    ))


def relu(tensor: Tensor) -> Tensor:
    return Tensor(tensor.shape, tuple(max(0.0, value) for value in tensor.data))


def softmax(tensor: Tensor) -> Tensor:
    """Stable softmax over the final dimension, independently per leading row."""
    width = tensor.shape[-1]
    rows = tensor.size // width
    output = []
    for row in range(rows):
        values = tensor.data[row * width:(row + 1) * width]
        peak = max(values)
        exps = tuple(math.exp(value - peak) for value in values)
        denominator = sum(exps)
        output.extend(value / denominator for value in exps)
    return Tensor(tensor.shape, tuple(output))
