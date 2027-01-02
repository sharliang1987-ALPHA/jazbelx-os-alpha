"""Managed multi-epoch training sessions with validation and resumable checkpoints."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .dataset import CorpusSplit, TokenExample
from .trainable import TrainableDecoder
from .training import EpochMetrics, TrainingError


class TrainingSessionError(ValueError):
    """Raised for invalid or inconsistent training session operations."""


@dataclass(frozen=True, slots=True)
class TrainingHistory:
    epochs: tuple[EpochMetrics, ...]
    best_epoch: int
    best_validation_loss: float | None
    stopped_early: bool
    checkpoint_path: str | None


class TrainingSession:
    """Run deterministic epochs and persist a recoverable model/optimizer state."""

    def __init__(
        self, model: TrainableDecoder, corpus: CorpusSplit, *,
        learning_rate: float = 1e-3, batch_size: int = 1,
        seed: int = 0, max_grad_norm: float | None = 1.0,
        weight_decay: float = 0.01,
    ) -> None:
        if not isinstance(model, TrainableDecoder):
            raise TrainingSessionError("model must be a TrainableDecoder")
        if not isinstance(corpus, CorpusSplit) or not corpus.fingerprint:
            raise TrainingSessionError("corpus must be a prepared CorpusSplit")
        if not corpus.train:
            raise TrainingSessionError("corpus has no training examples")
        if any(len(item.input_ids) != len(item.target_ids) for item in corpus.train):
            raise TrainingSessionError("training examples have mismatched input and target lengths")
        self.model = model
        self.corpus = corpus
        self.trainer = model.create_trainer(
            learning_rate=learning_rate, batch_size=batch_size,
            seed=seed, max_grad_norm=max_grad_norm, weight_decay=weight_decay,
        )

    def resume(self, checkpoint_path: str | Path) -> None:
        """Restore model weights, optimizer moments, epoch and global step."""
        try:
            self.trainer.load_checkpoint(
                checkpoint_path, corpus_fingerprint=self.corpus.fingerprint
            )
        except TrainingError as exc:
            raise TrainingSessionError("cannot resume this training session") from exc

    def save(self, checkpoint_path: str | Path) -> str:
        return self.trainer.save_checkpoint(
            checkpoint_path, corpus_fingerprint=self.corpus.fingerprint
        )

    def run(
        self, *, epochs: int, checkpoint_path: str | Path | None = None,
        patience: int | None = None, min_delta: float = 0.0,
    ) -> TrainingHistory:
        if type(epochs) is not int or epochs <= 0:
            raise TrainingSessionError("epochs must be a positive integer")
        if patience is not None and (type(patience) is not int or patience <= 0):
            raise TrainingSessionError("patience must be a positive integer or None")
        if isinstance(min_delta, bool) or not isinstance(min_delta, (int, float)) or min_delta < 0:
            raise TrainingSessionError("min_delta must be a finite non-negative number")
        import math
        if not math.isfinite(min_delta):
            raise TrainingSessionError("min_delta must be finite")

        history: list[EpochMetrics] = []
        best_epoch = self.trainer.epoch
        best_loss: float | None = None
        stale_epochs = 0
        stopped_early = False
        checkpoint_text = str(checkpoint_path) if checkpoint_path is not None else None

        for _ in range(epochs):
            metrics = self.trainer.train_epoch(
                self.corpus.train, self.corpus.validation
            )
            history.append(metrics)
            if metrics.validation_loss is not None:
                if best_loss is None or metrics.validation_loss < best_loss - float(min_delta):
                    best_loss = metrics.validation_loss
                    best_epoch = metrics.epoch
                    stale_epochs = 0
                else:
                    stale_epochs += 1
            else:
                best_epoch = metrics.epoch
            if checkpoint_path is not None:
                self.save(checkpoint_path)
            if patience is not None and metrics.validation_loss is not None and stale_epochs >= patience:
                stopped_early = True
                break

        return TrainingHistory(
            tuple(history), best_epoch, best_loss, stopped_early, checkpoint_text
        )
