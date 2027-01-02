"""ALPHA Neural Core contracts and CPU reference primitives."""
from .manifest import ModelManifestError, validate_manifest, verify_artifacts
from .architecture import ArchitectureError, build_decoder_parameters, expected_parameter_shapes, validate_architecture
from .model import DecoderModel, ModelLoadError, load_decoder_model
from .attention import combine_heads, scaled_dot_product_attention, split_heads
from .tensor import (
    Tensor, TensorError, add, gelu, layer_norm, linear, matmul, relu, scale,
    softmax, transpose,
)
from .transformer import decoder_block, decoder_language_model, sinusoidal_positions, token_embedding
from .generation import GenerationError, generate_tokens, select_next_token
from .checkpoint import CheckpointLoadError, load_inference_weights
from .tokenizer import ByteTokenizer
from .dataset import CorpusSplit, DatasetError, TokenExample, prepare_corpus
from .autograd import decoder_language_model as grad_decoder_language_model, next_token_loss as grad_next_token_loss, reshape as grad_reshape, add_position_embeddings as grad_add_position_embeddings, sinusoidal_positions as grad_sinusoidal_positions, token_embedding as grad_token_embedding, decoder_block as grad_decoder_block, AutogradError, GradTensor, add as grad_add, combine_heads as grad_combine_heads, cross_entropy as grad_cross_entropy, gelu as grad_gelu, linear as grad_linear, layer_norm as grad_layer_norm, matmul as grad_matmul, mean as grad_mean, multiply as grad_multiply, relu as grad_relu, scaled_dot_product_attention as grad_scaled_dot_product_attention, split_heads as grad_split_heads, sum_all as grad_sum
from .initialization import InitializationError, initialize_parameters
from .trainable import TrainableDecoder, TrainableModelError
from .session import TrainingHistory, TrainingSession, TrainingSessionError
from .optim import AdamW, OptimizerError, SGD
from .training import EpochMetrics, Trainer, TrainingError
from .registry import ModelRegistry, ModelRegistryError

__all__ = [
    "ModelManifestError", "validate_manifest", "verify_artifacts",
    "ArchitectureError", "build_decoder_parameters", "expected_parameter_shapes", "validate_architecture",
    "DecoderModel", "ModelLoadError", "load_decoder_model",
    "Tensor", "TensorError", "add", "gelu", "layer_norm", "linear",
    "matmul", "relu", "scale", "softmax", "transpose",
    "combine_heads", "scaled_dot_product_attention", "split_heads",
    "decoder_block", "decoder_language_model", "sinusoidal_positions", "token_embedding",
    "GenerationError", "generate_tokens", "select_next_token",
    "CheckpointLoadError", "load_inference_weights", "ByteTokenizer",
    "CorpusSplit", "DatasetError", "TokenExample", "prepare_corpus",
    "AutogradError", "GradTensor", "grad_add", "grad_matmul", "grad_mean",
    "grad_decoder_block", "grad_decoder_language_model", "grad_next_token_loss", "grad_reshape", "grad_token_embedding", "grad_sinusoidal_positions", "grad_add_position_embeddings", "grad_multiply", "grad_relu", "grad_sum", "grad_cross_entropy", "grad_linear", "grad_layer_norm", "grad_gelu", "grad_split_heads", "grad_combine_heads", "grad_scaled_dot_product_attention", "InitializationError", "initialize_parameters", "TrainableDecoder", "TrainableModelError", "TrainingHistory", "TrainingSession", "TrainingSessionError", "AdamW", "OptimizerError", "SGD", "EpochMetrics", "Trainer", "TrainingError", "ModelRegistry", "ModelRegistryError",
]
