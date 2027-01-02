"""Deterministic CPU optimizers for ALPHA differentiable parameters."""
from __future__ import annotations

import math
from typing import Iterable

from .autograd import AutogradError, GradTensor


class OptimizerError(ValueError):
    """Raised for invalid optimizer configuration or parameter state."""


class SGD:
    """Plain SGD with optional momentum; no implicit gradient clearing."""

    def __init__(self, parameters: Iterable[GradTensor], *, learning_rate: float,
                 momentum: float = 0.0) -> None:
        self.parameters = _validate_parameters(parameters)
        self.learning_rate = _positive_finite(learning_rate, "learning_rate")
        if isinstance(momentum, bool) or not isinstance(momentum, (int, float)) or not math.isfinite(momentum) or not 0 <= momentum < 1:
            raise OptimizerError("momentum must be finite and in [0, 1)")
        self.momentum = float(momentum)
        self._velocity: dict[int, tuple[float, ...]] = {}

    def step(self) -> None:
        updates = []
        for parameter in self.parameters:
            if parameter.grad is None:
                continue
            if len(parameter.grad) != len(parameter.data):
                raise OptimizerError("parameter gradient shape mismatch")
            velocity = self._velocity.get(id(parameter), (0.0,) * len(parameter.data))
            next_velocity = tuple(
                self.momentum * old + grad
                for old, grad in zip(velocity, parameter.grad)
            )
            next_data = tuple(
                value - self.learning_rate * delta
                for value, delta in zip(parameter.data, next_velocity)
            )
            _ensure_finite(next_data, "SGD update")
            updates.append((parameter, next_data, next_velocity))
        for parameter, data, velocity in updates:
            parameter.data = data
            if self.momentum:
                self._velocity[id(parameter)] = velocity

    def state_dict(self) -> dict:
        return {
            "schema": "alpha.optimizer.sgd.v1",
            "learning_rate": self.learning_rate,
            "momentum": self.momentum,
            "velocity": {
                str(index): list(self._velocity[id(parameter)])
                for index, parameter in enumerate(self.parameters)
                if id(parameter) in self._velocity
            },
        }

    def load_state_dict(self, state: dict) -> None:
        if not isinstance(state, dict) or state.get("schema") != "alpha.optimizer.sgd.v1":
            raise OptimizerError("invalid SGD state schema")
        if state.get("learning_rate") != self.learning_rate or state.get("momentum") != self.momentum:
            raise OptimizerError("SGD state hyperparameters do not match optimizer")
        velocity = state.get("velocity")
        if not isinstance(velocity, dict):
            raise OptimizerError("invalid SGD velocity state")
        restored = {}
        for key, values in velocity.items():
            if not isinstance(key, str) or not key.isdigit():
                raise OptimizerError("invalid SGD parameter index")
            index = int(key)
            if index >= len(self.parameters) or not isinstance(values, list):
                raise OptimizerError("SGD state parameter index is out of range")
            if len(values) != len(self.parameters[index].data):
                raise OptimizerError("SGD velocity shape mismatch")
            converted = tuple(float(value) for value in values)
            _ensure_finite(converted, "SGD checkpoint state")
            restored[id(self.parameters[index])] = converted
        self._velocity = restored

    def zero_grad(self) -> None:
        for parameter in self.parameters:
            parameter.zero_grad()


