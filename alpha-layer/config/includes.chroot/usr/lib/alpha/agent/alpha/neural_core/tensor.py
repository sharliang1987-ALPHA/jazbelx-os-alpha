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
