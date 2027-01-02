"""Tests for managed ALPHA training sessions and checkpoint resume."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.dataset import CorpusSplit, TokenExample
from alpha.neural_core.tokenizer import ByteTokenizer
from alpha.neural_core.trainable import TrainableDecoder
from alpha.neural_core.session import TrainingSession, TrainingSessionError


def model_config():
    return {
        "schema": "alpha.neural-architecture.v1",
        "model_id": "alpha-session-test",
        "tokenizer_fingerprint": ByteTokenizer().fingerprint,
        "vocab_size": 259,
        "hidden_size": 4,
        "num_layers": 1,
        "num_heads": 2,
        "intermediate_size": 8,
        "max_sequence_length": 8,
    }


def corpus():
    train = (
        TokenExample("a", (1, 2, 3), (2, 3, 4)),
        TokenExample("b", (4, 5, 6), (5, 6, 7)),
    )
    validation = (TokenExample("v", (7, 8, 9), (8, 9, 10)),)
    return CorpusSplit(train, validation, (), "a" * 64)


class TrainingSessionTests(unittest.TestCase):
    def test_run_saves_checkpoint_and_reports_metrics(self):
        model = TrainableDecoder.create(model_config(), seed=3)
        session = TrainingSession(model, corpus(), batch_size=1, seed=4)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "alpha-session.json"
            result = session.run(epochs=2, checkpoint_path=path)
            self.assertEqual(len(result.epochs), 2)
            self.assertTrue(path.is_file())
            self.assertEqual(result.epochs[-1].global_step, 4)
            self.assertIsNotNone(result.best_validation_loss)

    def test_resume_restores_weights_optimizer_and_progress(self):
        original = TrainableDecoder.create(model_config(), seed=5)
        source = TrainingSession(original, corpus(), batch_size=1, seed=8)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "resume.json"
            source.run(epochs=1, checkpoint_path=path)

            resumed_model = TrainableDecoder.create(model_config(), seed=999)
            resumed = TrainingSession(resumed_model, corpus(), batch_size=1, seed=8)
            resumed.resume(path)
            self.assertEqual(resumed.trainer.epoch, 1)
            self.assertEqual(resumed.trainer.global_step, 2)
            for name in original.parameters:
                self.assertEqual(
                    resumed_model.parameters[name].data,
                    original.parameters[name].data,
                )
            resumed.run(epochs=1)
            self.assertEqual(resumed.trainer.epoch, 2)

    def test_rejects_checkpoint_from_different_corpus(self):
        model = TrainableDecoder.create(model_config())
        session = TrainingSession(model, corpus())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wrong-corpus.json"
            session.save(path)
            other = CorpusSplit(corpus().train, corpus().validation, (), "b" * 64)
            target = TrainingSession(TrainableDecoder.create(model_config()), other)
            with self.assertRaises(TrainingSessionError):
                target.resume(path)

    def test_rejects_invalid_epoch_count(self):
        session = TrainingSession(TrainableDecoder.create(model_config()), corpus())
        with self.assertRaises(TrainingSessionError):
            session.run(epochs=0)


if __name__ == "__main__":
    unittest.main()