class AdamW:
    """Adam with decoupled weight decay and per-parameter moment state."""

    def __init__(self, parameters: Iterable[GradTensor], *, learning_rate: float = 1e-3,
                 beta1: float = 0.9, beta2: float = 0.999,
                 epsilon: float = 1e-8, weight_decay: float = 0.01) -> None:
        self.parameters = _validate_parameters(parameters)
        self.learning_rate = _positive_finite(learning_rate, "learning_rate")
        self.epsilon = _positive_finite(epsilon, "epsilon")
        for name, value in (("beta1", beta1), ("beta2", beta2)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value < 1:
                raise OptimizerError(f"{name} must be finite and in [0, 1)")
        if isinstance(weight_decay, bool) or not isinstance(weight_decay, (int, float)) or not math.isfinite(weight_decay) or weight_decay < 0:
            raise OptimizerError("weight_decay must be finite and non-negative")
        self.beta1, self.beta2 = float(beta1), float(beta2)
        self.weight_decay = float(weight_decay)
        self.step_count = 0
        self._state: dict[int, tuple[tuple[float, ...], tuple[float, ...]]] = {}

    def step(self) -> None:
        active = [p for p in self.parameters if p.grad is not None]
        if not active:
            return
        next_step = self.step_count + 1
        correction1 = 1.0 - self.beta1 ** next_step
        correction2 = 1.0 - self.beta2 ** next_step
        updates = []
        for parameter in active:
            if len(parameter.grad) != len(parameter.data):
                raise OptimizerError("parameter gradient shape mismatch")
            old_m, old_v = self._state.get(
                id(parameter), ((0.0,) * len(parameter.data), (0.0,) * len(parameter.data))
            )
            new_m = tuple(self.beta1 * m + (1 - self.beta1) * g
                          for m, g in zip(old_m, parameter.grad))
            new_v = tuple(self.beta2 * v + (1 - self.beta2) * (g * g)
                          for v, g in zip(old_v, parameter.grad))
            new_data = tuple(
                value * (1.0 - self.learning_rate * self.weight_decay)
                - self.learning_rate * (m / correction1) /
                  (math.sqrt(v / correction2) + self.epsilon)
                for value, m, v in zip(parameter.data, new_m, new_v)
            )
            _ensure_finite(new_data, "AdamW update")
            _ensure_finite(new_m + new_v, "AdamW state")
            updates.append((parameter, new_data, new_m, new_v))
        for parameter, data, first, second in updates:
            parameter.data = data
            self._state[id(parameter)] = (first, second)
        self.step_count = next_step

    def state_dict(self) -> dict:
        return {
            "schema": "alpha.optimizer.adamw.v1",
            "learning_rate": self.learning_rate,
            "beta1": self.beta1,
            "beta2": self.beta2,
            "epsilon": self.epsilon,
            "weight_decay": self.weight_decay,
            "step_count": self.step_count,
            "state": {
                str(index): {
                    "first_moment": list(self._state[id(parameter)][0]),
                    "second_moment": list(self._state[id(parameter)][1]),
                }
                for index, parameter in enumerate(self.parameters)
                if id(parameter) in self._state
            },
        }

    def load_state_dict(self, state: dict) -> None:
        if not isinstance(state, dict) or state.get("schema") != "alpha.optimizer.adamw.v1":
            raise OptimizerError("invalid AdamW state schema")
        expected = {
            "learning_rate": self.learning_rate, "beta1": self.beta1,
            "beta2": self.beta2, "epsilon": self.epsilon,
            "weight_decay": self.weight_decay,
        }
        if any(state.get(key) != value for key, value in expected.items()):
            raise OptimizerError("AdamW checkpoint hyperparameters do not match optimizer")
        step_count = state.get("step_count")
        if type(step_count) is not int or step_count < 0:
            raise OptimizerError("invalid AdamW step count")
        entries = state.get("state")
        if not isinstance(entries, dict):
            raise OptimizerError("invalid AdamW moment state")
        restored = {}
        for key, item in entries.items():
            if not isinstance(key, str) or not key.isdigit() or not isinstance(item, dict):
                raise OptimizerError("invalid AdamW parameter state entry")
            index = int(key)
            if index >= len(self.parameters):
                raise OptimizerError("AdamW state parameter index is out of range")
            parameter = self.parameters[index]
            first, second = item.get("first_moment"), item.get("second_moment")
            if not isinstance(first, list) or not isinstance(second, list):
                raise OptimizerError("invalid AdamW moment vectors")
            if len(first) != len(parameter.data) or len(second) != len(parameter.data):
                raise OptimizerError("AdamW moment shape mismatch")
            first_values, second_values = tuple(map(float, first)), tuple(map(float, second))
            _ensure_finite(first_values + second_values, "AdamW checkpoint state")
            if any(value < 0 for value in second_values):
                raise OptimizerError("AdamW second moments must be non-negative")
            restored[id(parameter)] = (first_values, second_values)
        if step_count and len(restored) != len(entries):
            raise OptimizerError("AdamW state entry mismatch")
        self._state = restored
        self.step_count = step_count

    def zero_grad(self) -> None:
        for parameter in self.parameters:
            parameter.zero_grad()


def _validate_parameters(parameters: Iterable[GradTensor]) -> tuple[GradTensor, ...]:
    result = tuple(parameters)
    if not result:
        raise OptimizerError("optimizer requires at least one parameter")
    if any(not isinstance(p, GradTensor) or not p.requires_grad for p in result):
        raise OptimizerError("all optimizer parameters must require gradients")
    if len({id(p) for p in result}) != len(result):
        raise OptimizerError("optimizer parameters must be unique")
    return result


def _positive_finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise OptimizerError(f"{name} must be finite and positive")
    return float(value)


def _ensure_finite(values: tuple[float, ...], name: str) -> None:
    if any(not math.isfinite(value) for value in values):
        raise OptimizerError(f"{name} produced non-finite values")
