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
