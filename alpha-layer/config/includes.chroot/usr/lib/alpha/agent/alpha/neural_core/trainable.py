"""Trainable decoder assembly and Trainer integration for ALPHA Neural Core."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .architecture import expected_parameter_shapes, validate_architecture
from .autograd import GradTensor, decoder_language_model, next_token_loss
from .dataset import TokenExample
from .initialization import initialize_parameters
from .optim import AdamW
from .tokenizer import ByteTokenizer
from .training import Trainer


class TrainableModelError(ValueError):
    """Raised for invalid trainable decoder inputs or configuration."""


@dataclass(slots=True)
class TrainableDecoder:
    """Differentiable decoder whose parameters can be optimized and checkpointed."""

    config: dict[str, object]
    tokenizer: ByteTokenizer
    parameters: dict[str, GradTensor]

    @classmethod
    def create(cls, config: dict[str, object], *, seed: int = 0) -> "TrainableDecoder":
        normalized = validate_architecture(config)
        tokenizer = ByteTokenizer()
        if normalized["tokenizer_fingerprint"] != tokenizer.fingerprint:
            raise TrainableModelError("architecture tokenizer fingerprint does not match")
        if normalized["vocab_size"] != tokenizer.vocab_size:
            raise TrainableModelError("architecture vocabulary does not match tokenizer")
        return cls(normalized, tokenizer, initialize_parameters(normalized, seed=seed))

    def _decoder_arguments(self) -> tuple[tuple[dict[str, object], ...], GradTensor, GradTensor]:
        weights = self.parameters
        blocks = []
        for index in range(int(self.config["num_layers"])):
            prefix = f"layers.{index}"
            block: dict[str, object] = {"heads": int(self.config["num_heads"])}
            for name in ("q", "k", "v", "o", "ff1", "ff2"):
                block[f"{name}_weight"] = weights[f"{prefix}.{name}.weight"]
                block[f"{name}_bias"] = weights[f"{prefix}.{name}.bias"]
            for name in ("norm1", "norm2"):
                block[f"{name}_weight"] = weights[f"{prefix}.{name}.weight"]
                block[f"{name}_bias"] = weights[f"{prefix}.{name}.bias"]
            blocks.append(block)
        return tuple(blocks), weights["output.weight"], weights["output.bias"]

    def forward(self, token_ids: Sequence[Sequence[int]]) -> GradTensor:
        if not token_ids or not token_ids[0]:
            raise TrainableModelError("token sequences must not be empty")
        if any(len(row) != len(token_ids[0]) for row in token_ids):
            raise TrainableModelError("token sequences must have equal lengths")
        if len(token_ids[0]) > int(self.config["max_sequence_length"]):
            raise TrainableModelError("token sequence exceeds architecture context length")
        blocks, output_weight, output_bias = self._decoder_arguments()
        return decoder_language_model(
            token_ids, self.parameters["embedding"], blocks, output_weight, output_bias
        )

    def loss(self, examples: Sequence[TokenExample]) -> GradTensor:
        if not examples:
            raise TrainableModelError("loss requires at least one token example")
        input_ids = tuple(example.input_ids for example in examples)
        target_ids = tuple(example.target_ids for example in examples)
        return next_token_loss(self.forward(input_ids), target_ids)

    def create_trainer(
        self, *, learning_rate: float = 1e-3, batch_size: int = 1,
        seed: int = 0, max_grad_norm: float | None = 1.0,
        weight_decay: float = 0.01,
    ) -> Trainer:
        named = tuple(self.parameters.items())
        optimizer = AdamW(
            (parameter for _, parameter in named),
            learning_rate=learning_rate, weight_decay=weight_decay,
        )
        return Trainer(
            named, optimizer, self.loss, batch_size=batch_size,
            seed=seed, max_grad_norm=max_grad_norm,
        )
