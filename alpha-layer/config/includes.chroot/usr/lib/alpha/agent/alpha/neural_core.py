"""ALPHA's from-scratch byte-level neural language model.

This module owns its architecture, tokenizer and checkpoint format. It never
downloads or loads third-party pretrained weights. PyTorch is an optional
training/inference dependency and is deliberately not required by the base OS.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from typing import Iterable


MODEL_ID = "alpha-neural-byte-transformer-0.1"
CHECKPOINT_FORMAT = 1
VOCAB_SIZE = 257  # byte values 0..255 plus BOS; no separate EOS token
BOS = 256


class NeuralCoreError(RuntimeError):
    """Raised for invalid model configuration, data or checkpoint state."""


@dataclass(frozen=True)
class NeuralConfig:
    model_id: str = MODEL_ID
    vocab_size: int = VOCAB_SIZE
    context_length: int = 128
    width: int = 128
    layers: int = 2
    heads: int = 4
    dropout: float = 0.0

    def validate(self) -> None:
        if self.model_id != MODEL_ID or self.vocab_size != VOCAB_SIZE:
            raise NeuralCoreError("Unsupported ALPHA neural model identity or vocabulary.")
        if not (8 <= self.context_length <= 4096):
            raise NeuralCoreError("context_length must be between 8 and 4096.")
        if not (1 <= self.layers <= 24 and 1 <= self.heads <= 32):
            raise NeuralCoreError("layers or heads are outside supported bounds.")
        if not (16 <= self.width <= 2048) or self.width % self.heads:
            raise NeuralCoreError("width must be 16..2048 and divisible by heads.")
        if not (0.0 <= self.dropout < 1.0):
            raise NeuralCoreError("dropout must be in [0, 1).")


class ByteTokenizer:
    """Stable UTF-8 byte tokenizer; no vocabulary download or external assets."""

    vocab_size = VOCAB_SIZE

    @staticmethod
    def encode(text: str, add_bos: bool = True) -> list[int]:
        if not isinstance(text, str):
            raise NeuralCoreError("Training text must be a string.")
        tokens = list(text.encode("utf-8"))
        return ([BOS] if add_bos else []) + tokens

    @staticmethod
    def decode(tokens: Iterable[int]) -> str:
        raw = bytearray()
        for token in tokens:
            if not isinstance(token, int) or token < 0 or token > 255:
                if token == BOS:
                    continue
                raise NeuralCoreError("Token is outside the byte vocabulary.")
            raw.append(token)
        return raw.decode("utf-8", errors="replace")


def _torch():
    try:
        import torch
        from torch import nn
    except ImportError as exc:
        raise NeuralCoreError(
            "PyTorch is not installed. Install the optional ALPHA neural training requirements."
        ) from exc
    return torch, nn

def _resolve_device(torch, device: str):
    """Validate and normalize a CPU/CUDA device before allocating model tensors."""
    if not isinstance(device, str) or not device:
        raise NeuralCoreError("Device must be a non-empty string.")
    try:
        resolved = torch.device(device)
    except (RuntimeError, TypeError, ValueError) as exc:
        raise NeuralCoreError("Requested device is invalid.") from exc
    if resolved.type not in ("cpu", "cuda"):
        raise NeuralCoreError("Only CPU and CUDA devices are supported.")
    if resolved.type == "cuda":
        if not torch.cuda.is_available():
            raise NeuralCoreError("Requested CUDA device is unavailable.")
        index = resolved.index
        if index is not None and index >= torch.cuda.device_count():
            raise NeuralCoreError("Requested CUDA device index does not exist.")
    return resolved


def build_model(config: NeuralConfig | None = None):
    """Construct ALPHA's own causal Transformer from randomly initialized weights."""
    config = config or NeuralConfig()
    config.validate()
    torch, nn = _torch()

    class CausalBlock(nn.Module):
        def __init__(self):
            super().__init__()
            self.norm1 = nn.LayerNorm(config.width)
            self.attn = nn.MultiheadAttention(
                config.width, config.heads, dropout=config.dropout, batch_first=True
            )
            self.norm2 = nn.LayerNorm(config.width)
            self.ff = nn.Sequential(
                nn.Linear(config.width, config.width * 4),
                nn.GELU(),
                nn.Linear(config.width * 4, config.width),
                nn.Dropout(config.dropout),
            )

        def forward(self, x):
            length = x.shape[1]
            mask = torch.triu(
                torch.ones(length, length, dtype=torch.bool, device=x.device), diagonal=1
            )
            normalized = self.norm1(x)
            attended, _ = self.attn(
                normalized, normalized, normalized, attn_mask=mask, need_weights=False
            )
            x = x + attended
            return x + self.ff(self.norm2(x))

    class AlphaByteTransformer(nn.Module):
        def __init__(self):
            super().__init__()
            self.token_embedding = nn.Embedding(config.vocab_size, config.width)
            self.position_embedding = nn.Embedding(config.context_length, config.width)
            self.blocks = nn.ModuleList([CausalBlock() for _ in range(config.layers)])
            self.norm = nn.LayerNorm(config.width)
            self.output = nn.Linear(config.width, config.vocab_size, bias=False)
            self.output.weight = self.token_embedding.weight

        def forward(self, tokens):
            if tokens.ndim != 2 or tokens.shape[1] > config.context_length:
                raise NeuralCoreError("Input must be [batch, sequence] within context_length.")
            positions = torch.arange(tokens.shape[1], device=tokens.device)
            x = self.token_embedding(tokens) + self.position_embedding(positions)[None, :, :]
            for block in self.blocks:
                x = block(x)
            return self.output(self.norm(x))

    return AlphaByteTransformer()


