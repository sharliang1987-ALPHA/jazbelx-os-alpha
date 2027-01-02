"""Deterministic minibatch training and atomic checkpoints for ALPHA Neural Core."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import random
import tempfile
from typing import Callable, Iterable, Sequence

from .autograd import GradTensor
from .dataset import TokenExample
from .optim import AdamW, SGD


class TrainingError(ValueError):
    """Raised for invalid training configuration or checkpoint data."""


Optimizer = AdamW | SGD
LossFunction = Callable[[tuple[TokenExample, ...]], GradTensor]


@dataclass(frozen=True, slots=True)
class EpochMetrics:
    epoch: int
    train_loss: float
    validation_loss: float | None
    batches: int
    global_step: int


def _finite(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise TrainingError(f"{name} must be finite")
    return float(value)


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


class Trainer:
    """Small deterministic trainer; loss_fn builds the model graph for each batch."""

    def __init__(
        self, parameters: Sequence[tuple[str, GradTensor]], optimizer: Optimizer,
        loss_fn: LossFunction, *, batch_size: int, seed: int = 0,
        max_grad_norm: float | None = 1.0,
    ) -> None:
        named = tuple(parameters)
        if not named or any(not isinstance(name, str) or not name for name, _ in named):
            raise TrainingError("named parameters must have non-empty unique names")
        if len({name for name, _ in named}) != len(named):
            raise TrainingError("parameter names must be unique")
        if len({id(parameter) for _, parameter in named}) != len(named):
            raise TrainingError("parameter objects must be unique")
        if any(not isinstance(parameter, GradTensor) or not parameter.requires_grad
               for _, parameter in named):
            raise TrainingError("all named parameters must require gradients")
        if tuple(parameter for _, parameter in named) != optimizer.parameters:
            raise TrainingError("optimizer parameter order must match named parameters")
        if type(batch_size) is not int or batch_size <= 0:
            raise TrainingError("batch_size must be a positive integer")
        if type(seed) is not int:
            raise TrainingError("seed must be an integer")
        if max_grad_norm is not None and _finite(max_grad_norm, "max_grad_norm") <= 0:
            raise TrainingError("max_grad_norm must be positive or None")
        self.named_parameters = named
        self.optimizer = optimizer
        self.loss_fn = loss_fn
        self.batch_size = batch_size
        self.seed = seed
        self.max_grad_norm = max_grad_norm
        self.epoch = 0
        self.global_step = 0

    def _batches(self, examples: Sequence[TokenExample], *, shuffle: bool,
                 epoch: int) -> tuple[tuple[TokenExample, ...], ...]:
        items = list(examples)
        if shuffle:
            random.Random(self.seed + epoch).shuffle(items)
        return tuple(tuple(items[start:start + self.batch_size])
                     for start in range(0, len(items), self.batch_size))

    def _clip_gradients(self) -> None:
        if self.max_grad_norm is None:
            return
        gradients = [value for _, parameter in self.named_parameters
                     if parameter.grad is not None for value in parameter.grad]
        norm = math.sqrt(sum(value * value for value in gradients))
        if not math.isfinite(norm):
            raise TrainingError("gradient norm is non-finite")
        if norm > self.max_grad_norm:
            factor = self.max_grad_norm / (norm + 1e-12)
            for _, parameter in self.named_parameters:
                if parameter.grad is not None:
                    parameter.grad = tuple(value * factor for value in parameter.grad)

    def evaluate(self, examples: Sequence[TokenExample]) -> float | None:
        if not examples:
            return None
        batches = self._batches(examples, shuffle=False, epoch=self.epoch)
        weighted_loss = 0.0
        total = 0
        for batch in batches:
            loss = self.loss_fn(batch)
            if not isinstance(loss, GradTensor) or loss.shape != (1,):
                raise TrainingError("loss_fn must return a scalar GradTensor")
            value = _finite(loss.data[0], "validation loss")
            weighted_loss += value * len(batch)
            total += len(batch)
        return weighted_loss / total

    def train_epoch(self, examples: Sequence[TokenExample],
                    validation: Sequence[TokenExample] = ()) -> EpochMetrics:
        if not examples:
            raise TrainingError("training examples must not be empty")
        next_epoch = self.epoch + 1
        batches = self._batches(examples, shuffle=True, epoch=next_epoch)
        weighted_loss = 0.0
        total = 0
        for batch in batches:
            self.optimizer.zero_grad()
            loss = self.loss_fn(batch)
            if not isinstance(loss, GradTensor) or loss.shape != (1,):
                raise TrainingError("loss_fn must return a scalar GradTensor")
            value = _finite(loss.data[0], "training loss")
            loss.backward()
            self._clip_gradients()
            self.optimizer.step()
            weighted_loss += value * len(batch)
            total += len(batch)
            self.global_step += 1
        self.epoch = next_epoch
        validation_loss = self.evaluate(validation) if validation else None
        return EpochMetrics(
            self.epoch, weighted_loss / total, validation_loss,
            len(batches), self.global_step,
        )

    def save_checkpoint(self, path: str | Path, *, corpus_fingerprint: str) -> str:
        if not isinstance(corpus_fingerprint, str) or not corpus_fingerprint:
            raise TrainingError("corpus_fingerprint must be non-empty")
        payload = {
            "schema": "alpha.training-checkpoint.v1",
            "epoch": self.epoch,
            "global_step": self.global_step,
            "corpus_fingerprint": corpus_fingerprint,
            "parameters": [
                {"name": name, "shape": list(parameter.shape), "data": list(parameter.data)}
                for name, parameter in self.named_parameters
            ],
            "optimizer": self.optimizer.state_dict(),
        }
        digest = hashlib.sha256(_canonical_json(payload)).hexdigest()
        document = {**payload, "sha256": digest}
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        encoded = _canonical_json(document)
        fd, temporary = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp",
                                         dir=str(destination.parent))
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
            try:
                directory_fd = os.open(destination.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        return digest

    def load_checkpoint(self, path: str | Path, *, corpus_fingerprint: str) -> None:
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise TrainingError("checkpoint cannot be read as valid JSON") from exc
        if not isinstance(document, dict) or document.get("schema") != "alpha.training-checkpoint.v1":
            raise TrainingError("unsupported checkpoint schema")
        digest = document.get("sha256")
        payload = {key: value for key, value in document.items() if key != "sha256"}
        if not isinstance(digest, str) or hashlib.sha256(_canonical_json(payload)).hexdigest() != digest:
            raise TrainingError("checkpoint integrity hash mismatch")
        if payload.get("corpus_fingerprint") != corpus_fingerprint:
            raise TrainingError("checkpoint corpus fingerprint does not match")
        epoch, global_step = payload.get("epoch"), payload.get("global_step")
        if type(epoch) is not int or epoch < 0 or type(global_step) is not int or global_step < 0:
            raise TrainingError("invalid checkpoint progress counters")
        stored = payload.get("parameters")
        if not isinstance(stored, list) or len(stored) != len(self.named_parameters):
            raise TrainingError("checkpoint parameter inventory mismatch")
        pending = []
        for item, (name, parameter) in zip(stored, self.named_parameters):
            if not isinstance(item, dict) or item.get("name") != name:
                raise TrainingError("checkpoint parameter names or order do not match")
            if item.get("shape") != list(parameter.shape) or not isinstance(item.get("data"), list):
                raise TrainingError(f"checkpoint shape mismatch for {name}")
            values = tuple(_finite(value, f"checkpoint parameter {name}") for value in item["data"])
            if len(values) != len(parameter.data):
                raise TrainingError(f"checkpoint data length mismatch for {name}")
            pending.append(values)
        optimizer_state = payload.get("optimizer")
        if not isinstance(optimizer_state, dict):
            raise TrainingError("checkpoint optimizer state is missing")
        # Validate optimizer state in an isolated clone before mutating live parameters.
        if isinstance(self.optimizer, AdamW):
            clone = AdamW(
                [GradTensor.from_values(p.shape, p.data, requires_grad=True)
                 for p in self.optimizer.parameters],
                learning_rate=self.optimizer.learning_rate, beta1=self.optimizer.beta1,
                beta2=self.optimizer.beta2, epsilon=self.optimizer.epsilon,
                weight_decay=self.optimizer.weight_decay,
            )
        else:
            clone = SGD(
                [GradTensor.from_values(p.shape, p.data, requires_grad=True)
                 for p in self.optimizer.parameters],
                learning_rate=self.optimizer.learning_rate, momentum=self.optimizer.momentum,
            )
        clone.load_state_dict(optimizer_state)
        for (_, parameter), values in zip(self.named_parameters, pending):
            parameter.data = values
            parameter.zero_grad()
        self.optimizer.load_state_dict(optimizer_state)
        self.epoch, self.global_step = epoch, global_step
