"""Integration tests for initialized trainable ALPHA decoder models."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))

from alpha.neural_core.dataset import TokenExample
from alpha.neural_core.tokenizer import ByteTokenizer
from alpha.neural_core.trainable import TrainableDecoder, TrainableModelError


def config():
    return {
        "schema": "alpha.neural-architecture.v1",
        "model_id": "alpha-trainable-test",
        "tokenizer_fingerprint": ByteTokenizer().fingerprint,
        "vocab_size": 259,
        "hidden_size": 4,
        "num_layers": 1,
        "num_heads": 2,
        "intermediate_size": 8,
        "max_sequence_length": 8,
    }


class TrainableDecoderTests(unittest.TestCase):
    def test_forward_returns_batch_sequence_vocabulary_logits(self):
        model = TrainableDecoder.create(config(), seed=7)
        logits = model.forward(((1, 2, 3), (4, 5, 6)))
        self.assertEqual(logits.shape, (2, 3, 259))
        self.assertTrue(logits.requires_grad)

    def test_training_step_updates_parameters(self):
        model = TrainableDecoder.create(config(), seed=7)
        trainer = model.create_trainer(learning_rate=0.01, batch_size=1)
        examples = (
            TokenExample("doc-a", (1, 2, 3), (2, 3, 4)),
            TokenExample("doc-b", (4, 5, 6), (5, 6, 7)),
        )
        before = model.parameters["embedding"].data
        metrics = trainer.train_epoch(examples)
        self.assertEqual(metrics.epoch, 1)
        self.assertEqual(metrics.batches, 2)
        self.assertNotEqual(model.parameters["embedding"].data, before)

    def test_rejects_context_overflow(self):
        model = TrainableDecoder.create(config())
        with self.assertRaises(TrainableModelError):
            model.forward((tuple(range(9)),))


if __name__ == "__main__":
    unittest.main()
