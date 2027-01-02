"""Deterministic parameter initialization for ALPHA trainable decoder models."""
from __future__ import annotations

import math
import random
from typing import Mapping

from .architecture import expected_parameter_shapes, validate_architecture
from .autograd import GradTensor


class InitializationError(ValueError):
    """Raised when model parameter initialization inputs are invalid."""


def initialize_parameters(
    config: Mapping[str, object], *, seed: int = 0,
) -> dict[str, GradTensor]:
    """Create named trainable parameters using deterministic Xavier-style draws.

    Dense weights use Xavier uniform bounds. Token embeddings use a width-scaled
    uniform distribution. Biases are zero; LayerNorm scales are one and offsets
    are zero. A private PRNG makes results independent of global random state.
    """
    if type(seed) is not int:
        raise InitializationError("seed must be an integer")
    try:
        cfg = validate_architecture(config)
        inventory = expected_parameter_shapes(cfg)
    except (TypeError, ValueError) as exc:
        raise InitializationError("invalid model architecture") from exc

    rng = random.Random(seed)
    parameters: dict[str, GradTensor] = {}
    for name, shape in inventory.items():
        element_count = math.prod(shape)
        if name.endswith(".norm1.weight") or name.endswith(".norm2.weight"):
            values = (1.0,) * element_count
        elif name.endswith(".bias") or name == "output.bias":
            values = (0.0,) * element_count
        elif name == "embedding":
            _, width = shape
            bound = math.sqrt(3.0 / width)
            values = tuple(rng.uniform(-bound, bound) for _ in range(element_count))
        else:
            fan_out, fan_in = shape
            bound = math.sqrt(6.0 / (fan_in + fan_out))
            values = tuple(rng.uniform(-bound, bound) for _ in range(element_count))
        parameters[name] = GradTensor(shape, values, requires_grad=True)
    return parameters
