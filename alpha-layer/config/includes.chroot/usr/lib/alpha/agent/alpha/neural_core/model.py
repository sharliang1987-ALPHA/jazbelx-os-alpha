"""Validated local decoder assembly from an architecture file and training checkpoint."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Sequence

from .architecture import (
    ArchitectureError, build_decoder_parameters, expected_parameter_shapes,
    validate_architecture,
)
from .checkpoint import CheckpointLoadError, load_inference_weights
from .generation import generate_tokens
from .tensor import Tensor
from .tokenizer import ByteTokenizer
from .transformer import decoder_language_model


class ModelLoadError(ValueError):
    """Raised when architecture, tokenizer, and checkpoint cannot form one model."""


@dataclass(frozen=True, slots=True)
class DecoderModel:
    """Immutable inference bundle; weights are validated before construction."""

    config: dict[str, object]
    tokenizer: ByteTokenizer
    weights: dict[str, Tensor]
    parameters: dict[str, object]

    def forward(self, token_ids: Sequence[int]) -> Tensor:
        if not token_ids:
            raise ModelLoadError("input token sequence must not be empty")
        if len(token_ids) > int(self.config["max_sequence_length"]):
            raise ModelLoadError("input exceeds model maximum sequence length")
        if any(type(token) is not int or token < 0 or token >= self.tokenizer.vocab_size
               for token in token_ids):
            raise ModelLoadError("input contains a token outside the model vocabulary")
        return decoder_language_model(
            (tuple(token_ids),),
            self.parameters["embedding_table"],
            self.parameters["blocks"],
            self.parameters["output_weight"],
            self.parameters["output_bias"],
        )

    def generate(
        self, prompt: str, *, max_new_tokens: int = 64,
        strategy: str = "greedy", temperature: float = 1.0,
        top_k: int | None = None, top_p: float = 1.0, seed: int = 0,
    ) -> str:
        prompt_ids = self.tokenizer.encode(prompt, add_bos=True)
        if len(prompt_ids) > int(self.config["max_sequence_length"]):
            raise ModelLoadError("prompt exceeds model maximum sequence length")
        remaining = int(self.config["max_sequence_length"]) - len(prompt_ids)
        if max_new_tokens > remaining:
            raise ModelLoadError("requested generation exceeds model context window")
        generated = generate_tokens(
            prompt_ids, self.forward, max_new_tokens=max_new_tokens,
            eos_token_id=self.tokenizer.eos_id, strategy=strategy,
            temperature=temperature, top_k=top_k, top_p=top_p, seed=seed,
        )
        return self.tokenizer.decode(generated, skip_special=True)


def load_decoder_model(
    architecture_path: str | Path,
    checkpoint_path: str | Path,
) -> DecoderModel:
    """Load JSON architecture and integrity-checked weights; never executes checkpoint code."""
    try:
        raw = json.loads(Path(architecture_path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ModelLoadError("architecture file cannot be read as valid JSON") from exc
    try:
        config = validate_architecture(raw)
        tokenizer = ByteTokenizer()
        if config["tokenizer_fingerprint"] != tokenizer.fingerprint:
            raise ModelLoadError("architecture tokenizer fingerprint does not match ALPHA tokenizer")
        if config["vocab_size"] != tokenizer.vocab_size:
            raise ModelLoadError("architecture vocabulary size does not match ALPHA tokenizer")
        weights = load_inference_weights(
            checkpoint_path, expected_parameter_shapes(config),
        )
        parameters = build_decoder_parameters(weights, config)
    except (ArchitectureError, CheckpointLoadError) as exc:
        raise ModelLoadError(str(exc)) from exc
    return DecoderModel(config, tokenizer, weights, parameters)