def read_corpus(path: str | Path, max_bytes: int = 64 * 1024 * 1024) -> str:
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise NeuralCoreError("Corpus must be a regular, non-symlink file.")
    if source.stat().st_size > max_bytes:
        raise NeuralCoreError("Corpus exceeds the configured byte limit.")
    try:
        return source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise NeuralCoreError(f"Cannot read UTF-8 corpus: {type(exc).__name__}") from exc


def train(
    corpus_path: str | Path,
    checkpoint_path: str | Path,
    *,
    config: NeuralConfig | None = None,
    steps: int = 100,
    batch_size: int = 8,
    learning_rate: float = 3e-4,
    seed: int = 7,
    device: str = "cpu",
) -> dict:
    """Train from scratch on a user-supplied UTF-8 corpus and save an ALPHA checkpoint."""
    config = config or NeuralConfig()
    config.validate()
    if not (1 <= steps <= 1_000_000 and 1 <= batch_size <= 256):
        raise NeuralCoreError("steps or batch_size outside safe limits.")
    if not (1e-6 <= learning_rate <= 0.01):
        raise NeuralCoreError("learning_rate outside safe limits.")
    text = read_corpus(corpus_path)
    tokens = ByteTokenizer.encode(text)
    if len(tokens) <= config.context_length:
        raise NeuralCoreError("Corpus is too small for the configured context length.")

    torch, _ = _torch()
    device = _resolve_device(torch, device)
    torch.manual_seed(seed)
    if device.type == "cuda":
        torch.cuda.manual_seed_all(seed)
    data = torch.tensor(tokens, dtype=torch.long, device=device)
    model = build_model(config).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    model.train()
    losses = []
    for _ in range(steps):
        starts = torch.randint(0, len(data) - config.context_length - 1, (batch_size,), device=device)
        x = torch.stack([data[i:i + config.context_length] for i in starts])
        y = torch.stack([data[i + 1:i + config.context_length + 1] for i in starts])
        logits = model(x)
        loss = torch.nn.functional.cross_entropy(logits.reshape(-1, VOCAB_SIZE), y.reshape(-1))
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        losses.append(float(loss.detach().cpu()))

    target = Path(checkpoint_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    torch.save({
        "format": CHECKPOINT_FORMAT,
        "model_id": MODEL_ID,
        "config": asdict(config),
        "state_dict": model.cpu().state_dict(),
        "training": {"steps": steps, "seed": seed, "final_loss": losses[-1]},
    }, temporary)
    temporary.replace(target)
    return {"model_id": MODEL_ID, "steps": steps, "initial_loss": losses[0],
            "final_loss": losses[-1], "checkpoint": str(target)}


def load_checkpoint(path: str | Path, device: str = "cpu"):
    """Load only a checkpoint carrying ALPHA's exact model identity and format."""
    torch, _ = _torch()
    source = Path(path)
    if source.is_symlink() or not source.is_file():
        raise NeuralCoreError("Checkpoint must be a regular, non-symlink file.")
    try:
        payload = torch.load(source, map_location=device, weights_only=True)
    except Exception as exc:
        raise NeuralCoreError(f"Checkpoint could not be loaded: {type(exc).__name__}") from exc
    if not isinstance(payload, dict) or payload.get("format") != CHECKPOINT_FORMAT:
        raise NeuralCoreError("Unsupported ALPHA checkpoint format.")
    if payload.get("model_id") != MODEL_ID:
        raise NeuralCoreError("Checkpoint belongs to a different model.")
    try:
        config = NeuralConfig(**payload["config"])
        config.validate()
        model = build_model(config).to(device)
        model.load_state_dict(payload["state_dict"], strict=True)
    except (KeyError, TypeError, ValueError, RuntimeError, NeuralCoreError) as exc:
        raise NeuralCoreError(f"Checkpoint structure is invalid: {type(exc).__name__}") from exc
    attach_config(model, config)
    model.eval()
    return model, config


def evaluate(model, corpus_path: str | Path, *, device: str = "cpu") -> dict:
    """Measure held-out next-byte cross-entropy and perplexity without updating weights."""
    torch, _ = _torch()
    config = getattr(model, "_alpha_config", None)
    if config is None:
        raise NeuralCoreError("Model configuration metadata is required for evaluation.")
    tokens = ByteTokenizer.encode(read_corpus(corpus_path))
    if len(tokens) <= config.context_length:
        raise NeuralCoreError("Evaluation corpus is too small for the configured context length.")
    device = _resolve_device(torch, device)
    data = torch.tensor(tokens, dtype=torch.long, device=device)
    model = model.to(device)
    model.eval()
    total_loss = 0.0
    total_tokens = 0
    with torch.no_grad():
        for start in range(0, len(data) - config.context_length, config.context_length):
            x = data[start:start + config.context_length].unsqueeze(0)
            y = data[start + 1:start + config.context_length + 1].unsqueeze(0)
            logits = model(x)
            loss = torch.nn.functional.cross_entropy(
                logits.reshape(-1, VOCAB_SIZE), y.reshape(-1), reduction="sum"
            )
            total_loss += float(loss.cpu())
            total_tokens += y.numel()
    mean_loss = total_loss / total_tokens
    return {"tokens": total_tokens, "cross_entropy": mean_loss,
            "perplexity": math.exp(min(mean_loss, 80.0))}


def generate(model, prompt: str, *, max_new_tokens: int = 128, temperature: float = 0.8) -> str:
    """Generate byte tokens from loaded ALPHA weights; no provider fallback."""
    torch, _ = _torch()
    if not (1 <= max_new_tokens <= 2048 and 0.05 <= temperature <= 2.0):
        raise NeuralCoreError("Generation limits are outside supported bounds.")
    config = getattr(model, "_alpha_config", None)
    if config is None:
        raise NeuralCoreError("Model configuration metadata is required for generation.")
    tokens = ByteTokenizer.encode(prompt)
    device = next(model.parameters()).device
    model.eval()
    with torch.no_grad():
        for _ in range(max_new_tokens):
            context = torch.tensor([tokens[-config.context_length:]], dtype=torch.long, device=device)
            logits = model(context)[0, -1] / temperature
            next_token = int(torch.multinomial(torch.softmax(logits, dim=-1), 1).item())
            if next_token == BOS:
                break
            tokens.append(next_token)
    return ByteTokenizer.decode(tokens[1:])


def attach_config(model, config: NeuralConfig):
    """Attach validated runtime metadata without changing learned parameters."""
    config.validate()
    model._alpha_config = config
    return model
