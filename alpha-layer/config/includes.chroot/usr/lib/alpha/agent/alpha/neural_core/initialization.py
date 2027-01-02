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
        if name.endswith(".weight") or name == "output.weight":
            fan_out, fan_in = shape
            bound = math.sqrt(6.0 / (fan_in + fan_out))
        elif name == "embedding":
            _, width = shape
            bound = math.sqrt(3.0 / width)
        else:
            bound = 0.0

        if name.endswith(".norm1.weight") or name.endswith(".norm2.weight"):
            values = (1.0,) * math.prod(shape)
        elif name.endswith(".bias") or name in ("output.bias",):
            values = (0.0,) * math.prod(shape)
        else:
            values = tuple(rng.uniform(-bound, bound) for _ in range(math.prod(shape)))
        parameters[name] = GradTensor(shape, values, requires_grad=True)
    return parameters
