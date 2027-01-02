"""Versioned decoder architecture contract and deterministic weight assembly."""
from __future__ import annotations

import re
from typing import Mapping

from .tensor import Tensor

_SCHEMA = "alpha.neural-architecture.v1"
_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")


class ArchitectureError(ValueError):
    """Raised when architecture metadata or its parameter inventory is invalid."""


def validate_architecture(config: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize a fixed-shape decoder-only Transformer configuration."""
    required = {
        "schema", "model_id", "tokenizer_fingerprint", "vocab_size",
        "hidden_size", "num_layers", "num_heads", "intermediate_size",
        "max_sequence_length",
    }
    if not isinstance(config, Mapping) or set(config) != required:
        raise ArchitectureError("architecture fields do not match the v1 contract")
    if config["schema"] != _SCHEMA:
        raise ArchitectureError("unsupported architecture schema")
    model_id = config["model_id"]
    fingerprint = config["tokenizer_fingerprint"]
    if not isinstance(model_id, str) or not model_id or len(model_id) > 128:
        raise ArchitectureError("model_id must be a non-empty string")
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        raise ArchitectureError("tokenizer_fingerprint must be a lowercase SHA-256")
    normalized = dict(config)
    for key in ("vocab_size", "hidden_size", "num_layers", "num_heads",
                "intermediate_size", "max_sequence_length"):
        value = config[key]
        if type(value) is not int or value <= 0:
            raise ArchitectureError(f"{key} must be a positive integer")
    if config["hidden_size"] % config["num_heads"]:
        raise ArchitectureError("num_heads must divide hidden_size")
    return normalized


def expected_parameter_shapes(config: Mapping[str, object]) -> dict[str, tuple[int, ...]]:
    """Return the canonical, ordered trainable parameter inventory for the model."""
    cfg = validate_architecture(config)
    vocab = int(cfg["vocab_size"])
    width = int(cfg["hidden_size"])
    inner = int(cfg["intermediate_size"])
    shapes: dict[str, tuple[int, ...]] = {"embedding": (vocab, width)}
    for index in range(int(cfg["num_layers"])):
        prefix = f"layers.{index}"
        for name in ("q", "k", "v", "o"):
            shapes[f"{prefix}.{name}.weight"] = (width, width)
            shapes[f"{prefix}.{name}.bias"] = (width,)
        shapes[f"{prefix}.norm1.weight"] = (width,)
        shapes[f"{prefix}.norm1.bias"] = (width,)
        shapes[f"{prefix}.ff1.weight"] = (inner, width)
        shapes[f"{prefix}.ff1.bias"] = (inner,)
        shapes[f"{prefix}.ff2.weight"] = (width, inner)
        shapes[f"{prefix}.ff2.bias"] = (width,)
        shapes[f"{prefix}.norm2.weight"] = (width,)
        shapes[f"{prefix}.norm2.bias"] = (width,)
    shapes["output.weight"] = (vocab, width)
    shapes["output.bias"] = (vocab,)
    return shapes


def build_decoder_parameters(
    weights: Mapping[str, Tensor], config: Mapping[str, object],
) -> dict[str, object]:
    """Assemble validated named tensors into decoder_language_model() arguments."""
    expected = expected_parameter_shapes(config)
    if not isinstance(weights, Mapping) or set(weights) != set(expected):
        raise ArchitectureError("weight inventory does not match architecture")
    for name, shape in expected.items():
        tensor = weights[name]
        if not isinstance(tensor, Tensor) or tensor.shape != shape:
            raise ArchitectureError(f"weight shape mismatch for {name}")
    cfg = validate_architecture(config)
    blocks = []
    for index in range(int(cfg["num_layers"])):
        prefix = f"layers.{index}"
        block: dict[str, object] = {"heads": int(cfg["num_heads"])}
        for name in ("q", "k", "v", "o", "ff1", "ff2"):
            block[f"{name}_weight"] = weights[f"{prefix}.{name}.weight"]
            block[f"{name}_bias"] = weights[f"{prefix}.{name}.bias"]
        for name in ("norm1", "norm2"):
            block[f"{name}_weight"] = weights[f"{prefix}.{name}.weight"]
            block[f"{name}_bias"] = weights[f"{prefix}.{name}.bias"]
        blocks.append(block)
    return {
        "embedding_table": weights["embedding"],
        "blocks": tuple(blocks),
        "output_weight": weights["output.weight"],
        "output_bias": weights["output.bias"],
    }
