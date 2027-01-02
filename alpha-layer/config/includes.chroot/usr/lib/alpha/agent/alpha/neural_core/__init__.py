"""ALPHA Neural Core contracts and CPU reference primitives."""
from .manifest import ModelManifestError, validate_manifest, verify_artifacts
from .tensor import Tensor, TensorError, add, matmul, relu, scale, softmax, transpose

__all__ = [
    "ModelManifestError", "validate_manifest", "verify_artifacts",
    "Tensor", "TensorError", "add", "matmul", "relu", "scale", "softmax", "transpose",
]
