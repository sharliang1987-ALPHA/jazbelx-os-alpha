"""ALPHA Neural Core contracts and CPU reference primitives."""
from .manifest import ModelManifestError, validate_manifest, verify_artifacts
from .tensor import (
    Tensor, TensorError, add, gelu, layer_norm, linear, matmul, relu, scale,
    softmax, transpose,
)

__all__ = [
    "ModelManifestError", "validate_manifest", "verify_artifacts",
    "Tensor", "TensorError", "add", "gelu", "layer_norm", "linear",
    "matmul", "relu", "scale", "softmax", "transpose",
]
