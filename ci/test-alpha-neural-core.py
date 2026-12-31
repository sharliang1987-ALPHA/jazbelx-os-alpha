"""Tests for ALPHA's independently initialized byte-level neural core."""
import tempfile
import unittest
from pathlib import Path

from alpha.neural_core import (
    BOS, ByteTokenizer, NeuralConfig, NeuralCoreError, MODEL_ID,
    attach_config, build_model, evaluate, generate, load_checkpoint, train,
)


class NeuralCoreContractTests(unittest.TestCase):
    def test_byte_tokenizer_round_trip_utf8(self):
        value = "ALPHA — núcleo neuronal 🧠"
        self.assertEqual(ByteTokenizer.decode(ByteTokenizer.encode(value)[1:]), value)
        self.assertEqual(ByteTokenizer.encode("A")[0], BOS)
        self.assertEqual(ByteTokenizer.vocab_size, 257)

    def test_config_rejects_invalid_dimensions(self):
        with self.assertRaises(NeuralCoreError):
            NeuralConfig(width=63, heads=4).validate()
        with self.assertRaises(NeuralCoreError):
            NeuralConfig(context_length=4).validate()
        with self.assertRaises(NeuralCoreError):
            NeuralConfig(heads=0).validate()

    def test_corpus_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real.txt"
            real.write_text("ALPHA " * 100, encoding="utf-8")
            link = root / "linked.txt"
            link.symlink_to(real)
            from alpha.neural_core import read_corpus
            with self.assertRaises(NeuralCoreError):
                read_corpus(link)

    def test_torch_model_training_checkpoint_reload_and_generation(self):
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest("PyTorch optional dependency is not installed in this environment")
        config = NeuralConfig(context_length=16, width=16, layers=1, heads=2)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = root / "corpus.txt"
            evaluation = root / "evaluation.txt"
            checkpoint = root / "alpha.pt"
            corpus.write_text(("ALPHA neural seed. " * 80), encoding="utf-8")
            evaluation.write_text(("Independent evaluation text. " * 40), encoding="utf-8")
            result = train(corpus, checkpoint, config=config, steps=2, batch_size=2, seed=11)
            self.assertEqual(result["model_id"], MODEL_ID)
            self.assertTrue(checkpoint.is_file())
            model, loaded_config = load_checkpoint(checkpoint)
            self.assertEqual(loaded_config, config)
            output = generate(model, "ALPHA", max_new_tokens=4, temperature=0.8)
            metrics = evaluate(model, evaluation)
            self.assertTrue(output.startswith("ALPHA"))
            self.assertGreater(metrics["tokens"], 0)
            self.assertGreater(metrics["cross_entropy"], 0)
            self.assertGreater(metrics["perplexity"], 1)
            self.assertGreater(result["initial_loss"], 0)
            self.assertGreater(result["final_loss"], 0)


    def test_cli_exposes_train_evaluate_and_generate_lifecycle(self):
        from alpha.neural_cli import build_parser
        parser = build_parser()
        train_args = parser.parse_args([
            "train", "--corpus", "train.txt", "--checkpoint", "alpha.pt",
        ])
        eval_args = parser.parse_args([
            "evaluate", "--corpus", "heldout.txt", "--checkpoint", "alpha.pt",
        ])
        generate_args = parser.parse_args([
            "generate", "--checkpoint", "alpha.pt", "--prompt", "ALPHA:",
        ])
        self.assertEqual(train_args.command, "train")
        self.assertEqual(eval_args.command, "evaluate")
        self.assertEqual(generate_args.command, "generate")
        self.assertEqual(train_args.context_length, 128)
        self.assertEqual(generate_args.max_new_tokens, 128)

    def test_generation_requires_loaded_config_metadata(self):
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest("PyTorch optional dependency is not installed in this environment")
        model = build_model(NeuralConfig(context_length=16, width=16, layers=1, heads=2))
        with self.assertRaises(NeuralCoreError):
            generate(model, "ALPHA", max_new_tokens=1)
        attach_config(model, NeuralConfig(context_length=16, width=16, layers=1, heads=2))
        self.assertTrue(generate(model, "ALPHA", max_new_tokens=1).startswith("ALPHA"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
