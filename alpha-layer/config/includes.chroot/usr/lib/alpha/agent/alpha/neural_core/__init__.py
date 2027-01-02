"""ALPHA Neural Core contracts and CPU reference primitives."""
from .manifest import ModelManifestError, validate_manifest, verify_artifacts
from .attention import combine_heads, scaled_dot_product_attention, split_heads
from .tensor import (
    Tensor, TensorError, add, gelu, layer_norm, linear, matmul, relu, scale,
    softmax, transpose,
)
from .transformer import decoder_block, sinusoidal_positions, token_embedding
from .tokenizer import ByteTokenizer
from .dataset import CorpusSplit, DatasetError, TokenExample, prepare_corpus

__all__ = [
    "ModelManifestError", "validate_manifest", "verify_artifacts",
    "Tensor", "TensorError", "add", "gelu", "layer_norm", "linear",
    "matmul", "relu", "scale", "softmax", "transpose",
    "combine_heads", "scaled_dot_product_attention", "split_heads",
    "decoder_block", "sinusoidal_positions", "token_embedding", "ByteTokenizer",
    "CorpusSplit", "DatasetError", "TokenExample", "prepare_corpus",
]
