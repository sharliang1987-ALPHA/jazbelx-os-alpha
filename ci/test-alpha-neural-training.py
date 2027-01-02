"""Deterministic training loop and resumable checkpoint tests."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"))
from alpha.neural_core.autograd import GradTensor
from alpha.neural_core.dataset import TokenExample
from alpha.neural_core.optim import AdamW
from alpha.neural_core.training import Trainer, TrainingError


class TrainerTests(unittest.TestCase):
    def examples(self):
        return tuple(
            TokenExample(str(index), (index,), (index + 1,))
            for index in range(1, 6)
        )

    def make_trainer(self, initial=0.0):
        weight = GradTensor.from_values((1,), [initial], requires_grad=True)

        def loss_fn(batch):
            target = sum(example.target_ids[0] for example in batch) / len(batch)
            difference = weight.data[0] - target
            loss = GradTensor((1,), (difference * difference,), True)
            loss._parents = (weight,)
            loss._backward = lambda gradient: ((2.0 * difference * gradient[0],),)
            return loss

        optimizer = AdamW([weight], learning_rate=0.02, weight_decay=0.0)
        trainer = Trainer(
            (("weight", weight),), optimizer, loss_fn,
            batch_size=2, seed=91, max_grad_norm=1.0,
        )
        return trainer, weight

    def test_epoch_metrics_and_parameter_update(self):
        trainer, weight = self.make_trainer()
        before = weight.data
        metrics = trainer.train_epoch(self.examples(), self.examples()[:2])
        self.assertEqual(metrics.epoch, 1)
        self.assertEqual(metrics.batches, 3)
        self.assertEqual(metrics.global_step, 3)
        self.assertGreaterEqual(metrics.train_loss, 0.0)
        self.assertIsNotNone(metrics.validation_loss)
        self.assertNotEqual(weight.data, before)

    def test_checkpoint_resume_matches_uninterrupted_training(self):
        uninterrupted, full_weight = self.make_trainer()
        uninterrupted.train_epoch(self.examples())
        uninterrupted.train_epoch(self.examples())

        first, first_weight = self.make_trainer()
        first.train_epoch(self.examples())
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "alpha-checkpoint.json"
            digest = first.save_checkpoint(checkpoint, corpus_fingerprint="corpus-v1")
            self.assertEqual(len(digest), 64)
            resumed, resumed_weight = self.make_trainer(initial=99.0)
            resumed.load_checkpoint(checkpoint, corpus_fingerprint="corpus-v1")
            self.assertEqual(resumed.epoch, 1)
            self.assertEqual(resumed.global_step, 3)
            resumed.train_epoch(self.examples())
            self.assertEqual(resumed_weight.data, full_weight.data)
            self.assertEqual(resumed.optimizer.state_dict(), uninterrupted.optimizer.state_dict())

    def test_checkpoint_rejects_tampering_and_wrong_corpus(self):
        trainer, _ = self.make_trainer()
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "checkpoint.json"
            trainer.save_checkpoint(checkpoint, corpus_fingerprint="corpus-v1")
            with self.assertRaises(TrainingError):
                trainer.load_checkpoint(checkpoint, corpus_fingerprint="other-corpus")
            checkpoint.write_text(checkpoint.read_text().replace('"epoch":0', '"epoch":9'))
            with self.assertRaises(TrainingError):
                trainer.load_checkpoint(checkpoint, corpus_fingerprint="corpus-v1")

    def test_empty_training_set_and_invalid_configuration(self):
        trainer, _ = self.make_trainer()
        with self.assertRaises(TrainingError):
            trainer.train_epoch(())
        with self.assertRaises(TrainingError):
            Trainer((("weight", trainer.named_parameters[0][1]),),
                    AdamW([trainer.named_parameters[0][1]], learning_rate=0.01),
                    trainer.loss_fn, batch_size=0)


if __name__ == "__main__":
    unittest.main()
