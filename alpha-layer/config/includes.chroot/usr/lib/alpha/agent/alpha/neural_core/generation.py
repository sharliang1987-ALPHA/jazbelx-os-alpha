"""Deterministic autoregressive token generation for ALPHA's local decoder."""
from __future__ import annotations

import math
import random
from typing import Callable, Sequence

from .tensor import Tensor, TensorError

LogitForward = Callable[[tuple[int, ...]], Tensor]


class GenerationError(ValueError):
    """Raised for invalid generation configuration or model output."""


def select_next_token(
    logits: Sequence[float],
    *,
    strategy: str = "greedy",
    temperature: float = 1.0,
    top_k: int | None = None,
    top_p: float = 1.0,
    rng: random.Random | None = None,
) -> int:
    """Select one token from a vocabulary-sized logit vector."""
    values = tuple(float(value) for value in logits)
    if not values or any(not math.isfinite(value) for value in values):
        raise GenerationError("logits must be a non-empty finite vector")
    if strategy not in ("greedy", "sample"):
        raise GenerationError("strategy must be 'greedy' or 'sample'")
    if not math.isfinite(temperature) or temperature <= 0.0:
        raise GenerationError("temperature must be finite and positive")
    if top_k is not None and (type(top_k) is not int or top_k <= 0):
        raise GenerationError("top_k must be a positive integer")
    if not math.isfinite(top_p) or not 0.0 < top_p <= 1.0:
        raise GenerationError("top_p must be in (0, 1]")
    if strategy == "greedy":
        return max(range(len(values)), key=lambda index: (values[index], -index))

    scaled = [value / temperature for value in values]
    order = sorted(range(len(values)), key=lambda index: (-scaled[index], index))
    if top_k is not None:
        order = order[:min(top_k, len(order))]
    peak = scaled[order[0]]
    weights = {index: math.exp(scaled[index] - peak) for index in order}
    total = sum(weights.values())
    probabilities = [(index, weights[index] / total) for index in order]
    if top_p < 1.0:
        kept = []
        cumulative = 0.0
        for item in probabilities:
            kept.append(item)
            cumulative += item[1]
            if cumulative >= top_p:
                break
        normalizer = sum(probability for _, probability in kept)
        probabilities = [(index, probability / normalizer)
                         for index, probability in kept]
    generator = rng if rng is not None else random.Random()
    threshold = generator.random()
    cumulative = 0.0
    for index, probability in probabilities:
        cumulative += probability
        if threshold < cumulative:
            return index
    return probabilities[-1][0]


def generate_tokens(
    prompt: Sequence[int],
    forward_fn: LogitForward,
    *,
    max_new_tokens: int = 64,
    eos_token_id: int | None = None,
    strategy: str = "greedy",
    temperature: float = 1.0,
    top_k: int | None = None,
    top_p: float = 1.0,
    seed: int = 0,
) -> tuple[int, ...]:
    """Generate a single sequence; forward_fn returns [1, sequence, vocabulary] logits."""
    if not prompt or any(type(token) is not int or token < 0 for token in prompt):
        raise GenerationError("prompt must contain non-negative integer token IDs")
    if type(max_new_tokens) is not int or max_new_tokens < 0:
        raise GenerationError("max_new_tokens must be a non-negative integer")
    if eos_token_id is not None and (type(eos_token_id) is not int or eos_token_id < 0):
        raise GenerationError("eos_token_id must be a non-negative integer")
    if type(seed) is not int:
        raise GenerationError("seed must be an integer")
    # Validate sampling settings even when max_new_tokens is zero.
    if strategy not in ("greedy", "sample"):
        raise GenerationError("strategy must be 'greedy' or 'sample'")
    if not math.isfinite(temperature) or temperature <= 0.0:
        raise GenerationError("temperature must be finite and positive")
    if top_k is not None and (type(top_k) is not int or top_k <= 0):
        raise GenerationError("top_k must be a positive integer")
    if not math.isfinite(top_p) or not 0.0 < top_p <= 1.0:
        raise GenerationError("top_p must be in (0, 1]")
    generated = list(prompt)
    rng = random.Random(seed)
    for _ in range(max_new_tokens):
        logits = forward_fn(tuple(generated))
        if not isinstance(logits, Tensor) or logits.ndim != 3:
            raise GenerationError("forward_fn must return a rank-3 Tensor")
        batch, sequence, vocabulary = logits.shape
        if batch != 1 or sequence != len(generated):
            raise GenerationError("model logits must match the single prompt sequence")
        last_logits = logits.data[-vocabulary:]
        token = select_next_token(
            last_logits, strategy=strategy, temperature=temperature,
            top_k=top_k, top_p=top_p, rng=rng,
        )
        generated.append(token)
        if eos_token_id is not None and token == eos_token_id:
            break
    return tuple(generated)
